"""Resolve repository grants and effective role permissions from collected data."""

import json
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import cached_property, lru_cache

from openhound.core.lookup import logger

from openhound_github.app_installation_ids import canonical_installation_node_id
from openhound_github.kinds import nodes as nk
from openhound_github.models.organization_role_management import (
    organization_role_permission_properties,
)
from openhound_github.role_ids import role_node_id
from openhound_github.models.role_permissions import role_permission_properties


ADMIN_REPO = "admin_repo"
EDIT_REPO_PROTECTIONS = "edit_repo_protections"


def predefined(row):
    return row.get("source") == "Predefined" or (
        row.get("type") == "default" and row.get("source") in {None, "Default"}
    )


@dataclass
class RoleGrant:
    node_id: str
    kind: str
    org_id: str
    row: dict
    properties: dict
    repositories: frozenset[str]


class RepositoryRoleAccess:
    def __init__(self, lookup):
        self.lookup = lookup

    @lru_cache
    def rows(self, table):
        # Names below are internal constants; schema is validated by GithubLookup.
        exists = self.lookup._find_single_object(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema = ? AND table_name = ?",
            [self.lookup.schema, table],
        )
        if not exists:
            return []
        projection = "to_json(t)"
        if table == "secret_scanning_alerts":
            # Alert values are unnecessary for authorization and are never loaded.
            projection = "to_json(struct_pack(number := number, repository := repository, org_login := org_login))"
        return [
            json.loads(raw)
            for (raw,) in self.lookup._find_all_objects(
                f"SELECT {projection} FROM {self.lookup.schema}.{table} t"
            )
        ]

    @cached_property
    def organizations(self):
        return {r["node_id"]: r for r in self.rows("organizations")}

    @cached_property
    def repositories(self):
        return {r["node_id"]: r for r in self.rows("repositories")}

    @lru_cache
    def org_id(self, login):
        matches = [
            key
            for key, r in self.organizations.items()
            if login and r.get("login", "").casefold() == login.casefold()
        ]
        return matches[0] if len(matches) == 1 else None

    @lru_cache
    def organization_repositories(self, org_id):
        org = self.organizations.get(org_id)
        if not org:
            return frozenset()
        return frozenset(
            key
            for key, r in self.repositories.items()
            if (r.get("org_login") or "").casefold() == org["login"].casefold()
        )

    def repository_scope(
        self,
        *,
        org_id,
        selection,
        access_rows,
        principal_id,
        id_field,
        repository_field,
    ):
        """Resolve the repository set represented by direct access or all-repo scope."""
        repositories = self.organization_repositories(org_id)
        if selection == "all":
            return repositories
        if (
            selection not in {"selected", "subset"}
            or principal_id is None
            or not repositories
        ):
            return frozenset()
        grants = self._repository_grants(access_rows, id_field, repository_field).get(
            (org_id, str(principal_id)), ()
        )
        if repository_field == "node_id":
            return repositories.intersection(grants)
        return frozenset(
            repository_id
            for grant in grants
            for repository_id in self._repositories_by_database_id.get(
                (org_id, grant), ()
            )
        )

    @lru_cache
    def _repository_grants(self, access_rows, id_field, repository_field):
        grants = {}
        for row in self.rows(access_rows):
            org_id = self.org_id(row.get("org_login"))
            principal_id = row.get(id_field)
            repository = row.get(repository_field)
            if org_id is None or principal_id is None or repository is None:
                continue
            if id_field == "installation_node_id":
                principal_id = canonical_installation_node_id(
                    principal_id,
                    "Organization",
                    self.organizations[org_id].get("database_id"),
                )
                if principal_id is None:
                    continue
            grants.setdefault((org_id, str(principal_id)), set()).add(str(repository))
        return grants

    @cached_property
    def _repositories_by_database_id(self):
        repositories = {}
        for repository_id, row in self.repositories.items():
            org_id = self.org_id(row.get("org_login"))
            database_id = row.get("database_id")
            if org_id is not None and database_id is not None:
                repositories.setdefault((org_id, str(database_id)), set()).add(
                    repository_id
                )
        return repositories

    @cached_property
    def organization_roles(self):
        return self._load_roles(nk.ORG_ROLE, "org_roles")

    @cached_property
    def repository_roles(self):
        return self._load_roles(nk.REPO_ROLE, "repo_roles")

    @cached_property
    def roles(self):
        return [
            replace(role, repositories=self.organization_repositories(role.org_id))
            for role in self.organization_roles
        ] + self.repository_roles

    @lru_cache
    def direct_repository_permission_grants(
        self, permission: str
    ) -> dict[str, tuple[str, ...]]:
        """Index explicit role grants by repository, without expanding inheritance."""
        grants: dict[str, set[str]] = defaultdict(set)
        for role in self.roles:
            if permission in (role.properties.get("permissions_repository") or ()):
                for repository_id in role.repositories:
                    grants[repository_id].add(role.node_id)
        return {
            repository_id: tuple(sorted(role_ids))
            for repository_id, role_ids in grants.items()
        }

    def _load_roles(self, kind, table):
        result = []
        for row in self.rows(table):
            org_id = self.org_id(row.get("org_login"))
            if not org_id or (row.get("org_node_id") and row["org_node_id"] != org_id):
                continue
            builtin = row.get("type") == "default"
            if kind == nk.ORG_ROLE:
                builtin = builtin and row.get("source") in {None, "Default"}
                parent = self.organizations[org_id]
                props = organization_role_permission_properties(
                    self.lookup,
                    name=row["name"],
                    org_login=row["org_login"],
                    permissions=row.get("permissions"),
                    synthesized=builtin,
                    predefined=predefined(row),
                )
                repositories = frozenset()
            else:
                parent = self.repositories.get(row.get("repository_node_id"), {})
                repositories = frozenset(
                    [row["repository_node_id"]]
                ) & self.organization_repositories(org_id)
                props = role_permission_properties(
                    row["name"],
                    "Repository",
                    row.get("permissions"),
                    synthesized=builtin,
                    permission_targets=self.lookup.role_permission_catalog(
                        row["org_login"]
                    )[0],
                )
            try:
                parent_id = parent["database_id"]
                if kind == nk.REPO_ROLE and parent_id is None:
                    parent_id = self.lookup.role_parent_database_id(
                        "repository", row["repository_node_id"]
                    )
                node_id = role_node_id(
                    "organization" if kind == nk.ORG_ROLE else "repository",
                    int(parent_id),
                    row["name"] if builtin else int(row["id"]),
                    builtin=builtin,
                )
            except (KeyError, TypeError, ValueError):
                logger.warning("Skipping role authority with unresolved identity")
                continue
            result.append(RoleGrant(node_id, kind, org_id, row, props, repositories))
        return result

    @lru_cache
    def teams_for_user(self, user_id):
        teams = {
            r["team_id"] for r in self.rows("team_members") if r.get("id") == user_id
        }
        for member in self.rows("enterprise_team_members"):
            if member.get("node_id") != user_id:
                continue
            team_id = self.enterprise_team_actor_id(member)
            if team_id:
                teams.add(team_id)
        return self.teams_with_parents(teams)

    def teams_with_parents(self, teams):
        teams = set(teams)
        parents = {
            r["id"]: (r.get("parent_team") or {}).get("id") for r in self.rows("teams")
        }
        pending = list(teams)
        while pending:
            parent = parents.get(pending.pop())
            if parent and parent not in teams:
                teams.add(parent)
                pending.append(parent)
        return frozenset(teams)

    def enterprise_team_actor_id(self, row):
        """Use the same enterprise-qualified canonical identity as assignments."""
        if row.get("enterprise_node_id") is not None and row.get("team_id") is not None:
            try:
                return self.lookup.enterprise_team_node_id(
                    row["enterprise_node_id"], row["team_id"]
                )
            except ValueError:
                logger.warning("Skipping unresolved native enterprise-team identity")
                return None
        return None

    def repository_assignment_actor_id(self, row):
        if (
            row.get("enterprise_node_id") is not None
            and row.get("enterprise_team_id") is not None
        ):
            return self.enterprise_team_actor_id(
                {
                    "enterprise_node_id": row["enterprise_node_id"],
                    "team_id": row["enterprise_team_id"],
                }
            )
        return row.get("node_id")

    def assignment_matches(self, assignment, role):
        if self.org_id(assignment.get("org_login")) != role.org_id:
            return False
        if assignment.get("org_node_id") and assignment["org_node_id"] != role.org_id:
            return False
        role_id = assignment.get("org_role_id")
        return (
            str(role_id) == str(role.row["id"])
            if role_id is not None
            else assignment.get("org_role_name") == role.row["name"]
        )

    @lru_cache
    def user_roles(self, user_id, org_id):
        return self.assigned_roles(org_id, user_id, self.teams_for_user(user_id))

    @lru_cache
    def user_organization_roles(self, user_id, org_id):
        return self._assigned_organization_roles(
            org_id, user_id, self.teams_for_user(user_id)
        )

    def _assigned_organization_roles(self, org_id, user_id, teams):
        direct_org = [
            r
            for r in self.rows("org_role_members")
            if user_id
            and r.get("node_id") == user_id
            and r.get("assignment") != "indirect"
        ]
        assignments = direct_org + [
            r for r in self.rows("org_role_teams") if r.get("node_id") in teams
        ]
        builtin_names = set()
        if user_id:
            builtin_names = {
                {"ADMIN": "owners", "MEMBER": "members"}.get(r.get("role"))
                for r in self.rows("users")
                if r.get("id") == user_id and self.org_id(r.get("org_login")) == org_id
            }
        result = []
        for role in self.organization_roles:
            if role.org_id != org_id:
                continue
            row = role.row
            builtin = row.get("type") == "default" and row.get("source") in {
                None,
                "Default",
            }
            if builtin:
                if row["name"] in builtin_names:
                    result.append(role)
            elif any(self.assignment_matches(r, role) for r in assignments):
                result.append(role)
        return result

    def assigned_roles(self, org_id, user_id, teams):
        assigned_repo = {
            (r.get("repo_node_id"), r.get("role_name"))
            for r in self.rows("repo_role_assignments")
            if (
                (
                    user_id
                    and (r.get("assignee_type") or "").lower() == "user"
                    and r.get("node_id") == user_id
                )
                or (
                    (r.get("assignee_type") or "").lower() == "team"
                    and self.repository_assignment_actor_id(r) in teams
                )
            )
        }
        result = [
            replace(role, repositories=self.organization_repositories(org_id))
            for role in self._assigned_organization_roles(org_id, user_id, teams)
        ]
        for role in self.repository_roles:
            if role.org_id != org_id:
                continue
            row = role.row
            if (row["repository_node_id"], row["name"]) in assigned_repo:
                if (
                    row["name"] in {"read", "triage", "write", "maintain", "admin"}
                    and row.get("type") != "default"
                ):
                    continue
                result.append(role)
        return result

    @cached_property
    def roles_by_id(self):
        return {role.node_id: role for role in self.roles}

    @cached_property
    def repository_roles_by_name(self):
        roles = {}
        for role in self.repository_roles:
            name = role.row["name"]
            if (
                name in {"read", "triage", "write", "maintain", "admin"}
                and role.row.get("type") != "default"
            ):
                continue
            for repository_id in role.repositories:
                roles.setdefault((role.org_id, repository_id, name), []).append(role)
        return roles

    def role_has_access(
        self,
        role: RoleGrant,
        org_id: str | None,
        repository_id: str | None,
        check: Callable[[RoleGrant], bool],
        seen: set[str] | None = None,
    ) -> bool:
        if role.org_id != org_id or (
            role.kind == nk.REPO_ROLE and repository_id not in role.repositories
        ):
            return False
        seen = set() if seen is None else seen
        if role.node_id in seen:
            return False
        seen.add(role.node_id)
        if check(role):
            return True
        base_role = role.row.get("base_role")
        if not base_role or base_role == "none":
            return False
        candidates = self.repository_roles_by_name.get(
            (org_id, repository_id, base_role), ()
        )
        return any(
            self.role_has_access(base, org_id, repository_id, check, seen)
            for base in candidates
        )

    def _roles_for_principal(
        self, principal: tuple[str, str], org_id: str
    ) -> tuple[RoleGrant, ...] | list[RoleGrant]:
        kind, node_id = principal
        if not node_id:
            return ()
        if kind == nk.USER:
            return self.user_roles(node_id, org_id)
        if kind in (nk.TEAM, nk.ENTERPRISE_TEAM):
            return self.assigned_roles(org_id, None, self.teams_with_parents({node_id}))
        if kind in (nk.REPO_ROLE, nk.ORG_ROLE):
            role = self.roles_by_id.get(node_id)
            if role and role.kind == kind and role.org_id == org_id:
                return (role,)
        return ()

    def has_organization_permission(
        self, principal: tuple[str, str], permission: str, organization_id: str
    ) -> bool:
        """Check organization-scoped grants on the principal's organization roles."""
        kind, node_id = principal
        if not node_id or organization_id not in self.organizations:
            return False
        if kind == nk.USER:
            roles = self.user_organization_roles(node_id, organization_id)
        elif kind in (nk.TEAM, nk.ENTERPRISE_TEAM):
            roles = self._assigned_organization_roles(
                organization_id, None, self.teams_with_parents({node_id})
            )
        elif kind == nk.ORG_ROLE:
            roles = (
                role
                for role in self.organization_roles
                if role.node_id == node_id and role.org_id == organization_id
            )
        else:
            return False
        return any(
            permission in (role.properties.get("permissions_organization") or ())
            for role in roles
        )

    def has_repository_permission(
        self, principal: tuple[str, str], permission: str, repository_id: str
    ) -> bool:
        """Check collected authority for a (node kind, node ID) on one repository."""
        repository = self.repositories.get(repository_id)
        if not repository or not (org_id := self.org_id(repository.get("org_login"))):
            return False

        def grants_permission(role: RoleGrant) -> bool:
            return repository_id in role.repositories and permission in (
                role.properties.get("permissions_repository") or ()
            )

        return any(
            self.role_has_access(role, org_id, repository_id, grants_permission)
            for role in self._roles_for_principal(principal, org_id)
        )
