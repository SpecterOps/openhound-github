from dataclasses import dataclass
from typing import Literal

import duckdb

from openhound_github.kinds import nodes as nk
from openhound_github.variable_ids import variable_node_id_prefix


WorkflowReferenceKind = Literal["secret", "variable"]


@dataclass(frozen=True)
class WorkflowReferenceCandidate:
    scope: str
    node_id: str
    environment_name: str | None


@dataclass(frozen=True)
class RepositoryVariableTargets:
    repository: frozenset[str]
    environment: frozenset[str]
    shared_organization: frozenset[str]


def build_workflow_reference_scope(con: duckdb.DuckDBPyConnection, schema: str) -> None:
    """Index collected targets and selected grants without expanding org-wide grants."""
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {schema}.organizations (
            node_id VARCHAR, login VARCHAR
        );
        ALTER TABLE {schema}.organizations ADD COLUMN IF NOT EXISTS node_id VARCHAR;
        ALTER TABLE {schema}.repositories ADD COLUMN IF NOT EXISTS visibility VARCHAR;
    """)
    inventory_queries = []
    grant_queries = []
    for kind, plural, repo_prefix, env_prefix, org_prefix in (
        ("secret", "secrets", nk.SECRET, nk.ENVIRONMENT_SECRET, nk.ORG_SECRET),
        (
            "variable",
            "variables",
            variable_node_id_prefix(nk.REPO_VARIABLE),
            variable_node_id_prefix(nk.ENVIRONMENT_VARIABLE),
            variable_node_id_prefix(nk.ORG_VARIABLE),
        ),
    ):
        repo_table = f"{schema}.repository_{plural}"
        env_table = f"{schema}.environment_{plural}"
        org_table = f"{schema}.organization_{plural}"
        grant_table = f"{schema}.selected_organization_{plural}"
        # Optional resources can be absent, and DLT omits all-null columns.
        con.execute(f"""
            CREATE TABLE IF NOT EXISTS {repo_table} (
                name VARCHAR, repository_node_id VARCHAR
            );
            CREATE TABLE IF NOT EXISTS {env_table} (
                name VARCHAR, repository_node_id VARCHAR,
                environment_name VARCHAR, environment_node_id VARCHAR
            );
            CREATE TABLE IF NOT EXISTS {org_table} (
                name VARCHAR, org_login VARCHAR, visibility VARCHAR
            );
            CREATE TABLE IF NOT EXISTS {grant_table} (
                name VARCHAR, org_login VARCHAR, repository_node_id VARCHAR
            );
            ALTER TABLE {org_table} ADD COLUMN IF NOT EXISTS visibility VARCHAR;
            ALTER TABLE {grant_table} ADD COLUMN IF NOT EXISTS name VARCHAR;
        """)
        grant_name = "name"
        if kind == "variable":
            # Existing lookup schemas may also have a variable_name column.
            con.execute(
                f"ALTER TABLE {grant_table} ADD COLUMN IF NOT EXISTS variable_name VARCHAR"
            )
            grant_name = "coalesce(name, variable_name)"

        inventory_queries.append(f"""
            SELECT '{kind}' AS kind, upper(name) AS reference_name,
                   'repository' AS scope, repository_node_id, NULL AS org_login,
                   NULL AS environment_name, NULL AS visibility,
                   '{repo_prefix}_' || repository_node_id || '_' || name AS node_id
            FROM {repo_table}
            UNION ALL
            SELECT '{kind}', upper(name), 'environment', repository_node_id,
                   NULL, lower(environment_name), NULL,
                   '{env_prefix}_' || environment_node_id || '_' || name
            FROM {env_table}
            UNION ALL
            SELECT '{kind}', upper(asset.name), 'organization', NULL,
                   lower(asset.org_login), NULL, asset.visibility,
                   '{org_prefix}_' || org.node_id || '_' || asset.name
            FROM {org_table} AS asset
            JOIN {schema}.organizations AS org
              ON lower(org.login) = lower(asset.org_login)
        """)
        grant_queries.append(f"""
            SELECT '{kind}' AS kind, upper({grant_name}) AS reference_name,
                   lower(org_login) AS org_login, repository_node_id
            FROM {grant_table}
        """)

    con.execute(f"""
        CREATE OR REPLACE TABLE {schema}.workflow_reference_targets AS
        SELECT DISTINCT * FROM ({" UNION ALL ".join(inventory_queries)})
        WHERE node_id IS NOT NULL;
        CREATE OR REPLACE TABLE {schema}.workflow_reference_grants AS
        SELECT DISTINCT * FROM ({" UNION ALL ".join(grant_queries)})
        WHERE reference_name IS NOT NULL;
        CREATE INDEX workflow_reference_target_name
            ON {schema}.workflow_reference_targets (reference_name);
    """)
