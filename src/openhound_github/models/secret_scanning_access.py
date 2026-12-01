"""Secret-scanning authority from permission properties and collected scope data.

No capability edges are inputs. Cached inventory is shared across alert and
credential conversion, so evaluation is independent of graph emission order.
"""

import json
from dataclasses import dataclass
from datetime import timezone
from functools import cached_property, lru_cache

from openhound.core.lookup import logger
from openhound.core.models.entries_dataclass import Edge, EdgePath

from openhound_github.graph import GHEdgeProperties
from openhound_github.app_installation_ids import canonical_installation_node_id
from openhound_github.kinds import edges as ek
from openhound_github.kinds import nodes as nk
from openhound_github.models.organization_role_management import (
    organization_role_permission_properties,
    unexpired,
)
from openhound_github.models.role_permissions import role_permission_properties
from openhound_github.role_ids import role_node_id
from openhound_github.secret_scanning_ids import collected_secret_scanning_alert_node_id


MANAGE = "manage_security_products"
VIEW = "view_secret_scanning_alerts"
FINE_READ = {"secret_scanning_alerts:read", "secret_scanning_alerts:write"}


def predefined(row):
    return row.get("source") == "Predefined" or (
        row.get("type") == "default" and row.get("source") in {None, "Default"}
    )


@dataclass
class AlertTarget:
    node_id: str
    org_id: str | None
    repo_id: str | None
    repo_database_id: int | None
    private: bool | None
    owner: dict


@dataclass
class RoleGrant:
    node_id: str
    kind: str
    org_id: str
    row: dict
    properties: dict
    repositories: frozenset[str]


class SecretScanningAccess:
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

    def org_id(self, login):
        matches = [
            key
            for key, r in self.organizations.items()
            if login and r.get("login", "").casefold() == login.casefold()
        ]
        return matches[0] if len(matches) == 1 else None

    def alert_target(self, number, repository, org_login):
        repo = repository or {}
        node_id = collected_secret_scanning_alert_node_id(repo.get("id"), number)
        if node_id is None:
            return None
        owner = repo.get("owner") or {}
        org_id = (
            None
            if owner.get("type") == "User"
            else owner.get("node_id")
            if owner.get("type") == "Organization"
            else self.org_id(org_login)
        )
        known_repo = self.repositories.get(repo.get("node_id"), {})
        known_org = self.org_id(known_repo.get("org_login"))
        if known_org and org_id != known_org:
            logger.warning(
                "Skipping inconsistent secret-scanning alert repository ownership"
            )
            return None
        private = repo.get("private")
        visibility = (known_repo.get("visibility") or "").lower()
        if visibility in {"private", "internal"}:
            private = True
        elif visibility == "public" and private is not True:
            private = False
        return AlertTarget(
            node_id,
            org_id,
            repo.get("node_id"),
            repo.get("id"),
            private,
            owner,
        )

    @staticmethod
    def _authority_scope(target):
        owner = (
            ("Organization", target.org_id)
            if target.org_id is not None
            else (target.owner.get("type"), target.owner.get("node_id"))
        )
        return target.repo_id, owner

    @cached_property
    def _alert_targets(self):
        targets = {}
        repository_visibility = {}
        inventoried = {repo.get("database_id") for repo in self.repositories.values()}
        for row in self.rows("secret_scanning_alerts"):
            target = self.alert_target(
                row["number"], row.get("repository"), row.get("org_login")
            )
            if target is None:
                continue
            if target.repo_database_id not in inventoried:
                repo_id = target.repo_database_id
                if repo_id not in repository_visibility:
                    repository_visibility[repo_id] = target.private
                elif repository_visibility[repo_id] != target.private:
                    repository_visibility[repo_id] = True
            if target.node_id not in targets:
                targets[target.node_id] = target
                continue
            previous = targets[target.node_id]
            if previous is None:
                continue  # An unresolved conflict cannot be undone by another copy.
            if self._authority_scope(previous) != self._authority_scope(target):
                targets[target.node_id] = None
                logger.warning(
                    "Skipping secret-scanning alert with conflicting ownership"
                )
            elif previous.private != target.private:
                # Never let record order promote conflicting evidence to public.
                previous.private = True
        for target in targets.values():
            if target is not None and target.repo_database_id in repository_visibility:
                target.private = repository_visibility[target.repo_database_id]
        return targets

    @cached_property
    def alerts(self):
        return [target for target in self._alert_targets.values() if target is not None]

    def target_for_alert(self, number, repository, org_login):
        """Share reconciled visibility and authority with alert node/edge export."""
        target = self.alert_target(number, repository, org_login)
        if target is None:
            return None
        return self._alert_targets.get(target.node_id, target)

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

    @cached_property
    def roles(self):
        result = []
        for kind, table in [(nk.ORG_ROLE, "org_roles"), (nk.REPO_ROLE, "repo_roles")]:
            for row in self.rows(table):
                org_id = self.org_id(row.get("org_login"))
                if not org_id or (
                    row.get("org_node_id") and row["org_node_id"] != org_id
                ):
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
                    repositories = self.organization_repositories(org_id)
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
                    node_id = role_node_id(
                        "organization" if kind == nk.ORG_ROLE else "repository",
                        int(parent["database_id"]),
                        row["name"] if builtin else int(row["id"]),
                        builtin=builtin,
                    )
                except (KeyError, TypeError, ValueError):
                    logger.warning(
                        "Skipping secret-scanning role authority with unresolved identity"
                    )
                    continue
                result.append(
                    RoleGrant(node_id, kind, org_id, row, props, repositories)
                )
        return result

    def direct_access(self, role, target):
        if role.org_id != target.org_id:
            return None
        if role.kind == nk.ORG_ROLE and MANAGE in (
            role.properties.get("permissions_organization") or []
        ):
            return "organization_security_products"
        if target.repo_id in role.repositories and VIEW in (
            role.properties.get("permissions_repository") or []
        ):
            return "scoped_repository_alert_permission"
        return None

    def role_edges(self, target):
        if target is None:
            return
        for role in self.roles:
            reason = self.direct_access(role, target)
            if not reason:
                continue

            def escape(value):
                return value.replace("\\", "\\\\").replace("'", "\\'")

            principal = escape(role.node_id)
            alert = escape(target.node_id)
            if reason == "organization_security_products":
                path = "-[:GH_CanAccess]->(:GH_Organization)-[:GH_Contains]->"
                predicate = f"'{MANAGE}' IN principal.permissions_organization"
            else:
                path = "-[:GH_CanAccess|GH_ScopedTo*1..2]->(:GH_Repository)-[:GH_Contains]->"
                predicate = f"'{VIEW}' IN principal.permissions_repository"
            yield Edge(
                kind=ek.CAN_READ_SECRET_SCANNING_ALERT,
                start=EdgePath(value=role.node_id, match_by="id"),
                end=EdgePath(value=target.node_id, match_by="id"),
                properties=GHEdgeProperties(
                    traversable=True,
                    composed=True,
                    reason=reason,
                    query_composition=f"MATCH p=(principal:{role.kind} {{node_id:'{principal}'}}){path}(:GH_SecretScanningAlert {{node_id:'{alert}'}}) WHERE {predicate} RETURN p",
                ),
            )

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
        teams = self.teams_for_user(user_id)
        direct_org = [
            r
            for r in self.rows("org_role_members")
            if r.get("node_id") == user_id and r.get("assignment") != "indirect"
        ]
        team_org = [r for r in self.rows("org_role_teams") if r.get("node_id") in teams]
        assigned_repo = {
            (r.get("repo_node_id"), r.get("role_name"))
            for r in self.rows("repo_role_assignments")
            if (
                (
                    r.get("assignee_type", "").lower() == "user"
                    and r.get("node_id") == user_id
                )
                or (
                    r.get("assignee_type", "").lower() == "team"
                    and self.repository_assignment_actor_id(r) in teams
                )
            )
        }
        result = []
        for role in self.roles:
            if role.org_id != org_id:
                continue
            row = role.row
            if role.kind == nk.ORG_ROLE:
                builtin = row.get("type") == "default" and row.get("source") in {
                    None,
                    "Default",
                }
                if builtin and any(
                    r.get("id") == user_id
                    and self.org_id(r.get("org_login")) == org_id
                    and row["name"]
                    == {"ADMIN": "owners", "MEMBER": "members"}.get(r.get("role"))
                    for r in self.rows("users")
                ):
                    result.append(role)
                elif not builtin and (
                    any(self.assignment_matches(r, role) for r in direct_org)
                    or any(self.assignment_matches(r, role) for r in team_org)
                ):
                    result.append(role)
            elif (row["repository_node_id"], row["name"]) in assigned_repo:
                if (
                    row["name"] in {"read", "triage", "write", "maintain", "admin"}
                    and row.get("type") != "default"
                ):
                    continue
                result.append(role)
        return result

    def inherited_access(self, role, target, seen=None):
        if role.org_id != target.org_id or (
            role.kind == nk.REPO_ROLE and target.repo_id not in role.repositories
        ):
            return False
        seen = set() if seen is None else seen
        if role.node_id in seen:
            return False
        seen.add(role.node_id)
        if self.direct_access(role, target):
            return True
        base = role.row.get("base_role")
        if not base or base == "none":
            return False
        # Org role bases are repository roles in each repository of that org.
        candidates = [
            r
            for r in self.roles
            if r.kind == nk.REPO_ROLE
            and r.org_id == role.org_id
            and r.row["name"] == base
            and target.repo_id in r.repositories
            and (
                base not in {"read", "triage", "write", "maintain", "admin"}
                or r.row.get("type") == "default"
            )
        ]
        return any(self.inherited_access(r, target, seen) for r in candidates)

    def owner_access(self, user_id, target):
        return bool(user_id) and any(
            self.inherited_access(r, target)
            for r in self.user_roles(user_id, target.org_id)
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
        if selection not in {"selected", "subset"}:
            return frozenset()
        allowed = set()
        for row in self.rows(access_rows):
            matches_principal = (
                (
                    principal_id is not None
                    and canonical_installation_node_id(
                        row.get(id_field),
                        "Organization",
                        self.organizations.get(org_id, {}).get("database_id"),
                    )
                    == principal_id
                )
                if id_field == "installation_node_id"
                else str(row.get(id_field)) == str(principal_id)
            )
            if not matches_principal or self.org_id(row.get("org_login")) != org_id:
                continue
            for repo_id in repositories:
                repo = self.repositories[repo_id]
                key = (
                    repo_id
                    if repository_field == "node_id"
                    else repo.get("database_id")
                )
                if key is not None and str(row.get(repository_field)) == str(key):
                    allowed.add(repo_id)
        return frozenset(allowed)

    def enterprise_member(self, user_id, credential):
        return any(
            r.get("id") == user_id
            and (
                r.get("enterprise_node_id") == credential.enterprise_node_id
                or (
                    not r.get("enterprise_node_id")
                    and (r.get("enterprise_slug") or "").casefold()
                    == credential.enterprise_name.casefold()
                )
            )
            for r in self.rows("enterprise_users")
        )

    def enterprise_org_access(self, user_id, credential, target):
        if credential.enterprise_authorized is not True or not self.enterprise_member(
            user_id, credential
        ):
            return False
        if not any(
            r.get("id") == target.org_id
            and r.get("enterprise_node_id") == credential.enterprise_node_id
            for r in self.rows("enterprise_organizations")
        ):
            return False
        return any(
            predefined(r.row)
            and r.row["name"] in {"owners", "security_manager"}
            and MANAGE in (r.properties.get("permissions_organization") or [])
            for r in self.user_roles(user_id, target.org_id)
        )


def _cypher_string(value):
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _owner_authority_composition(target):
    """Unroll owner assignments and inheritance, then inspect grant properties."""
    org_id = _cypher_string(target.org_id)
    matches = (
        "MATCH owner_roles=(owner)-[:GH_HasRole|GH_HasBaseRole|GH_MemberOf*1..]->(role:GH_Role)\n"
        "MATCH authority=(role)-[:GH_CanAccess|GH_ScopedTo*1..2]->(resource)\n"
    )
    predicate = (
        f"(resource.node_id = {org_id} AND '{MANAGE}' IN role.permissions_organization)"
    )
    if target.repo_id:
        repo_id = _cypher_string(target.repo_id)
        predicate = (
            f"({predicate} OR (resource.node_id = {repo_id} "
            f"AND '{VIEW}' IN role.permissions_repository))"
        )
    return matches, predicate


def _expiration_composition(credential, kind):
    """Recheck the emission-time expiration evidence when explaining an edge."""
    expirations = [getattr(credential, "expires_at", None)]
    if kind == nk.PERSONAL_ACCESS_TOKEN:
        expirations.append(credential.token_expires_at)
    known = [
        expiration if expiration.tzinfo else expiration.replace(tzinfo=timezone.utc)
        for expiration in expirations
        if expiration is not None
    ]
    if not known:
        return ""
    earliest = min(known).astimezone(timezone.utc).isoformat()
    return f" AND datetime() < datetime({_cypher_string(earliest)})"


def credential_composition_query(credential, kind, target, owner_id, reason):
    """Show grant, resource scope, and owner evidence without the computed edge."""
    principal = _cypher_string(credential.node_id)
    alert_id = _cypher_string(target.node_id)
    expiration = _expiration_composition(credential, kind)
    fine_grant = (
        "('secret_scanning_alerts:read' IN credential.permissions_repository "
        "OR 'secret_scanning_alerts:write' IN credential.permissions_repository)"
    )
    if kind in {nk.APP_INSTALLATION, nk.PERSONAL_ACCESS_TOKEN}:
        org_id = _cypher_string(target.org_id)
        repo_id = _cypher_string(target.repo_id)
        query = (
            f"MATCH p=(credential:{kind} {{node_id:{principal}}})"
            "-[:GH_CanAccess|GH_ScopedTo*1..2]->"
            f"(repository:GH_Repository {{node_id:{repo_id}}})"
            f"-[:GH_Contains]->(alert:GH_SecretScanningAlert {{node_id:{alert_id}}})\n"
            f"MATCH context=(org:GH_Organization {{node_id:{org_id}}})-[:GH_Contains]->(alert)\n"
        )
        if kind == nk.APP_INSTALLATION:
            return (
                query + "WHERE credential.target_type = 'Organization' "
                "AND credential.suspended_at IS NULL AND credential.environmentid = org.node_id "
                f"AND {fine_grant}\nRETURN p, context"
            )
        owner = _cypher_string(owner_id)
        authority, predicate = _owner_authority_composition(target)
        return (
            query
            + f"MATCH ownership=(owner:GH_User {{node_id:{owner}}})-[:GH_HasPersonalAccessToken]->(credential)\n"
            + authority
            + "WHERE credential.token_expired = false AND credential.environmentid = org.node_id "
            + f"AND {fine_grant} AND {predicate}{expiration}\n"
            + "RETURN p, context, ownership, owner_roles, authority"
        )

    owner = _cypher_string(owner_id)
    query = (
        f"MATCH ownership=(owner:GH_User {{node_id:{owner}}})"
        f"-[:GH_HasPersonalAccessToken]->(credential:{kind} {{node_id:{principal}}})\n"
    )
    broad_scope = (
        "('repo' IN credential.scopes OR 'security_events' IN credential.scopes)"
    )
    if reason == "classic_scope_and_owner_authority":
        org_id = _cypher_string(target.org_id)
        repository_match = ""
        public_scope = " OR ('public_repo' IN credential.scopes AND alert.repository_private = false)"
        repository_return = ""
        if target.repo_id:
            repo_id = _cypher_string(target.repo_id)
            repository_match = f"OPTIONAL MATCH repository=(repo:GH_Repository {{node_id:{repo_id}}})-[:GH_Contains]->(alert)\n"
            repository_return = ", repository"
        authority, predicate = _owner_authority_composition(target)
        return (
            query
            + "MATCH authorization=(credential)-[:GH_AuthorizedForOrganization]->"
            + f"(org:GH_Organization {{node_id:{org_id}}})"
            + f"-[:GH_Contains]->(alert:GH_SecretScanningAlert {{node_id:{alert_id}}})\n"
            + repository_match
            + authority
            + "WHERE credential.credential_state = 'active' "
            + f"AND ({broad_scope}{public_scope}) "
            + f"AND {predicate}{expiration}\nRETURN ownership, authorization{repository_return}, owner_roles, authority"
        )

    enterprise_id = _cypher_string(credential.enterprise_node_id)
    query += (
        f"MATCH inventory=(enterprise:GH_Enterprise {{node_id:{enterprise_id}}})-[:GH_Contains]->(credential)\n"
        "MATCH membership=(enterprise)-[:GH_HasMember|GH_MapsToUser*1..2]->(owner)\n"
    )
    enterprise_predicate = (
        "credential.credential_state = 'active' AND credential.enterprise_authorized = true "
        f"AND {broad_scope}{expiration}"
    )
    if target.owner.get("type") == "User":
        # Personal alert ownership is exported as the alert's environment ID,
        # even when its repository was not collected as a separate node.
        return (
            query
            + f"MATCH alert=(target:GH_SecretScanningAlert {{node_id:{alert_id}}})\n"
            + f"WHERE {enterprise_predicate} AND target.environmentid = owner.node_id\n"
            + "RETURN ownership, inventory, membership, alert"
        )
    org_id = _cypher_string(target.org_id)
    return (
        query
        + f"MATCH context=(enterprise)-[:GH_Contains]->(org:GH_Organization {{node_id:{org_id}}})"
        + f"-[:GH_Contains]->(alert:GH_SecretScanningAlert {{node_id:{alert_id}}})\n"
        + "MATCH owner_roles=(owner)-[:GH_HasRole|GH_HasBaseRole|GH_MemberOf*1..]->(role:GH_OrgRole)\n"
        + "MATCH authority=(role)-[:GH_CanAccess]->(org)\n"
        + f"WHERE {enterprise_predicate} AND '{MANAGE}' IN role.permissions_organization "
        + "AND role.short_name IN ['owners', 'security_manager'] "
        + "AND (role.source = 'Predefined' OR "
        + "(role.type = 'default' AND (role.source IS NULL OR role.source = 'Default')))\n"
        + "RETURN ownership, inventory, membership, context, owner_roles, authority"
    )


def credential_alert_edges(lookup, credential, kind):
    properties = credential.as_node
    if properties is None:
        return
    props = properties.properties
    fine_permission = bool(
        FINE_READ.intersection(getattr(props, "permissions_repository", None) or ())
    )
    owner_id = None
    if kind == nk.APP_INSTALLATION:
        if (
            credential.target_type != "Organization"
            or credential.suspended_at is not None
            or not fine_permission
        ):
            return
    elif kind == nk.PERSONAL_ACCESS_TOKEN:
        if (
            credential.token_expired
            or not unexpired(credential.expires_at, credential.token_expires_at)
            or not fine_permission
        ):
            return
        owner_id = credential.owner.node_id
        if not owner_id:
            return
    else:
        scopes = set(props.scopes or ())
        if (
            credential.credential_state != "active"
            or not unexpired(credential.expires_at)
            or not scopes.intersection({"repo", "security_events", "public_repo"})
        ):
            return
        if credential.owner_id is not None:
            owner_id = lookup.enterprise_user_id_for_database_id(credential.owner_id)
        if not owner_id:
            return
    access = lookup.secret_scanning_access()
    if kind in {nk.APP_INSTALLATION, nk.PERSONAL_ACCESS_TOKEN}:
        org_id = credential.org_node_id
        repositories = access.repository_scope(
            org_id=org_id,
            selection=credential.repository_selection,
            access_rows="app_installation_repo_access"
            if kind == nk.APP_INSTALLATION
            else "pat_repo_access",
            principal_id=credential.node_id
            if kind == nk.APP_INSTALLATION
            else credential.id,
            id_field="installation_node_id"
            if kind == nk.APP_INSTALLATION
            else "pat_id",
            repository_field="repository_database_id"
            if kind == nk.APP_INSTALLATION
            else "node_id",
        )
    for target in access.alerts:
        if kind in {nk.APP_INSTALLATION, nk.PERSONAL_ACCESS_TOKEN}:
            if target.org_id != org_id or target.repo_id not in repositories:
                continue
            if kind == nk.PERSONAL_ACCESS_TOKEN and not access.owner_access(
                owner_id, target
            ):
                continue
            reason = (
                "installation_repository_grant"
                if kind == nk.APP_INSTALLATION
                else "token_and_owner_repository_authority"
            )
        else:
            if (
                not scopes.intersection({"repo", "security_events"})
                and target.private is not False
            ):
                continue
            authorized = target.org_id and target.org_id in {
                access.org_id(login) for login in credential.authorized_organizations
            }
            org_access = authorized and access.owner_access(owner_id, target)
            enterprise_access = bool(
                scopes.intersection({"repo", "security_events"})
            ) and access.enterprise_org_access(owner_id, credential, target)
            personal_access = (
                target.owner.get("type") == "User"
                and target.owner.get("node_id") == owner_id
                and credential.enterprise_authorized is True
                and bool(scopes.intersection({"repo", "security_events"}))
                and access.enterprise_member(owner_id, credential)
            )
            if not (org_access or enterprise_access or personal_access):
                continue
            reason = (
                "classic_scope_and_owner_authority"
                if org_access
                else "enterprise_filtered_classic_access"
            )
        yield Edge(
            kind=ek.CAN_READ_SECRET_SCANNING_ALERT,
            start=EdgePath(value=props.node_id, match_by="id"),
            end=EdgePath(value=target.node_id, match_by="id"),
            properties=GHEdgeProperties(
                traversable=True,
                composed=True,
                reason=reason,
                query_composition=credential_composition_query(
                    credential, kind, target, owner_id, reason
                ),
            ),
        )
