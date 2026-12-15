import json
import re
from functools import cached_property, lru_cache
from typing import Any

import duckdb
from duckdb import DuckDBPyConnection
from openhound.core.lookup import LookupManager, logger

from openhound_github.role_ids import role_node_id
from openhound_github.app_installation_ids import (
    canonical_installation_node_id,
    legacy_compact_installation_node_id,
)
from openhound_github.runner_ids import runner_group_node_id, runner_node_id
from openhound_github.enterprise_team_ids import enterprise_team_node_id
from openhound_github.workflow_reference_scope import (
    RepositoryVariableTargets,
    WorkflowReferenceCandidate,
    WorkflowReferenceKind,
)


_SCHEMA_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_schema_identifier(schema: str) -> str:
    if not _SCHEMA_IDENTIFIER_RE.fullmatch(schema):
        raise ValueError(f"Invalid DuckDB schema identifier: {schema!r}")
    return schema


class RepositoryRoleParentUnavailable(ValueError):
    """A collected repository role has no usable parent repository ID."""


class GithubLookup(LookupManager):
    def __init__(self, client: DuckDBPyConnection, schema: str = "github"):
        validated_schema = _validate_schema_identifier(schema)
        super().__init__(client, validated_schema)
        self.schema = validated_schema
        self.client = client
        self._emitted_rulesets: set[str] = set()

    def take_ruleset_inventory(
        self, ruleset_id: str
    ) -> tuple[list[str], str, str | None, int | None] | None:
        """Return the consolidated ruleset once per conversion."""
        if ruleset_id in self._emitted_rulesets:
            return None
        row = self._find_single_row(
            f"""SELECT repository_ids, summary, details, bypass_actor_count
            FROM {self.schema}.ruleset_inventory
            WHERE ruleset_id = ?""",
            [ruleset_id],
        )
        if row is not None:
            self._emitted_rulesets.add(ruleset_id)
        return row

    def repository_node_id_for_full_name(self, full_name: str) -> str | None:
        return self._find_single_object(
            f"""SELECT min(node_id) FROM {self.schema}.repositories
            WHERE lower(full_name) = lower(?)
            HAVING count(DISTINCT node_id) = 1""",
            [full_name],
        )

    def ruleset_branch_candidates(self, repository_ids: list[str]):
        """Load collected branch names and their repository defaults in one query."""
        return self._find_all_objects(
            f"""WITH scoped_repositories AS (
                SELECT node_id, CASE WHEN count(DISTINCT default_branch) = 1
                                     THEN min(default_branch) END AS default_branch
                FROM {self.schema}.repositories
                WHERE node_id IN (SELECT unnest(?))
                GROUP BY node_id
            )
            SELECT DISTINCT branch.id, branch.name, repo.default_branch
            FROM scoped_repositories repo
            JOIN {self.schema}.branches branch ON branch.repository_node_id = repo.node_id
            WHERE branch.id IS NOT NULL AND branch.name IS NOT NULL""",
            [repository_ids],
        )

    @cached_property
    def _ruleset_actor_columns(self) -> set[tuple[str, str]]:
        return set(
            self._find_all_objects(
                """SELECT table_name, column_name FROM information_schema.columns
            WHERE table_schema = ? AND table_name IN ('users', 'enterprise_users', 'teams', 'applications')""",
                [self.schema],
            )
        )

    def ruleset_bypass_actor_node_id(
        self, actor_type: str, actor_id: int
    ) -> str | None:
        """Resolve a ruleset actor only when its numeric ID identifies one graph node."""
        sources = {
            "User": (
                ("users", "id", "database_id"),
                ("enterprise_users", "id", "database_id"),
            ),
            "Team": (("teams", "id", "database_id"),),
            "Integration": (("applications", "node_id", "id"),),
        }.get(actor_type, ())
        queries = [
            f"SELECT {node_id} AS id FROM {self.schema}.{table} WHERE {numeric_id} = ?"
            for table, node_id, numeric_id in sources
            if {(table, node_id), (table, numeric_id)} <= self._ruleset_actor_columns
        ]
        if not queries:
            return None
        query = " UNION ALL ".join(queries)
        return self._find_single_object(
            f"""SELECT min(id) FROM ({query}) actors
            WHERE nullif(id, '') IS NOT NULL
            HAVING count(DISTINCT id) = 1""",
            [actor_id] * len(queries),
        )

    def _find_single_row(self, *args):
        try:
            self.client.execute(*args)
            result = self.client.fetchone()
            return result if result else None

        except duckdb.CatalogException as err:
            logger.error("DuckDB lookup failed, missing table: %s", err)
            return None

        except duckdb.Error as err:
            logger.error("DuckDB lookup query failed: %s", err)
            return None

    @lru_cache
    def role_parent_database_id(self, kind: str, parent_node_id: str) -> int:
        if kind == "repository":
            row = self.client.execute(
                f"SELECT database_id FROM {self.schema}.repositories WHERE node_id = ?",
                [parent_node_id],
            ).fetchone()
            if row is None:
                raise RepositoryRoleParentUnavailable(
                    f"Repository {parent_node_id!r} not found in collected inventory"
                )
            if row[0] is None:
                # Older collections can retain the original REST id only.
                row = self.client.execute(
                    f"SELECT id FROM {self.schema}.repositories WHERE node_id = ?",
                    [parent_node_id],
                ).fetchone()
            if row is None or type(row[0]) is not int or row[0] <= 0:
                raise RepositoryRoleParentUnavailable(
                    f"Repository {parent_node_id!r} has no usable database ID"
                )
            return row[0]

        table, column = {
            "organization": ("organizations", "node_id"),
            "enterprise": ("enterprise", "id"),
        }[kind]
        value = self._find_single_object(
            f"SELECT database_id FROM {self.schema}.{table} WHERE {column} = ?",
            [parent_node_id],
        )
        if value is None:
            raise ValueError(
                f"Missing {kind} database ID for role parent {parent_node_id!r}"
            )
        return int(value)

    @lru_cache
    def repo_role_node_id(self, repository_node_id: str, role_name: str) -> str | None:
        row = self._find_single_row(
            f"SELECT id, type FROM {self.schema}.repo_roles WHERE repository_node_id = ? AND name = ?",
            [repository_node_id, role_name],
        )
        if row is None and role_name not in {
            "read",
            "triage",
            "write",
            "maintain",
            "admin",
        }:
            return None
        builtin = row[1] == "default" if row is not None else True
        key = role_name if builtin else int(row[0])
        try:
            parent_id = self.role_parent_database_id("repository", repository_node_id)
        except RepositoryRoleParentUnavailable:
            return None
        return role_node_id("repository", parent_id, key, builtin=builtin)

    @lru_cache
    def org_role_node_id(
        self, org_node_id: str, role_name: str, *, builtin_only: bool = False
    ) -> str | None:
        """Resolve a role, optionally requiring an existing built-in definition."""
        type_filter = " AND type = 'default'" if builtin_only else ""
        row = self._find_single_row(
            f"SELECT id, type FROM {self.schema}.org_roles WHERE org_node_id = ? AND name = ?{type_filter}",
            [org_node_id, role_name],
        )
        if row is None and (builtin_only or role_name not in {"owners", "members"}):
            return None
        builtin = row[1] == "default" if row is not None else True
        key = role_name if builtin else int(row[0])
        return role_node_id(
            "organization",
            self.role_parent_database_id("organization", org_node_id),
            key,
            builtin=builtin,
        )

    @lru_cache
    def enterprise_role_node_id(
        self, enterprise_node_id: str, role_id: str | int
    ) -> str:
        builtin = role_id in {"owners", "members"}
        return role_node_id(
            "enterprise",
            self.role_parent_database_id("enterprise", enterprise_node_id),
            role_id if builtin else int(role_id),
            builtin=builtin,
        )

    @lru_cache
    def secret_scanning_access(self):
        from openhound_github.models.secret_scanning_access import SecretScanningAccess

        return SecretScanningAccess(self)

    @lru_cache
    def repository_role_access(self):
        from openhound_github.models.repository_role_access import RepositoryRoleAccess

        return RepositoryRoleAccess(self)

    @lru_cache
    def role_permission_catalog(
        self, org_login: str
    ) -> tuple[dict[str, str | None], tuple[str, ...] | None]:
        """Read complete per-organization catalogs; older collections use static fallback."""
        targets = {}
        organization_permissions = None
        for table, target in [
            ("organization_fine_grained_permissions", "Organization"),
            ("repository_fine_grained_permissions", "Repository"),
        ]:
            exists = self._find_single_object(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema = ? AND table_name = ?",
                [self.schema, table],
            )
            if not exists:
                continue
            rows = self._find_all_objects(
                f"SELECT permissions FROM {self.schema}.{table} WHERE lower(org_login) = lower(?) AND collection_complete IS TRUE",
                [org_login],
            )
            if not rows:
                continue
            names = set()
            for (payload,) in rows:
                definitions = (
                    json.loads(payload) if isinstance(payload, str) else payload
                )
                names.update(item["name"] for item in definitions or [])
            if target == "Organization":
                organization_permissions = tuple(sorted(names))
            for name in names:
                if name in targets and targets[name] != target:
                    targets[name] = None
                    logger.warning(
                        "Ambiguous role permission %r in catalogs for organization %r",
                        name,
                        org_login,
                    )
                else:
                    targets[name] = target
        return targets, organization_permissions

    @lru_cache
    def org_id(self) -> str | None:
        res = self._find_single_object(
            f"""SELECT node_id FROM {self.schema}.organizations"""
        )
        return res

    @lru_cache
    def org_id_for_login(self, org_login: str) -> str | None:
        return self._find_single_object(
            f"""SELECT node_id FROM {self.schema}.organizations WHERE lower(login) = lower(?)""",
            [org_login],
        )

    @lru_cache
    def org_database_id_for_login(self, org_login: str) -> int | None:
        row = self._find_single_row(
            f"SELECT database_id FROM {self.schema}.organizations WHERE lower(login) = lower(?)",
            [org_login],
        )
        return row[0] if row else None

    @lru_cache
    def user_node_id_for_login(self, org_login: str, user_login: str) -> str | None:
        return self._find_single_object(
            f"""
            WITH candidate_users AS (
                SELECT 0 AS priority, u.id
                FROM {self.schema}.users u
                WHERE lower(u.org_login) = lower(?)
                  AND lower(u.login) = lower(?)

                UNION ALL

                SELECT 1 AS priority, eu.id
                FROM {self.schema}.enterprise_users eu
                JOIN {self.schema}.enterprise e
                  ON lower(e.slug) = lower(eu.enterprise_slug)
                JOIN {self.schema}.enterprise_organizations eo
                  ON eo.enterprise_node_id = e.id
                WHERE lower(eo.login) = lower(?)
                  AND lower(eu.login) = lower(?)
            )
            SELECT id
            FROM candidate_users
            ORDER BY priority
            LIMIT 1
            """,
            [org_login, user_login, org_login, user_login],
        )

    @lru_cache
    def org_login(self) -> str | None:
        res = self._find_single_object(
            f"""SELECT login FROM {self.schema}.organizations"""
        )
        return res

    @lru_cache
    def enterprise_id(self) -> str | None:
        res = self._find_single_object(f"""SELECT id FROM {self.schema}.enterprise""")
        return res

    @lru_cache
    def enterprise_id_for_organization(self, org_node_id: str) -> str | None:
        """Resolve only a collected, unambiguous enterprise parent."""
        rows = self._find_all_objects(
            f"""SELECT DISTINCT e.id FROM {self.schema}.enterprise e
            JOIN {self.schema}.enterprise_organizations o ON o.enterprise_node_id = e.id
            WHERE o.id = ?""",
            [org_node_id],
        )
        return rows[0][0] if len(rows) == 1 else None

    @lru_cache
    def enterprise_user_id_for_database_id(self, database_id: int) -> str | None:
        """Resolve an enterprise user's node ID from its GitHub database ID."""
        return self._find_single_object(
            f"SELECT id FROM {self.schema}.enterprise_users WHERE database_id = ? LIMIT 1",
            [database_id],
        )

    @lru_cache
    def enterprise_organization_id_for_login(self, login: str) -> str | None:
        """Resolve an enterprise organization's node ID from its login."""
        return self._find_single_object(
            f"SELECT id FROM {self.schema}.enterprise_organizations WHERE lower(login) = lower(?) LIMIT 1",
            [login],
        )

    @lru_cache
    def enterprise_organization_node_ids(self, enterprise_node_id: str):
        return self._find_all_objects(
            f"""SELECT id FROM {self.schema}.enterprise_organizations WHERE enterprise_node_id = ?""",
            [enterprise_node_id],
        )

    @lru_cache
    def enterprise_organization_builtin_role_node_ids(
        self, enterprise_node_id: str
    ) -> list[str]:
        """Resolve collected owners/members roles within this enterprise only."""
        rows = self._find_all_objects(
            f"""SELECT DISTINCT r.org_node_id, r.name
                FROM {self.schema}.org_roles r
                JOIN {self.schema}.organizations o ON o.node_id = r.org_node_id
                JOIN {self.schema}.enterprise_organizations eo ON eo.id = o.node_id
                WHERE eo.enterprise_node_id = ?
                    AND r.type = 'default' AND r.name IN ('owners', 'members')
                    AND o.database_id IS NOT NULL""",
            [enterprise_node_id],
        )
        return [
            node_id
            for org_node_id, name in rows
            if (node_id := self.org_role_node_id(org_node_id, name, builtin_only=True))
            is not None
        ]

    @lru_cache
    def is_tenant_organization_node_id(self, node_id: str) -> bool:
        """Return whether an organization belongs to the collected tenant."""
        collected_org_id = self._find_single_object(
            f"""SELECT node_id FROM {self.schema}.organizations WHERE node_id = ?""",
            [node_id],
        )
        if collected_org_id is not None:
            return True

        enterprise_org_id = self._find_single_object(
            f"""SELECT id FROM {self.schema}.enterprise_organizations WHERE id = ?""",
            [node_id],
        )
        return enterprise_org_id is not None

    @lru_cache
    def app_owner_is_collected(self, node_id: str, owner_type: str) -> bool:
        """Identity enrichment never counts as tenant or membership inventory."""
        if owner_type == "User":
            return self.is_collected_user_node_id(node_id)
        if owner_type == "Organization":
            return self.is_tenant_organization_node_id(node_id)
        if owner_type == "Enterprise":
            return self.enterprise_id() == node_id
        return False

    @lru_cache
    def has_app_owner(self, node_id: str, owner_type: str) -> bool:
        return (
            self._find_single_object(
                f"SELECT node_id FROM {self.schema}.app_owners WHERE node_id = ? AND type = ?",
                [node_id, owner_type],
            )
            is not None
        )

    @lru_cache
    def is_collected_user_node_id(self, node_id: str) -> bool:
        """Return whether a user node exists in collected organization or enterprise data."""
        organization_user_id = self._find_single_object(
            f"""SELECT id FROM {self.schema}.users WHERE id = ?""",
            [node_id],
        )
        if organization_user_id is not None:
            return True

        enterprise_user_id = self._find_single_object(
            f"""SELECT id FROM {self.schema}.enterprise_users WHERE id = ?""",
            [node_id],
        )
        return enterprise_user_id is not None

    @lru_cache
    def _enterprise_runner_group_identity_for_inherited_org_group(
        self, org_node_id: str, group_name: str
    ) -> tuple[str, int] | None:
        rows = self._find_all_objects(
            f"""
            WITH candidate_groups AS (
                SELECT erg.enterprise_node_id, erg.id
                FROM {self.schema}.enterprise_runner_groups erg
                JOIN {self.schema}.enterprise_organizations eo
                  ON eo.enterprise_node_id = erg.enterprise_node_id
                WHERE eo.id = ?
                  AND erg.visibility = 'all'
                  AND erg.name = ?

                UNION

                SELECT erg.enterprise_node_id, erg.id
                FROM {self.schema}.enterprise_runner_groups erg
                JOIN {self.schema}.enterprise_runner_group_organizations ergo
                  ON ergo.enterprise_node_id = erg.enterprise_node_id
                 AND ergo.runner_group_id = erg.id
                WHERE ergo.node_id = ?
                  AND erg.name = ?
            )
            SELECT enterprise_node_id, id
            FROM candidate_groups
            """,
            [org_node_id, group_name, org_node_id, group_name],
        )
        if not rows or len(rows) != 1:
            return None

        enterprise_node_id, runner_group_id = rows[0]
        return str(enterprise_node_id), int(runner_group_id)

    @lru_cache
    def enterprise_runner_group_node_id_for_inherited_org_group(
        self, org_node_id: str, group_name: str
    ) -> str | None:
        identity = self._enterprise_runner_group_identity_for_inherited_org_group(
            org_node_id, group_name
        )
        if not identity:
            return None

        enterprise_node_id, runner_group_id = identity
        return runner_group_node_id(enterprise_node_id, runner_group_id)

    @lru_cache
    def enterprise_runner_group_restricted_to_workflows_for_inherited_org_group(
        self, org_node_id: str, group_name: str
    ) -> bool | None:
        identity = self._enterprise_runner_group_identity_for_inherited_org_group(
            org_node_id, group_name
        )
        if not identity:
            return None

        enterprise_node_id, runner_group_id = identity
        row = self._find_single_row(
            f"""
            SELECT restricted_to_workflows
            FROM {self.schema}.enterprise_runner_groups
            WHERE enterprise_node_id = ?
              AND id = ?
            """,
            [enterprise_node_id, runner_group_id],
        )
        if row is None or row[0] is None:
            return None
        return bool(row[0])

    @lru_cache
    def enterprise_runner_node_ids_for_inherited_org_group(
        self, org_node_id: str, group_name: str
    ):
        identity = self._enterprise_runner_group_identity_for_inherited_org_group(
            org_node_id, group_name
        )
        if not identity:
            return []

        enterprise_node_id, runner_group_id = identity
        rows = self._find_all_objects(
            f"""
            SELECT runner_id
            FROM {self.schema}.enterprise_runner_group_memberships
            WHERE enterprise_node_id = ?
              AND runner_group_id = ?
            """,
            [enterprise_node_id, runner_group_id],
        )
        return [
            (runner_node_id(enterprise_node_id, int(runner_id)),)
            for (runner_id,) in rows
        ]

    @staticmethod
    def _json_list(raw_value: Any) -> list[Any]:
        if raw_value is None:
            return []
        if isinstance(raw_value, str):
            try:
                raw_value = json.loads(raw_value)
            except json.JSONDecodeError:
                return []
        if isinstance(raw_value, list):
            return raw_value
        return []

    @classmethod
    def _runner_label_names(cls, raw_labels: Any) -> set[str]:
        names: set[str] = set()
        for label in cls._json_list(raw_labels):
            if isinstance(label, dict):
                name = label.get("name")
            else:
                name = label
            if name is not None:
                names.add(str(name).casefold())
        return names

    @staticmethod
    def _runner_group_allows_repository(
        *,
        repository_node_id: str,
        repository_visibility: str | None,
        runner_group_visibility: str | None,
        allows_public_repositories: bool | None,
        accessible_repo_node_ids: set[str],
    ) -> bool:
        if runner_group_visibility == "all":
            in_scope = True
        elif runner_group_visibility == "private":
            in_scope = repository_visibility in {"private", "internal"}
        else:
            in_scope = repository_node_id in accessible_repo_node_ids

        if not in_scope:
            return False

        if allows_public_repositories is False:
            return repository_visibility in {"private", "internal"}

        return True

    @lru_cache
    def _workflow_job_runner_matches(
        self,
        repository_node_id: str,
        org_login: str,
        group_name: str | None,
        labels: tuple[str, ...],
    ) -> list[tuple[str, bool | None]]:
        """Return accessible self-hosted runners matching a static runs-on selector."""
        if not group_name and not labels:
            return []

        repository = self._find_single_row(
            f"""
            SELECT visibility, actions_enabled
            FROM {self.schema}.repositories
            WHERE node_id = ?
              AND org_login = ?
            """,
            [repository_node_id, org_login],
        )
        if not repository:
            return []

        repository_visibility, actions_enabled = repository
        required_labels = {str(label).casefold() for label in labels}
        matching_runners: list[tuple[int, str, bool | None]] = []
        seen_runner_node_ids: set[str] = set()

        def add_matching_runner(
            source_order: int,
            node_id: str,
            raw_labels: Any,
            ephemeral: bool | None,
        ) -> None:
            if node_id in seen_runner_node_ids:
                return
            if not required_labels.issubset(self._runner_label_names(raw_labels)):
                return
            seen_runner_node_ids.add(node_id)
            matching_runners.append((source_order, node_id, ephemeral))

        if group_name is None:
            for runner_id, raw_labels, ephemeral in self._find_all_objects(
                f"""
                SELECT id, labels, ephemeral
                FROM {self.schema}.repo_runners
                WHERE repository_node_id = ?
                """,
                [repository_node_id],
            ):
                add_matching_runner(
                    0,
                    runner_node_id(repository_node_id, int(runner_id)),
                    raw_labels,
                    ephemeral,
                )

        if actions_enabled is not True:
            return []

        org_node_id = self.org_id_for_login(org_login)
        if not org_node_id:
            return [
                (node_id, ephemeral)
                for _source_order, node_id, ephemeral in sorted(
                    matching_runners,
                    key=lambda runner: (runner[0], runner[1]),
                )
            ]

        for (
            runner_group_id,
            runner_group_name,
            runner_group_visibility,
            allows_public_repositories,
            restricted_to_workflows,
            inherited,
            raw_accessible_repo_node_ids,
        ) in self._find_all_objects(
            f"""
            SELECT
                runner_group_id,
                runner_group_name,
                runner_group_visibility,
                allows_public_repositories,
                restricted_to_workflows,
                inherited,
                accessible_repo_node_ids
            FROM {self.schema}.org_runner_group_access
            WHERE org_login = ?
            """,
            [org_login],
        ):
            if group_name is not None and runner_group_name != group_name:
                continue
            if restricted_to_workflows is not False:
                continue

            accessible_repo_node_ids = {
                str(node_id)
                for node_id in self._json_list(raw_accessible_repo_node_ids)
            }
            if not self._runner_group_allows_repository(
                repository_node_id=repository_node_id,
                repository_visibility=repository_visibility,
                runner_group_visibility=runner_group_visibility,
                allows_public_repositories=allows_public_repositories,
                accessible_repo_node_ids=accessible_repo_node_ids,
            ):
                continue

            if inherited:
                if (
                    self.enterprise_runner_group_restricted_to_workflows_for_inherited_org_group(
                        org_node_id, runner_group_name
                    )
                    is not False
                ):
                    continue
                identity = (
                    self._enterprise_runner_group_identity_for_inherited_org_group(
                        org_node_id, runner_group_name
                    )
                )
                if not identity:
                    continue
                enterprise_node_id, enterprise_runner_group_id = identity
                for runner_id, raw_labels, ephemeral in self._find_all_objects(
                    f"""
                    SELECT r.id, r.labels, r.ephemeral
                    FROM {self.schema}.enterprise_runner_group_memberships m
                    JOIN {self.schema}.enterprise_runners r
                      ON r.enterprise_node_id = m.enterprise_node_id
                     AND r.id = m.runner_id
                    WHERE m.enterprise_node_id = ?
                      AND m.runner_group_id = ?
                    """,
                    [enterprise_node_id, enterprise_runner_group_id],
                ):
                    add_matching_runner(
                        2,
                        runner_node_id(enterprise_node_id, int(runner_id)),
                        raw_labels,
                        ephemeral,
                    )
                continue

            for runner_id, raw_labels, ephemeral in self._find_all_objects(
                f"""
                SELECT r.id, r.labels, r.ephemeral
                FROM {self.schema}.org_runner_group_memberships m
                JOIN {self.schema}.org_runners r
                  ON r.org_login = m.org_login
                 AND r.id = m.runner_id
                WHERE m.org_login = ?
                  AND m.runner_group_id = ?
                """,
                [org_login, runner_group_id],
            ):
                add_matching_runner(
                    1,
                    runner_node_id(org_node_id, int(runner_id)),
                    raw_labels,
                    ephemeral,
                )

        return [
            (node_id, ephemeral)
            for _source_order, node_id, ephemeral in sorted(
                matching_runners,
                key=lambda runner: (runner[0], runner[1]),
            )
        ]

    @lru_cache
    def workflow_job_runner_node_ids(
        self,
        repository_node_id: str,
        org_login: str,
        group_name: str | None,
        labels: tuple[str, ...],
    ) -> list[str]:
        """Return accessible self-hosted runner node IDs matching a static selector."""
        return [
            runner_node_id
            for runner_node_id, _ephemeral in self._workflow_job_runner_matches(
                repository_node_id,
                org_login,
                group_name,
                labels,
            )
        ]

    @lru_cache
    def workflow_job_interceptable_runner_node_ids(
        self,
        repository_node_id: str,
        org_login: str,
        group_name: str | None,
        labels: tuple[str, ...],
    ) -> list[str]:
        """Return matching runner node IDs not explicitly marked ephemeral."""
        return [
            runner_node_id
            for runner_node_id, ephemeral in self._workflow_job_runner_matches(
                repository_node_id,
                org_login,
                group_name,
                labels,
            )
            if ephemeral is not True
        ]

    @lru_cache
    def workflow_step_secret_references(
        self, job_node_id: str
    ) -> tuple[tuple[str, str | None], ...]:
        """Return each referenced secret name with its step's environment."""
        references = {}
        for raw_references, environment in self._find_all_objects(
            f"""
            SELECT secret_references, job_environment
            FROM {self.schema}.workflow_steps
            WHERE job_node_id = ?
            """,
            [job_node_id],
        ):
            for reference in self._json_list(raw_references):
                if isinstance(reference, dict) and reference.get("name") is not None:
                    name = str(reference["name"])
                    references.setdefault((name.casefold(), environment), (name, environment))
        return tuple(references.values())

    @lru_cache
    def enterprise_idp_for_scope(
        self, enterprise_node_id: str
    ) -> tuple[str | None, str | None] | None:
        return self._find_single_row(
            f"""SELECT issuer, sso_url
            FROM {self.schema}.saml_provider
            WHERE environment_node_id = ? AND environment_type = 'enterprise'
            LIMIT 1""",
            [enterprise_node_id],
        )

    @lru_cache
    def warn_missing_legacy_scim_okta_tenant_once(
        self, enterprise_node_id: str, enterprise_name: str
    ) -> None:
        logger.warning(
            "Legacy SCIM correlations are enabled for GitHub enterprise '%s' "
            "(%s), but no Okta tenant could be derived from its SAML provider; "
            "skipping IdP-to-SCIM group edges.",
            enterprise_name,
            enterprise_node_id,
        )

    @lru_cache
    def org_login_for_id(self, org_node_id: str) -> str | None:
        return self._find_single_object(
            f"""SELECT login FROM {self.schema}.organizations WHERE node_id = ?""",
            [org_node_id],
        )

    @lru_cache
    def enterprise_team_node_id(self, enterprise_node_id: str, team_id: int) -> str:
        """Prefer a native ID observed in this enterprise; otherwise derive it."""
        rows = self._find_all_objects(
            f"""SELECT DISTINCT t.node_id
            FROM {self.schema}.projected_enterprise_teams t
            JOIN {self.schema}.enterprise_organizations o ON lower(o.login) = lower(t.org_login)
            WHERE o.enterprise_node_id = ? AND t.id = ? AND t.node_id IS NOT NULL
            UNION
            SELECT native_node_id FROM {self.schema}.enterprise_teams
            WHERE enterprise_node_id = ? AND id = ? AND native_node_id IS NOT NULL""",
            [enterprise_node_id, team_id, enterprise_node_id, team_id],
        )
        if rows:
            if len(rows) != 1:
                raise ValueError(
                    "Conflicting native enterprise-team IDs in collected observations"
                )
            return str(rows[0][0])
        return enterprise_team_node_id(enterprise_node_id, team_id)

    @lru_cache
    def external_group_for_team(
        self, org_login: str, team_database_id: int
    ) -> tuple[int, str] | None:
        row = self._find_single_row(
            f"""
            SELECT external_group_id, external_group_name
            FROM {self.schema}.team_external_groups
            WHERE org_login = ?
              AND team_database_id = ?
            """,
            [org_login, team_database_id],
        )
        if row is None:
            return None
        return int(row[0]), str(row[1])

    @lru_cache
    def scim_group_has_member(
        self, scope_node_id: str, group_id: str, user_id: str
    ) -> bool:
        """Check whether group-side conversion already emits this membership."""
        row = self._find_single_row(
            f"""
            SELECT 1
            FROM {self.schema}.enterprise_scim_groups g,
                 json_each(g.members) member
            WHERE g.enterprise_node_id = ? AND g.id = ?
              AND json_extract_string(member.value, '$.value') = ?
            LIMIT 1
            """,
            [scope_node_id, group_id, user_id],
        )
        return row is not None

    @lru_cache
    def scim_group_id_for_team_external_group(
        self, org_login: str, external_group_name: str
    ) -> str | None:
        rows = self._find_all_objects(
            f"""
            SELECT DISTINCT esg.id
            FROM {self.schema}.enterprise_scim_groups esg
            JOIN {self.schema}.enterprise_organizations eo
              ON eo.enterprise_node_id = esg.enterprise_node_id
            WHERE eo.login = ?
              AND esg.display_name = ?
            """,
            [org_login, external_group_name],
        )
        if not rows or len(rows) != 1:
            return None
        return str(rows[0][0])

    @lru_cache
    def external_identity_id_for_guid(
        self, guid: str, environment_node_id: str
    ) -> str | None:
        """Match source-exact resource and GitHub scope IDs; reject ambiguity."""
        rows = self._find_all_objects(
            f"""SELECT DISTINCT id FROM {self.schema}.external_identities
            WHERE guid = ? AND environment_node_id = ?""",
            [guid, environment_node_id],
        )
        return str(rows[0][0]) if rows and len(rows) == 1 else None

    @lru_cache
    def github_user_id_for_scim_guid(
        self, guid: str, environment_node_id: str
    ) -> str | None:
        """Resolve a scoped SCIM identity to its explicitly mapped GitHub user."""
        identity_id = self.external_identity_id_for_guid(guid, environment_node_id)
        if not identity_id:
            return None
        rows = self._find_all_objects(
            f"""SELECT DISTINCT json_extract_string(\"user\", '$.id')
            FROM {self.schema}.external_identities
            WHERE id = ? AND guid = ? AND environment_node_id = ?""",
            [identity_id, guid, environment_node_id],
        )
        return str(rows[0][0]) if rows and len(rows) == 1 and rows[0][0] else None

    @lru_cache
    def repository_node_ids(self):
        return self._find_all_objects(
            f"""SELECT node_id FROM {self.schema}.repositories""",
        )

    @lru_cache
    def repository_node_ids_for_org(self, org_login: str):
        return self._find_all_objects(
            f"""SELECT node_id FROM {self.schema}.repositories WHERE org_login = ?""",
            [org_login],
        )

    @lru_cache
    def repository_node_id_for_database_id(
        self, database_id: int, org_login: str
    ) -> str | None:
        """Resolve a repository node by database ID within its organization."""
        return self._find_single_object(
            f"SELECT node_id FROM {self.schema}.repositories WHERE database_id = ? AND lower(org_login) = lower(?) LIMIT 1",
            [database_id, org_login],
        )

    @lru_cache
    def private_repository_node_ids(self):
        return self._find_all_objects(
            f"""SELECT node_id FROM {self.schema}.repositories WHERE visibility = 'private' or visibility = 'internal'""",
        )

    @lru_cache
    def private_repository_node_ids_for_org(self, org_login: str):
        return self._find_all_objects(
            f"""SELECT node_id FROM {self.schema}.repositories WHERE org_login = ? AND (visibility = 'private' or visibility = 'internal')""",
            [org_login],
        )

    @lru_cache
    def actions_enabled_repository_node_ids_for_org(self, org_login: str):
        return self._find_all_objects(
            f"""SELECT node_id FROM {self.schema}.repositories WHERE org_login = ? AND actions_enabled = true""",
            [org_login],
        )

    @lru_cache
    def canonical_scope_target_count(
        self, org_login: str, scope_type: str, scope: str
    ) -> int:
        if (scope_type, scope) == ("repository_branch_creation", "unrestricted"):
            return len(self.branch_creation_repositories_for_org(org_login))
        predicates = {
            ("repository", "all"): ("repositories", "true"),
            ("repository", "private_or_internal"): (
                "repositories",
                "visibility IN ('private', 'internal')",
            ),
            ("runner_group", "all"): (
                "org_runner_group_access",
                "runner_group_visibility = 'all' "
                "AND allows_public_repositories IS NOT FALSE",
            ),
            ("runner_group", "private_or_internal"): (
                "org_runner_group_access",
                "runner_group_visibility = 'private' OR "
                "(runner_group_visibility = 'all' "
                "AND allows_public_repositories = false)",
            ),
            ("organization_secret", "all"): (
                "organization_secrets",
                "visibility = 'all'",
            ),
            ("organization_secret", "private_or_internal"): (
                "organization_secrets",
                "visibility = 'private'",
            ),
            ("organization_variable", "all"): (
                "organization_variables",
                "visibility = 'all'",
            ),
            ("organization_variable", "private_or_internal"): (
                "organization_variables",
                "visibility = 'private'",
            ),
        }
        target = predicates.get((scope_type, scope))
        if target is None:
            return 0
        table, predicate = target
        row = self._find_single_row(
            f"SELECT COUNT(*) FROM {self.schema}.{table} "
            f"WHERE lower(org_login) = lower(?) AND ({predicate})",
            [org_login],
        )
        return int(row[0]) if row else 0

    @lru_cache
    def canonical_scope_has_targets(
        self, org_login: str, scope_type: str, scope: str
    ) -> bool:
        return self.canonical_scope_target_count(org_login, scope_type, scope) > 0

    @lru_cache
    def branch_creation_repositories_for_org(self, org_login: str):
        return self._find_all_objects(
            f"""SELECT DISTINCT r.node_id
            FROM {self.schema}.repositories r
            JOIN {self.schema}.repositories_allowing_branch_creation eligible
              ON eligible.repository_node_id = r.node_id
            WHERE lower(r.org_login) = lower(?)""",
            [org_login],
        )

    @lru_cache
    def deploy_key_branch_targets(
        self, repository_node_id: str
    ) -> tuple[bool, tuple[str, ...]]:
        """Resolve conservative branch capabilities without deploy key bypass authority."""
        if self.repository_branch_ruleset_count(repository_node_id) != 0:
            return False, ()

        # Branch refs can miss classic rules that match only future branch names.
        rows = self._find_all_objects(
            f"""SELECT DISTINCT eligible.repository_node_id IS NOT NULL AND EXISTS (
                SELECT 1 FROM {self.schema}.repositories_graphql repo
                WHERE repo.id = evidence.repository_node_id
                  AND repo.branch_protection_rule_count = (
                      SELECT count(DISTINCT rule.id)
                      FROM {self.schema}.branch_protection_rules rule
                      WHERE rule.repository_node_id = repo.id
                        AND rule.pattern IS NOT NULL
                        AND rule.blocks_creations IS NOT NULL
                        AND rule.restricts_pushes IS NOT NULL
                  )
            ), branch.id
            FROM {self.schema}.repositories_with_branch_creation_evidence evidence
            LEFT JOIN {self.schema}.repositories_allowing_branch_creation eligible
              ON eligible.repository_node_id = evidence.repository_node_id
            LEFT JOIN {self.schema}.branches branch
              ON branch.repository_node_id = evidence.repository_node_id
             AND branch.branch_protection_rule IS NULL
            WHERE evidence.repository_node_id = ?
            ORDER BY branch.id""",
            [repository_node_id],
        )
        if not rows:
            return False, ()
        return rows[0][0], tuple(branch_id for _, branch_id in rows if branch_id)

    @lru_cache
    def branch_creation_scope_available(self, org_login: str, org_node_id: str) -> bool:
        return self.canonical_scope_is_collected(
            org_login, org_node_id, "repository_branch_creation", "unrestricted"
        )

    @lru_cache
    def canonical_scope_is_collected(
        self, org_login: str, org_node_id: str, scope_type: str, scope: str
    ) -> bool:
        """Older collections may predate this scope; do not emit dangling edges."""
        row = self._find_single_row(
            f"""SELECT EXISTS (
                SELECT 1 FROM {self.schema}.scopes
                WHERE lower(org_login) = lower(?) AND org_node_id = ?
                  AND scope_type = ? AND scope = ?
            )""",
            [org_login, org_node_id, scope_type, scope],
        )
        return bool(row and row[0])

    def _branch_creation_repositories_for_access(
        self,
        org_login: str,
        *,
        access_query: str,
        access_parameters: list,
        restriction_bypass_query: str,
        bypass_reason: str,
        exclude_shared: bool = False,
    ):
        """Intersect authorized repository candidates with shared protection gates.

        SQL fragments are internal credential policies, not user input. The access
        query supplies repository_node_id and any actor evidence used by its
        bypass query. Unknown restrictions cannot be bypassed, even when an
        actor's bypass predicate succeeds. Missing collection evidence and
        repositories outside the target organization never qualify.
        """
        return self._find_all_objects(
            f"""WITH access AS ({access_query})
            SELECT DISTINCT r.node_id,
                CASE WHEN shared.repository_node_id IS NOT NULL
                     THEN 'shared_creation_eligibility' ELSE ? END AS reason
            FROM access
            JOIN {self.schema}.repositories r
              ON r.node_id = access.repository_node_id
            JOIN {self.schema}.repositories_with_branch_creation_evidence evidence
              ON evidence.repository_node_id = r.node_id
            LEFT JOIN {self.schema}.repositories_allowing_branch_creation shared
              ON shared.repository_node_id = r.node_id
            WHERE lower(r.org_login) = lower(?)
              AND (? = false OR shared.repository_node_id IS NULL)
              AND NOT EXISTS (
                  SELECT 1 FROM {self.schema}.branch_creation_restrictions restriction
                  WHERE restriction.repository_node_id = r.node_id
                    AND (
                        restriction.reason <> 'broad_creation_restriction'
                        OR NOT coalesce(({restriction_bypass_query}), false)
                    )
              )""",
            [*access_parameters, bypass_reason, org_login, exclude_shared],
        )

    @lru_cache
    def installation_identity(self, installation_id: int, org_login: str) -> str | None:
        row = self._find_single_row(
            f"SELECT account FROM {self.schema}.app_installations WHERE id = ? AND target_type = 'Organization' AND lower(coalesce(nullif(environment_slug, ''), org_login)) = lower(?)",
            [installation_id, org_login],
        )
        account = (
            json.loads(row[0])
            if row and isinstance(row[0], str)
            else (row[0] if row else None)
        )
        target_id = account.get("id") if isinstance(account, dict) else None
        if target_id is None:
            target_id = self.org_database_id_for_login(org_login)
        return canonical_installation_node_id(
            installation_id, "Organization", target_id
        )

    @lru_cache
    def _installation_reference_match(self, access_alias: str) -> str:
        """Match legacy and target-qualified references in their organization."""
        _validate_schema_identifier(access_alias)
        rows = self._find_all_objects(
            f"SELECT DISTINCT id, coalesce(nullif(environment_slug, ''), org_login) FROM {self.schema}.app_installations WHERE id > 0 AND target_type = 'Organization'"
        )
        cases = []
        for iid, org_login in rows:
            node_id = self.installation_identity(iid, org_login)
            if node_id is None:
                continue
            quoted_org = str(org_login).replace("'", "''")
            cases.append(
                f"WHEN i.id = {int(iid)} AND lower(coalesce(nullif(i.environment_slug, ''), i.org_login)) = lower('{quoted_org}') THEN '{node_id}'"
            )
        current = "CASE " + " ".join(cases) + " ELSE NULL END" if cases else "NULL"
        old_cases = " ".join(
            f"WHEN {int(iid)} THEN '{legacy_compact_installation_node_id(int(iid))}'"
            for iid, _ in rows
        )
        compact = f"CASE i.id {old_cases} ELSE NULL END" if old_cases else "NULL"
        return (
            f"{access_alias}.installation_node_id IN ("
            f"'GH_AppInstallation_' || CAST(i.id AS VARCHAR), CAST(i.id AS VARCHAR), {current}, {compact})"
        )

    @lru_cache
    def app_installation_branch_creation_repositories(
        self, installation_id: int, org_login: str, exclude_shared: bool = False
    ):
        """Supply App-specific access and allowance policies to shared evaluation."""
        return self._branch_creation_repositories_for_access(
            org_login,
            access_query=f"""SELECT r.node_id AS repository_node_id, i.app_slug
            FROM {self.schema}.app_installations i
            JOIN {self.schema}.repositories r
              ON lower(r.org_login) = lower(coalesce(nullif(i.environment_slug, ''), i.org_login))
            WHERE i.id = ?
              AND i.target_type = 'Organization' AND i.suspended_at IS NULL
              AND json_extract_string(i.permissions, '$.contents') = 'write'
              AND (
                  i.repository_selection = 'all'
                  OR (i.repository_selection = 'selected' AND EXISTS (
                      SELECT 1 FROM {self.schema}.app_installation_repo_access repo_access
                      WHERE {self._installation_reference_match("repo_access")}
                        AND repo_access.repository_database_id = r.database_id
                        AND lower(repo_access.org_login) = lower(r.org_login)
                  ))
              )""",
            access_parameters=[installation_id],
            restriction_bypass_query=f"""EXISTS (
                SELECT 1 FROM {self.schema}.branch_protection_rules rule,
                    UNNEST(json_extract(rule.push_allowances, '$.nodes')::JSON[]) AS t(node)
                WHERE rule.id = restriction.rule_id
                  AND rule.repository_node_id = r.node_id
                  AND coalesce(node->>'$.actor.__typename', node->>'$.actor.typename') = 'App'
                  AND nullif(node->>'$.actor.id', '') IS NOT NULL
                  AND lower(node->>'$.actor.slug') = lower(access.app_slug)
            )""",
            bypass_reason="app_push_allowance",
            exclude_shared=exclude_shared,
        )

    def _pat_branch_creation_access_query(self) -> str:
        """Authorized repository candidates, capped by the token owner's roles."""
        return f"""WITH RECURSIVE
        context(owner_id, org_login, grant_id, selection) AS (VALUES (?, ?, ?, ?)),
        actor_teams(team_id) AS (
            SELECT tm.team_id FROM {self.schema}.team_members tm, context c
            WHERE tm.id = c.owner_id
            UNION
            SELECT json_extract_string(t.parent_team, '$.id')
            FROM {self.schema}.teams t JOIN actor_teams a ON a.team_id = t.id
            WHERE json_extract_string(t.parent_team, '$.id') IS NOT NULL
        ),
        org_authority(base_role) AS (
            SELECT CASE WHEN u.role = 'ADMIN' THEN 'admin' ELSE roles.base_role END
            FROM {self.schema}.users u CROSS JOIN context c
            LEFT JOIN {self.schema}.org_roles roles
              ON lower(roles.org_login) = lower(u.org_login)
             AND roles.name = CASE WHEN u.role = 'ADMIN' THEN 'owners' ELSE 'members' END
            WHERE u.id = c.owner_id AND lower(u.org_login) = lower(c.org_login)
              AND u.role IN ('ADMIN', 'MEMBER') AND roles.name IS NOT NULL
            UNION
            SELECT roles.base_role
            FROM {self.schema}.org_roles roles CROSS JOIN context c
            WHERE lower(roles.org_login) = lower(c.org_login) AND (
                EXISTS (SELECT 1 FROM {self.schema}.org_role_members members
                    WHERE members.node_id = c.owner_id
                      AND lower(members.org_login) = lower(roles.org_login)
                      AND members.org_role_name = roles.name)
                OR EXISTS (SELECT 1 FROM {self.schema}.org_role_teams teams
                    WHERE teams.node_id IN (SELECT team_id FROM actor_teams)
                      AND lower(teams.org_login) = lower(roles.org_login)
                      AND teams.org_role_name = roles.name)
            )
        ),
        repository_authority(repository_node_id, role_id, admin_bypass) AS (
            SELECT assignments.repo_node_id, roles.id,
                coalesce(assignments.role_name = 'admin'
                    OR coalesce(assignments.base_role, roles.base_role) = 'admin'
                    OR json_contains(assignments.role_permissions, '"push_protected_branch"')
                    OR json_contains(roles.permissions, '"push_protected_branch"'), false)
            FROM {self.schema}.repo_role_assignments assignments CROSS JOIN context c
            LEFT JOIN {self.schema}.repo_roles roles
              ON roles.repository_node_id = assignments.repo_node_id
             AND roles.name = assignments.role_name
            WHERE (
                (lower(assignments.assignee_type) = 'user' AND assignments.node_id = c.owner_id)
                OR (lower(assignments.assignee_type) = 'team'
                    AND assignments.node_id IN (SELECT team_id FROM actor_teams))
            ) AND (assignments.role_name IN ('write', 'maintain', 'admin')
                OR coalesce(assignments.base_role, roles.base_role) IN ('write', 'maintain', 'admin'))
            UNION ALL
            SELECT r.node_id, roles.id, authority.base_role = 'admin'
            FROM {self.schema}.repositories r CROSS JOIN context c CROSS JOIN org_authority authority
            JOIN {self.schema}.repo_roles roles
              ON roles.repository_node_id = r.node_id AND roles.name = authority.base_role
            WHERE lower(r.org_login) = lower(c.org_login)
              AND authority.base_role IN ('write', 'maintain', 'admin')
        )
        SELECT r.node_id AS repository_node_id, c.owner_id,
            bool_or(authority.admin_bypass) AS admin_bypass
        FROM repository_authority authority
        JOIN {self.schema}.repositories r ON r.node_id = authority.repository_node_id
        JOIN {self.schema}.role_can_create_branch creation
          ON creation.id = authority.role_id AND creation.repository_node_id = r.node_id
        CROSS JOIN context c
        WHERE lower(r.org_login) = lower(c.org_login)
          AND (c.selection = 'all' OR (c.selection IN ('selected', 'subset') AND EXISTS (
              SELECT 1 FROM {self.schema}.pat_repo_access granted
              WHERE granted.pat_id = c.grant_id AND granted.node_id = r.node_id
                AND lower(granted.org_login) = lower(c.org_login)
          )))
        GROUP BY r.node_id, c.owner_id"""

    @lru_cache
    def pat_branch_creation_scope_authorized(
        self, owner_id: str, org_login: str, grant_id: int
    ) -> bool:
        """All-repository token selection alone never establishes scope authority."""
        row = self._find_single_row(
            f"""WITH access AS ({self._pat_branch_creation_access_query()})
            SELECT NOT EXISTS (
                SELECT 1 FROM {self.schema}.repositories_allowing_branch_creation shared
                JOIN {self.schema}.repositories r ON r.node_id = shared.repository_node_id
                WHERE lower(r.org_login) = lower(?)
                  AND NOT EXISTS (SELECT 1 FROM access WHERE access.repository_node_id = r.node_id)
            )""",
            [owner_id, org_login, grant_id, "all", org_login],
        )
        return bool(row and row[0])

    @lru_cache
    def pat_branch_creation_repositories(
        self,
        owner_id: str,
        org_login: str,
        grant_id: int,
        selection: str,
        exclude_shared: bool = False,
    ):
        return self._branch_creation_repositories_for_access(
            org_login,
            access_query=self._pat_branch_creation_access_query(),
            access_parameters=[owner_id, org_login, grant_id, selection],
            restriction_bypass_query="restriction.is_admin_enforced IS FALSE AND access.admin_bypass",
            bypass_reason="owner_creation_capability",
            exclude_shared=exclude_shared,
        )

    @lru_cache
    def actions_enabled_repositories_for_org(self, org_login: str) -> str | None:
        return self._find_single_object(
            f"""SELECT actions_enabled_repositories FROM {self.schema}.organizations WHERE login = ?""",
            [org_login],
        )

    @lru_cache
    def branch_node_ids_for_org(self, org_login: str):
        return self._find_all_objects(
            f"""
            SELECT b.repository_node_id, b.id
            FROM {self.schema}.branches b
            JOIN {self.schema}.repositories r
              ON r.node_id = b.repository_node_id
            WHERE r.org_login = ?
            """,
            [org_login],
        )

    @lru_cache
    def repository_branch_ruleset_count(self, repository_node_id: str) -> int | None:
        row = self._find_single_row(
            f"""SELECT branch_ruleset_count FROM {self.schema}.repositories_graphql WHERE id = ?""",
            [repository_node_id],
        )
        if row is None or row[0] is None:
            return None
        return int(row[0])

    @lru_cache
    def repository_graphql_counts(
        self, repository_node_id: str
    ) -> tuple[int | None, int | None, int | None]:
        row = self._find_single_row(
            f"""
            SELECT branch_count, environment_count, deploy_key_count
            FROM {self.schema}.repositories_graphql
            WHERE id = ?
            """,
            [repository_node_id],
        )
        if row is None:
            return None, None, None
        return (
            None if row[0] is None else int(row[0]),
            None if row[1] is None else int(row[1]),
            None if row[2] is None else int(row[2]),
        )

    @lru_cache
    def repository_workflow_permissions(
        self, repository_node_id: str
    ) -> tuple[str | None, bool | None] | None:
        row = self._find_single_row(
            f"""
            SELECT
                repository_default_workflow_permissions,
                repository_can_approve_pull_request_reviews
            FROM {self.schema}.workflows
            WHERE repository_node_id = ?
            ORDER BY
                repository_default_workflow_permissions IS NULL,
                repository_can_approve_pull_request_reviews IS NULL
            LIMIT 1
            """,
            [repository_node_id],
        )
        if row is None:
            return None

        default_workflow_permissions, can_approve_pull_request_reviews = row
        return (
            default_workflow_permissions,
            (
                None
                if can_approve_pull_request_reviews is None
                else bool(can_approve_pull_request_reviews)
            ),
        )

    @lru_cache
    def repository_default_branch_collected(self, repository_node_id: str) -> bool:
        """Return whether the repository's REST default branch was collected."""
        row = self._find_single_row(
            f"""
            SELECT EXISTS (
                SELECT 1
                FROM {self.schema}.repositories r
                JOIN {self.schema}.branches b
                  ON b.repository_node_id = r.node_id
                 AND b.name = r.default_branch
                WHERE r.node_id = ?
                  AND r.default_branch IS NOT NULL
            )
            """,
            [repository_node_id],
        )
        return bool(row and row[0])

    @lru_cache
    def idp(self) -> list:
        return self._find_all_objects(
            f"""SELECT id, issuer, sso_url FROM {self.schema}.saml_provider"""
        )

    @lru_cache
    def idp_for_environment(self, environment_slug: str) -> list:
        return self._find_all_objects(
            f"""SELECT id, issuer, sso_url, environment_node_id, environment_name, environment_type FROM {self.schema}.saml_provider WHERE environment_slug = ?""",
            [environment_slug],
        )

    @lru_cache
    def identity_providers_for_environment(self, environment_slug: str) -> list:
        """Return provider context without duplicating it on external identity nodes."""
        rows = self._find_all_objects(
            f"""SELECT id, issuer, sso_url, environment_node_id, environment_name,
                       environment_type, 'saml' AS federation_type
                FROM {self.schema}.saml_provider WHERE environment_slug = ?
                UNION ALL
                SELECT id, NULL, NULL, environment_node_id, environment_name,
                       'enterprise', 'oidc'
                FROM {self.schema}.oidc_provider WHERE environment_slug = ?""",
            [environment_slug, environment_slug],
        )

        if len(rows) > 1:
            logger.warning(
                "Multiple identity providers found for environment '%s'; skipping ambiguous provider association",
                environment_slug,
            )
            return []
        return rows

    @lru_cache
    def app_node_ids_owned_by(self, owner_node_id: str, owner_type: str):
        """Resolve registration ownership, independent of installation context."""
        account = {
            "Organization": ("organizations", "node_id"),
            "Enterprise": ("enterprise", "id"),
        }.get(owner_type)
        if not account:
            return []
        table, column = account
        return self._find_all_objects(
            f"""SELECT DISTINCT a.node_id
            FROM {self.schema}.applications a
            WHERE nullif(a.node_id, '') IS NOT NULL
              AND json_extract_string(a.owner, '$.node_id') = ?
              AND lower(json_extract_string(a.owner, '$.type')) = lower(?)
              AND EXISTS (
                  SELECT 1 FROM {self.schema}.{table} account
                  WHERE account.{column} = ?
              )""",
            [owner_node_id, owner_type, owner_node_id],
        )

    @lru_cache
    def app_node_id(self, app_slug: str) -> str | None:
        """Resolve the registration shared by its organization and enterprise installations."""
        return self._find_single_object(
            f"""SELECT node_id FROM {self.schema}.applications WHERE slug = ?""",
            [app_slug],
        )

    @lru_cache
    def app_installation_node_id_for_repository(
        self, app_slug: str, repository_node_id: str
    ) -> str | None:
        """Resolve an App actor to an active installation with repository access.

        GitHub App slugs identify registrations across installations. Match the
        repository's organization, then apply the same all-repository scope or
        explicit selected-repository grant used by GH_CanAccess. This establishes
        access only; granted permissions are evaluated separately.
        """
        rows = self._find_all_objects(
            f"""
            SELECT DISTINCT i.id, r.org_login
            FROM {self.schema}.app_installations i
            JOIN {self.schema}.repositories r
              ON lower(r.org_login) = lower(coalesce(nullif(i.environment_slug, ''), i.org_login))
            WHERE r.node_id = ?
              AND lower(i.app_slug) = lower(?)
              AND i.target_type = 'Organization'
              AND i.id IS NOT NULL
              AND i.suspended_at IS NULL
              AND (
                  i.repository_selection = 'all'
                  OR (
                      i.repository_selection = 'selected'
                      AND EXISTS (
                          SELECT 1
                          FROM {self.schema}.app_installation_repo_access access
                          WHERE {self._installation_reference_match("access")}
                            AND access.repository_database_id = r.database_id
                            AND lower(access.org_login) = lower(r.org_login)
                      )
                  )
              )
            """,
            [repository_node_id, app_slug],
        )
        return (
            self.installation_identity(int(rows[0][0]), rows[0][1])
            if len(rows) == 1
            else None
        )

    @lru_cache
    def branches_with_bpr(self, repository_node_id: str):
        """Returns the node_ids of branches that do have a branch protection rule applied."""
        return self._find_all_objects(
            f"""SELECT
                id
            FROM {self.schema}.branches
            WHERE branch_protection_rule IS NOT NULL AND repository_node_id = ?;""",
            [repository_node_id],
        )

    @lru_cache
    def branches_with_resolved_protection_rule(self, repository_node_id: str):
        """Return collected branches whose rule resolves in the same repository."""
        return self._find_all_objects(
            f"""
            SELECT DISTINCT b.id
            FROM {self.schema}.branches b
            JOIN {self.schema}.branch_protection_rules rule
              ON rule.id = json_extract_string(b.branch_protection_rule, '$.id')
             AND rule.repository_node_id = b.repository_node_id
            WHERE b.repository_node_id = ?
            """,
            [repository_node_id],
        )

    @lru_cache
    def unprotected_branches(self, repository_node_id: str):
        """Returns the node_ids of branches that do not have a branch protection rule applied or have a BPR that does not require approving reviews, does not lock the branch and does not restrict pushes."""
        return self._find_all_objects(
            f"""SELECT
                id
            FROM {self.schema}.unprotected_branches
            WHERE repository_node_id = ?;""",
            [repository_node_id],
        )

    @lru_cache
    def role_can_create_branch(self, role_id: str, repository_node_id: str):
        return self._find_single_object(
            f"""SELECT repository_node_id FROM {self.schema}.role_can_create_branch WHERE id = ? AND repository_node_id = ?""",
            [role_id, repository_node_id],
        )

    @lru_cache
    def members_can_create_repository(self, org_login: str):
        return self._find_single_row(
            f"""SELECT
                members_can_create_repositories,
                members_can_create_public_repositories,
                members_can_create_internal_repositories,
                members_can_create_private_repositories
            FROM {self.schema}.organizations WHERE login = ?""",
            [org_login],
        )

    @lru_cache
    def bypass_pull_request_allowances(self, actor_id: str):
        """Returns the node_ids of users/teams that bypass PR review requirements on branches in a repository (GH_BypassPullRequestAllowances)"""
        return self._find_all_objects(
            f"""SELECT
                rule_id,
            FROM {self.schema}.actor_branch_bypass
            WHERE bypass_type = 'bypass_pull_request_allowances' AND actor_id = ?;""",
            [actor_id],
        )

    @lru_cache
    def bypass_push_restrictions(self, actor_id: str):
        return self._find_all_objects(
            f"""SELECT
                rule_id,
            FROM {self.schema}.actor_branch_bypass
            WHERE bypass_type = 'push_allowances' AND actor_id = ?;""",
            [actor_id],
        )

    @lru_cache
    def _write_combined_bypass(self, repo_node_id: str):
        return self._find_all_objects(
            f"""
            SELECT
                id
            FROM {self.schema}.branch_bpr
            WHERE repository_node_id = ?
                AND (requires_approving_reviews = true OR lock_branch = true)
                AND restricts_pushes = true
                AND is_admin_enforced = false
            """,
            [repo_node_id],
        )

    @lru_cache
    def repo_role_node_ids_with_view_secret_scanning_alerts(
        self, repository_node_id: str
    ):
        rows = self._find_all_objects(
            f"""
                SELECT repository_node_id, name
                FROM {self.schema}.repo_roles
                WHERE repository_node_id = ?
                  AND (
                    (type = 'default' AND name = 'admin')
                    OR json_contains(permissions, '"view_secret_scanning_alerts"')
                  )
                """,
            [repository_node_id],
        )
        return [
            (role_id,)
            for parent, name in rows
            if (role_id := self.repo_role_node_id(parent, name)) is not None
        ]

    @lru_cache
    def org_role_node_ids_with_view_secret_scanning_alerts(self, org_login: str):
        rows = self._find_all_objects(
            f"""
             SELECT org_node_id, name
             FROM {self.schema}.org_roles
             WHERE org_login = ?
               AND (
                 (type = 'default' AND name = 'owners')
                 OR json_contains(permissions, '"view_secret_scanning_alerts"')
               )
             """,
            [org_login],
        )
        return [(self.org_role_node_id(parent, name),) for parent, name in rows]

    @lru_cache
    def actor_gate_bypass(
        self,
        actor_node_id: str,
        repo_node_id: str,
        role_has_bypass_branch_protection: bool,
        role_has_push_protected_branch: bool,
    ):
        return self._find_all_objects(
            f"""
            SELECT DISTINCT branch_id
            FROM {self.schema}.actor_branch_gates
            WHERE actor_id = ? AND repository_node_id = ?
              AND (
                (requires_approving_reviews = false AND lock_branch = false)
                OR (has_pr_allowance = true AND lock_branch = false AND is_admin_enforced = false)
                OR (? AND is_admin_enforced = false)
              )
              AND (
                restricts_pushes = false
                OR has_push_allowance = true
                OR ?
              )
            """,
            [
                actor_node_id,
                repo_node_id,
                role_has_bypass_branch_protection,
                role_has_push_protected_branch,
            ],
        )

    @lru_cache
    def _write_push_restricted_branch_bypass(self, repo_node_id: str):
        return self._find_all_objects(
            f"""
            SELECT
                id
            FROM {self.schema}.branch_bpr
            WHERE restricts_pushes IS true AND repository_node_id = ?
            AND requires_approving_reviews = false AND lock_branch = false
            ;""",
            [repo_node_id],
        )

    @lru_cache
    def _write_branch_protection_bypass(self, repo_node_id: str):
        return self._find_all_objects(
            f"""
            SELECT
                id
            FROM {self.schema}.branch_bpr
            WHERE repository_node_id = ?
                AND (requires_approving_reviews = true or lock_branch = true)
                AND is_admin_enforced = false
                AND restricts_pushes IS false
            """,
            [repo_node_id],
        )

    @lru_cache
    def _write_admin_bypass(self, repo_node_id: str):
        return self._find_all_objects(
            f"""
            SELECT
                id
            FROM {self.schema}.branch_bpr
            WHERE repository_node_id = ?
                AND (requires_approving_reviews = true or restricts_pushes = true or lock_branch = true)
                AND is_admin_enforced = false
            """,
            [repo_node_id],
        )

    def require_workflow_reference_scope(self) -> None:
        """Reject old or incomplete lookup files before graph conversion starts."""
        try:
            self.client.execute(f"""
                SELECT step.job_environment
                FROM {self.schema}.workflow_steps AS step
                CROSS JOIN {self.schema}.workflow_reference_targets
                CROSS JOIN {self.schema}.workflow_reference_grants
                LIMIT 0
            """)
        except (duckdb.CatalogException, duckdb.BinderException) as error:
            raise ValueError(
                "The GitHub lookup is missing workflow reference data. "
                "Rerun openhound preproc github with the collected input and lookup file."
            ) from error

    @lru_cache
    def workflow_reference_candidates(
        self,
        kind: WorkflowReferenceKind,
        name: str,
        repository_node_id: str,
        environment_name: str | None = None,
        *,
        include_all_environments: bool = False,
    ) -> tuple[WorkflowReferenceCandidate, ...]:
        """Return same-name targets eligible for a repository and job environment."""
        return self._reference_scope_candidates(
            kind, repository_node_id, name, environment_name, include_all_environments
        )

    @lru_cache
    def repository_variable_targets(
        self, repository_node_id: str
    ) -> RepositoryVariableTargets:
        """Return all variable IDs available at the repository's three scopes."""
        targets: dict[str, set[str]] = {
            "repository": set(),
            "environment": set(),
            "organization": set(),
        }
        for candidate in self._reference_scope_candidates(
            "variable",
            repository_node_id,
            name=None,
            environment_name=None,
            include_all_environments=True,
        ):
            targets[candidate.scope].add(candidate.node_id)
        return RepositoryVariableTargets(
            repository=frozenset(targets["repository"]),
            environment=frozenset(targets["environment"]),
            shared_organization=frozenset(targets["organization"]),
        )

    @lru_cache
    def organization_variable_targets(self, organization_node_id: str) -> frozenset[str]:
        """Return all variable IDs owned by the organization."""
        rows = self._find_all_objects(
            f"""
            SELECT target.node_id
            FROM {self.schema}.workflow_reference_targets AS target
            JOIN {self.schema}.organizations AS org
              ON lower(org.login) = target.org_login
            WHERE target.kind = 'variable' AND target.scope = 'organization'
              AND org.node_id = ?
            """,
            [organization_node_id],
        )
        return frozenset(node_id for (node_id,) in rows)

    def _reference_scope_candidates(
        self,
        kind: WorkflowReferenceKind,
        repository_node_id: str,
        name: str | None,
        environment_name: str | None,
        include_all_environments: bool,
    ) -> tuple[WorkflowReferenceCandidate, ...]:
        rows = self._find_all_objects(
            f"""
            WITH requested_targets AS (
                SELECT *
                FROM {self.schema}.workflow_reference_targets
                WHERE kind = $kind AND ($name IS NULL OR reference_name = upper($name))
            ), requested_repository AS (
                SELECT node_id, org_login, visibility
                FROM {self.schema}.repositories
                WHERE node_id = $repository_node_id
            )
            SELECT scope, node_id, environment_name
            FROM requested_targets
            WHERE repository_node_id = $repository_node_id
              AND ($name IS NOT NULL OR EXISTS (SELECT 1 FROM requested_repository))
              AND (scope = 'repository' OR $include_all_environments
                   OR environment_name = lower($environment_name))
            UNION ALL
            SELECT target.scope, target.node_id, target.environment_name
            FROM requested_targets AS target
            JOIN requested_repository AS repo
              ON lower(repo.org_login) = target.org_login
            WHERE target.scope = 'organization'
              AND (
                  target.visibility = 'all'
                  OR (target.visibility = 'private'
                      AND repo.visibility IN ('private', 'internal'))
                  OR (target.visibility = 'selected' AND EXISTS (
                      SELECT 1
                      FROM {self.schema}.workflow_reference_grants AS grant_row
                      WHERE grant_row.kind = target.kind
                        AND grant_row.reference_name = target.reference_name
                        AND grant_row.org_login = target.org_login
                        AND grant_row.repository_node_id = repo.node_id
                  ))
              )
            """,
            {
                "kind": kind,
                "name": name,
                "repository_node_id": repository_node_id,
                "include_all_environments": include_all_environments,
                "environment_name": environment_name,
            },
        )
        return tuple(WorkflowReferenceCandidate(*row) for row in rows)

    @lru_cache
    def org_secret(self, secret_name: str, org_login: str):
        return self._find_single_object(
            f"""
            SELECT name FROM {self.schema}.organization_secrets
            WHERE name = ? AND org_login = ?
            """,
            [secret_name, org_login],
        )

    @lru_cache
    def repo_secret(self, secret_name: str, repository_id: str):
        return self._find_single_object(
            f"""
            SELECT name FROM {self.schema}.repository_secrets
            WHERE name = ? AND repository_node_id = ?
            """,
            [secret_name, repository_id],
        )

    @lru_cache
    def environment_secret(self, secret_name: str, repository_id: str):
        return self._find_single_object(
            f"""
            SELECT name FROM {self.schema}.environment_secrets
            WHERE name = ? AND repository_node_id = ?
            """,
            [secret_name, repository_id],
        )

    @lru_cache
    def environment_secret_for_environment(
        self, secret_name: str, repository_id: str, environment_name: str
    ):
        return self._find_single_object(
            f"""
             SELECT name FROM {self.schema}.environment_secrets
             WHERE name = ? AND repository_node_id = ? AND environment_name = ?
             """,
            [secret_name, repository_id, environment_name],
        )

    @lru_cache
    def org_variable(self, var_name: str, org_login: str):
        return self._find_single_object(
            f"""
            SELECT name FROM {self.schema}.organization_variables
            WHERE name = ? AND org_login = ?
            """,
            [var_name, org_login],
        )

    @lru_cache
    def repo_variable(self, var_name: str, repository_id: str):
        return self._find_single_object(
            f"""
            SELECT name FROM {self.schema}.repository_variables
            WHERE name = ? AND repository_node_id = ?
            """,
            [var_name, repository_id],
        )

    @lru_cache
    def environment_variable(self, var_name: str, repository_id: str):
        return self._find_single_object(
            f"""
            SELECT name FROM {self.schema}.environment_variables
            WHERE name = ? AND repository_node_id = ?
            """,
            [var_name, repository_id],
        )

    @lru_cache
    def environment_variable_for_environment(
        self, var_name: str, repository_id: str, environment_name: str
    ):
        return self._find_single_object(
            f"""
            SELECT name FROM {self.schema}.environment_variables
            WHERE name = ? AND repository_node_id = ? AND environment_name = ?
            """,
            [var_name, repository_id, environment_name],
        )

    @lru_cache
    def environment(self, env_name: str, repository_id: str):
        return self._find_single_object(
            f"""
            SELECT name FROM {self.schema}.environments
            WHERE name = ? AND repository_node_id = ?
            """,
            [env_name, repository_id],
        )

    @lru_cache
    def environment_node_ids_by_repository(self) -> dict[str, tuple[str, ...]]:
        """Index collected environment IDs for repository-scoped capabilities."""
        columns = self._find_single_object(
            """SELECT count(*) FROM information_schema.columns
            WHERE table_schema = ? AND table_name = 'environments'
              AND column_name IN ('repository_node_id', 'node_id')""",
            [self.schema],
        )
        if columns != "2":
            return {}

        environments: dict[str, list[str]] = {}
        for repository_id, node_id in self._find_all_objects(f"""
            SELECT DISTINCT repository_node_id, node_id
            FROM {self.schema}.environments
            WHERE repository_node_id IS NOT NULL AND node_id IS NOT NULL
              AND node_id <> ''
            ORDER BY repository_node_id, node_id
        """):
            environments.setdefault(repository_id, []).append(node_id)
        return {
            repository_id: tuple(node_ids) for repository_id, node_ids in environments.items()
        }

    @lru_cache
    def environment_deployment_branch_policy(
        self, environment_name: str, repository_node_id: str
    ) -> tuple[bool, bool] | None:
        return self._find_single_row(
            f"""SELECT
                coalesce(deployment_branch_policy->>'protected_branches', 'false') = 'true' AS protected_branches,
                coalesce(deployment_branch_policy->>'custom_branch_policies', 'false') = 'true' AS custom_branch_policies
            FROM {self.schema}.environments
            WHERE name = ? AND repository_node_id = ?""",
            [environment_name, repository_node_id],
        )

    @lru_cache
    def environment_deployment_reviewer_policy(
        self, environment_name: str, repository_node_id: str
    ) -> tuple[bool, bool] | None:
        return self._find_single_row(
            f"""SELECT
                EXISTS (
                    SELECT 1
                    FROM json_each(e.protection_rules) AS rule
                    WHERE json_extract_string(rule.value, '$.type') = 'required_reviewers'
                ) AS required_reviewers,
                coalesce((
                    SELECT json_extract_string(rule.value, '$.prevent_self_review') = 'true'
                    FROM json_each(e.protection_rules) AS rule
                    WHERE json_extract_string(rule.value, '$.type') = 'required_reviewers'
                    LIMIT 1
                ), false) AS prevent_self_review
            FROM {self.schema}.environments e
            WHERE e.name = ? AND e.repository_node_id = ?""",
            [environment_name, repository_node_id],
        )

    @lru_cache
    def workflow(self, repository_node_id: str, path: str):
        return self._find_single_object(
            f"""
            SELECT name FROM {self.schema}.workflows
            WHERE repository_node_id = ? AND path = ?
            """,
            [repository_node_id, path],
        )

    @lru_cache
    def branches_for_repository(self, repository_node_id: str):
        return self._find_all_objects(
            f"""SELECT
                id,
                name,
                branch_protection_rule IS NOT NULL AS protected
            FROM {self.schema}.branches
            WHERE repository_node_id = ?""",
            [repository_node_id],
        )

    @lru_cache
    def environment_branch_policy_names(self, environment_node_id: str):
        return self._find_all_objects(
            f"""
            SELECT name
            FROM {self.schema}.environment_branch_policies
            WHERE environment_node_id = ?
            """,
            [environment_node_id],
        )

    @lru_cache
    def reviewer_repo_role_assignments(
        self, reviewer_node_id: str, reviewer_kind: str, repository_node_id: str
    ):
        reviewer_kind = reviewer_kind.lower()
        return self._find_all_objects(
            f"""
            WITH RECURSIVE
            repository_org(org_login) AS (
                SELECT org_login
                FROM {self.schema}.repositories
                WHERE node_id = ?
            ),
            seed_teams(team_id) AS (
                SELECT ? WHERE ? = 'team'

                UNION

                SELECT tm.team_id
                FROM {self.schema}.team_members tm
                WHERE ? = 'user'
                  AND tm.id = ?
            ),
            actor_teams(team_id) AS (
                SELECT team_id
                FROM seed_teams

                UNION

                SELECT json_extract_string(t.parent_team, '$.id')
                FROM {self.schema}.teams t
                JOIN actor_teams actor_team ON t.id = actor_team.team_id
                WHERE t.parent_team IS NOT NULL
                  AND json_extract_string(t.parent_team, '$.id') IS NOT NULL
            ),
            direct_repo_roles(
                assignment_actor_id,
                role_id,
                role_name,
                base_role,
                role_permissions
            ) AS (
                SELECT DISTINCT
                    rra.node_id,
                    rr.id,
                    rra.role_name,
                    coalesce(rra.base_role, rr.base_role),
                    rra.role_permissions
                FROM {self.schema}.repo_role_assignments rra
                LEFT JOIN {self.schema}.repo_roles rr
                  ON rr.repository_node_id = rra.repo_node_id
                 AND rr.name = rra.role_name
                WHERE rra.repo_node_id = ?
                  AND (
                      (lower(rra.assignee_type) = ? AND rra.node_id = ?)
                      OR (
                          lower(rra.assignee_type) = 'team'
                          AND rra.node_id IN (SELECT team_id FROM actor_teams)
                      )
                  )
            ),
            actor_org_roles(assignment_actor_id, org_role_name, base_role) AS (
                SELECT
                    u.id,
                    CASE WHEN u.role = 'ADMIN' THEN 'owners' ELSE 'members' END,
                    org_role.base_role
                FROM {self.schema}.users u
                JOIN repository_org repo_org ON repo_org.org_login = u.org_login
                JOIN {self.schema}.org_roles org_role
                  ON org_role.org_login = u.org_login
                 AND org_role.name = CASE
                     WHEN u.role = 'ADMIN' THEN 'owners'
                     ELSE 'members'
                 END
                WHERE ? = 'user'
                  AND u.id = ?

                UNION

                SELECT
                    orm.node_id,
                    orm.org_role_name,
                    org_role.base_role
                FROM {self.schema}.org_role_members orm
                JOIN repository_org repo_org ON repo_org.org_login = orm.org_login
                JOIN {self.schema}.org_roles org_role
                  ON org_role.org_login = orm.org_login
                 AND org_role.name = orm.org_role_name
                WHERE ? = 'user'
                  AND orm.node_id = ?

                UNION

                SELECT
                    ort.node_id,
                    ort.org_role_name,
                    org_role.base_role
                FROM {self.schema}.org_role_teams ort
                JOIN repository_org repo_org ON repo_org.org_login = ort.org_login
                JOIN {self.schema}.org_roles org_role
                  ON org_role.org_login = ort.org_login
                 AND org_role.name = ort.org_role_name
                WHERE ort.node_id IN (SELECT team_id FROM actor_teams)
            ),
            org_repo_roles(
                assignment_actor_id,
                role_id,
                role_name,
                base_role,
                role_permissions
            ) AS (
                SELECT DISTINCT
                    actor_org_role.assignment_actor_id,
                    rr.id,
                    rr.name,
                    rr.base_role,
                    rr.permissions
                FROM actor_org_roles actor_org_role
                JOIN {self.schema}.repo_roles rr
                  ON rr.repository_node_id = ?
                 AND rr.name = actor_org_role.base_role
            )
            SELECT * FROM direct_repo_roles
            UNION
            SELECT * FROM org_repo_roles
            """,
            [
                repository_node_id,
                reviewer_node_id,
                reviewer_kind,
                reviewer_kind,
                reviewer_node_id,
                repository_node_id,
                reviewer_kind,
                reviewer_node_id,
                reviewer_kind,
                reviewer_node_id,
                reviewer_kind,
                reviewer_node_id,
                repository_node_id,
            ],
        )

    @staticmethod
    def _role_permissions(raw_permissions) -> set[str]:
        if raw_permissions is None:
            return set()
        if isinstance(raw_permissions, str):
            try:
                raw_permissions = json.loads(raw_permissions)
            except json.JSONDecodeError:
                return set()
        if not isinstance(raw_permissions, list):
            return set()
        return {str(permission) for permission in raw_permissions}

    @lru_cache
    def reviewer_deployment_path(
        self,
        reviewer_node_id: str,
        reviewer_kind: str,
        repository_node_id: str,
        eligible_branch_ids: tuple[str, ...],
        allow_create_branch: bool,
    ) -> tuple[str, str | None] | None:
        if not self.repository_default_branch_collected(repository_node_id):
            return None

        eligible_branches = set(eligible_branch_ids)
        write_roles = {"write", "maintain", "admin"}
        bypass_roles = {"maintain"}

        for (
            assignment_actor_id,
            role_id,
            role_name,
            base_role,
            raw_permissions,
        ) in self.reviewer_repo_role_assignments(
            reviewer_node_id, reviewer_kind, repository_node_id
        ):
            permissions = self._role_permissions(raw_permissions)
            has_write_access = role_name in write_roles or base_role in write_roles
            if not has_write_access:
                continue

            if (
                allow_create_branch
                and role_id is not None
                and self.role_can_create_branch(role_id, repository_node_id)
            ):
                return ("create_branch", None)

            writable_branches = {
                branch_id
                for (branch_id,) in self.unprotected_branches(repository_node_id)
            }

            has_push_protected_branch = (
                ("push_protected_branch" in permissions and base_role in write_roles)
                or role_name in bypass_roles
                or base_role in bypass_roles
            )
            has_bypass_branch_protection = (
                "bypass_branch_protection" in permissions and base_role in write_roles
            )

            if role_name == "admin" or base_role == "admin":
                writable_branches.update(
                    branch_id
                    for (branch_id,) in self._write_admin_bypass(repository_node_id)
                )
            if has_push_protected_branch:
                writable_branches.update(
                    branch_id
                    for (branch_id,) in self._write_push_restricted_branch_bypass(
                        repository_node_id
                    )
                )
            if has_bypass_branch_protection:
                writable_branches.update(
                    branch_id
                    for (branch_id,) in self._write_branch_protection_bypass(
                        repository_node_id
                    )
                )
            if has_push_protected_branch and has_bypass_branch_protection:
                writable_branches.update(
                    branch_id
                    for (branch_id,) in self._write_combined_bypass(repository_node_id)
                )

            writable_branches.update(
                branch_id
                for (branch_id,) in self.actor_gate_bypass(
                    assignment_actor_id,
                    repository_node_id,
                    has_bypass_branch_protection,
                    has_push_protected_branch,
                )
            )

            for branch_id in eligible_branch_ids:
                if branch_id in writable_branches and branch_id in eligible_branches:
                    return ("write_branch", branch_id)

        return None

    @lru_cache
    def members_can_fork_private_repositories(self, org_login: str):
        return self._find_all_objects(
            f"""SELECT members_can_fork_private_repositories FROM {self.schema}.organizations WHERE login = ?""",
            [org_login],
        )

    @lru_cache
    def repository_allow_forking(
        self, repository_node_id: str
    ) -> tuple[str, bool] | None:
        return self._find_single_row(
            f"""SELECT visibility, allow_forking FROM {self.schema}.repositories WHERE node_id = ?""",
            [repository_node_id],
        )

    @lru_cache
    def repo_role_node_ids_with_read_repo_contents(self, repository_node_id: str):
        rows = self._find_all_objects(
            f"""
            SELECT repository_node_id, name
            FROM {self.schema}.repo_roles
            WHERE repository_node_id = ?
              AND type = 'default'
              AND name IN ('read', 'write', 'admin')
            """,
            [repository_node_id],
        )
        return [
            (role_id,)
            for parent, name in rows
            if (role_id := self.repo_role_node_id(parent, name)) is not None
        ]
