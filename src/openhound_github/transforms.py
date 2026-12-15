import duckdb

from openhound_github.branch_creation import branch_creation_restriction
from openhound_github.workflow_reference_scope import build_workflow_reference_scope


def ensure_optional_input_tables(
    con: duckdb.DuckDBPyConnection, schema: str = "github"
) -> None:
    """Create typed empty tables for zero-row derived-edge inputs.

    DLT omits resources that yield no rows. Enterprise GitHub App collection can
    legitimately have no branches, branch-protection rules, role assignments, or
    environment branch policies while the derived transforms still need stable
    input schemas.
    """
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {schema}.branches (
            id VARCHAR,
            name VARCHAR,
            branch_protection_rule JSON,
            repository_node_id VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.repositories_graphql (
            id VARCHAR,
            branch_ruleset_count BIGINT,
            branch_protection_rule_count BIGINT,
            branch_count BIGINT,
            environment_count BIGINT,
            deploy_key_count BIGINT
        );
        CREATE TABLE IF NOT EXISTS {schema}.branch_protection_rules (
            id VARCHAR,
            repository_node_id VARCHAR,
            pattern VARCHAR,
            requires_approving_reviews BOOLEAN,
            lock_branch BOOLEAN,
            restricts_pushes BOOLEAN,
            is_admin_enforced BOOLEAN,
            bypass_pull_request_allowances JSON,
            push_allowances JSON,
            blocks_creations BOOLEAN
        );
        CREATE TABLE IF NOT EXISTS {schema}.repo_roles (
            id BIGINT,
            name VARCHAR,
            base_role VARCHAR,
            repository_node_id VARCHAR,
            permissions JSON
        );
        CREATE TABLE IF NOT EXISTS {schema}.repo_role_assignments (
            node_id VARCHAR,
            assignee_type VARCHAR,
            repo_node_id VARCHAR,
            role_name VARCHAR,
            base_role VARCHAR,
            role_permissions JSON
        );
        CREATE TABLE IF NOT EXISTS {schema}.users (
            id VARCHAR,
            login VARCHAR,
            role VARCHAR,
            org_login VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.teams (
            id VARCHAR,
            parent_team JSON
        );
        CREATE TABLE IF NOT EXISTS {schema}.team_members (
            team_id VARCHAR,
            id VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.team_external_groups (
            org_login VARCHAR,
            team_database_id BIGINT,
            external_group_id BIGINT,
            external_group_name VARCHAR,
            external_group_updated_at VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.saml_provider (
            id VARCHAR,
            issuer VARCHAR,
            sso_url VARCHAR,
            environment_node_id VARCHAR,
            environment_name VARCHAR,
            environment_type VARCHAR,
            environment_slug VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.oidc_provider (
            id VARCHAR,
            environment_node_id VARCHAR,
            environment_name VARCHAR,
            environment_slug VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.external_identities (
            id VARCHAR,
            guid VARCHAR,
            environment_slug VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.org_roles (
            id BIGINT,
            name VARCHAR,
            type VARCHAR,
            base_role VARCHAR,
            permissions JSON,
            org_node_id VARCHAR,
            org_login VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.org_role_members (
            node_id VARCHAR,
            org_role_name VARCHAR,
            org_login VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.org_role_teams (
            node_id VARCHAR,
            org_role_name VARCHAR,
            org_login VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.environment_branch_policies (
            environment_node_id VARCHAR,
            name VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.organization_variables (
            name VARCHAR,
            org_login VARCHAR,
            value VARCHAR,
            visibility VARCHAR,
            selected_repositories_url VARCHAR,
            created_at TIMESTAMP,
            updated_at TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS {schema}.selected_organization_variables (
            org_login VARCHAR,
            variable_name VARCHAR,
            repository_node_id VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.enterprise (
            id VARCHAR,
            slug VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.enterprise_organizations (
            id VARCHAR,
            login VARCHAR,
            enterprise_node_id VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.enterprise_users (
            id VARCHAR,
            login VARCHAR,
            enterprise_slug VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.projected_enterprise_teams (
            id BIGINT, node_id VARCHAR, org_login VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.enterprise_teams (
            id BIGINT, enterprise_node_id VARCHAR, native_node_id VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.enterprise_team_members (
            node_id VARCHAR, team_id BIGINT, enterprise_node_id VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.enterprise_scim_groups (
            id VARCHAR,
            display_name VARCHAR,
            enterprise_node_id VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.enterprise_runner_groups (
            id BIGINT,
            name VARCHAR,
            visibility VARCHAR,
            restricted_to_workflows BOOLEAN,
            enterprise_node_id VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.enterprise_runner_group_organizations (
            node_id VARCHAR,
            runner_group_id BIGINT,
            enterprise_node_id VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.enterprise_runner_group_memberships (
            runner_group_id BIGINT,
            runner_id BIGINT,
            enterprise_node_id VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.enterprise_runners (
            id BIGINT,
            labels JSON,
            ephemeral BOOLEAN,
            enterprise_node_id VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.runner_groups (
            id BIGINT,
            name VARCHAR,
            org_login VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.org_runners (
            id BIGINT,
            labels JSON,
            ephemeral BOOLEAN,
            org_login VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.org_runner_group_access (
            runner_group_id BIGINT,
            runner_group_name VARCHAR,
            runner_group_visibility VARCHAR,
            allows_public_repositories BOOLEAN,
            restricted_to_workflows BOOLEAN,
            inherited BOOLEAN,
            accessible_repo_node_ids JSON,
            org_login VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.org_runner_group_memberships (
            runner_group_id BIGINT,
            runner_id BIGINT,
            org_login VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.repo_runners (
            id BIGINT,
            labels JSON,
            ephemeral BOOLEAN,
            repository_node_id VARCHAR
        );
        CREATE TABLE IF NOT EXISTS {schema}.workflows (
            name VARCHAR,
            path VARCHAR,
            repository_node_id VARCHAR,
            repository_default_workflow_permissions VARCHAR,
            repository_can_approve_pull_request_reviews BOOLEAN
        );
        CREATE TABLE IF NOT EXISTS {schema}.workflow_steps (
            job_node_id VARCHAR,
            secret_references JSON
        );
    """)
    con.execute(f"""
        ALTER TABLE {schema}.branches
            ADD COLUMN IF NOT EXISTS branch_protection_rule JSON;
        ALTER TABLE {schema}.branches
            ADD COLUMN IF NOT EXISTS name VARCHAR;

        ALTER TABLE {schema}.repositories_graphql
            ADD COLUMN IF NOT EXISTS id VARCHAR;
        ALTER TABLE {schema}.repositories_graphql
            ADD COLUMN IF NOT EXISTS branch_ruleset_count BIGINT;
        ALTER TABLE {schema}.repositories_graphql
            ADD COLUMN IF NOT EXISTS branch_protection_rule_count BIGINT;
        ALTER TABLE {schema}.repositories_graphql
            ADD COLUMN IF NOT EXISTS branch_count BIGINT;
        ALTER TABLE {schema}.repositories_graphql
            ADD COLUMN IF NOT EXISTS environment_count BIGINT;
        ALTER TABLE {schema}.repositories_graphql
            ADD COLUMN IF NOT EXISTS deploy_key_count BIGINT;

        ALTER TABLE {schema}.branch_protection_rules
            ADD COLUMN IF NOT EXISTS id VARCHAR;
        ALTER TABLE {schema}.branch_protection_rules
            ADD COLUMN IF NOT EXISTS repository_node_id VARCHAR;
        ALTER TABLE {schema}.branch_protection_rules
            ADD COLUMN IF NOT EXISTS pattern VARCHAR;
        ALTER TABLE {schema}.branch_protection_rules
            ADD COLUMN IF NOT EXISTS requires_approving_reviews BOOLEAN;
        ALTER TABLE {schema}.branch_protection_rules
            ADD COLUMN IF NOT EXISTS lock_branch BOOLEAN;
        ALTER TABLE {schema}.branch_protection_rules
            ADD COLUMN IF NOT EXISTS restricts_pushes BOOLEAN;
        ALTER TABLE {schema}.branch_protection_rules
            ADD COLUMN IF NOT EXISTS is_admin_enforced BOOLEAN;
        ALTER TABLE {schema}.branch_protection_rules
            ADD COLUMN IF NOT EXISTS bypass_pull_request_allowances JSON;
        ALTER TABLE {schema}.branch_protection_rules
            ADD COLUMN IF NOT EXISTS push_allowances JSON;
        ALTER TABLE {schema}.branch_protection_rules
            ADD COLUMN IF NOT EXISTS blocks_creations BOOLEAN;

        ALTER TABLE {schema}.repo_roles
            ADD COLUMN IF NOT EXISTS name VARCHAR;
        ALTER TABLE {schema}.repo_roles
            ADD COLUMN IF NOT EXISTS base_role VARCHAR;
        ALTER TABLE {schema}.repo_roles
            ADD COLUMN IF NOT EXISTS permissions JSON;

        ALTER TABLE {schema}.repo_role_assignments
            ADD COLUMN IF NOT EXISTS node_id VARCHAR;
        ALTER TABLE {schema}.repo_role_assignments
            ADD COLUMN IF NOT EXISTS assignee_type VARCHAR;
        ALTER TABLE {schema}.repo_role_assignments
            ADD COLUMN IF NOT EXISTS repo_node_id VARCHAR;
        ALTER TABLE {schema}.repo_role_assignments
            ADD COLUMN IF NOT EXISTS role_name VARCHAR;
        ALTER TABLE {schema}.repo_role_assignments
            ADD COLUMN IF NOT EXISTS base_role VARCHAR;
        ALTER TABLE {schema}.repo_role_assignments
            ADD COLUMN IF NOT EXISTS role_permissions JSON;

        ALTER TABLE {schema}.users
            ADD COLUMN IF NOT EXISTS id VARCHAR;
        ALTER TABLE {schema}.users
            ADD COLUMN IF NOT EXISTS login VARCHAR;
        ALTER TABLE {schema}.users
            ADD COLUMN IF NOT EXISTS role VARCHAR;
        ALTER TABLE {schema}.users
            ADD COLUMN IF NOT EXISTS org_login VARCHAR;

        ALTER TABLE {schema}.teams
            ADD COLUMN IF NOT EXISTS id VARCHAR;
        ALTER TABLE {schema}.teams
            ADD COLUMN IF NOT EXISTS parent_team JSON;

        ALTER TABLE {schema}.team_members
            ADD COLUMN IF NOT EXISTS team_id VARCHAR;
        ALTER TABLE {schema}.team_members
            ADD COLUMN IF NOT EXISTS id VARCHAR;

        ALTER TABLE {schema}.team_external_groups
            ADD COLUMN IF NOT EXISTS org_login VARCHAR;
        ALTER TABLE {schema}.team_external_groups
            ADD COLUMN IF NOT EXISTS team_database_id BIGINT;
        ALTER TABLE {schema}.team_external_groups
            ADD COLUMN IF NOT EXISTS external_group_id BIGINT;
        ALTER TABLE {schema}.team_external_groups
            ADD COLUMN IF NOT EXISTS external_group_name VARCHAR;
        ALTER TABLE {schema}.team_external_groups
            ADD COLUMN IF NOT EXISTS external_group_updated_at VARCHAR;

        ALTER TABLE {schema}.org_roles
            ADD COLUMN IF NOT EXISTS id BIGINT;
        ALTER TABLE {schema}.org_roles
            ADD COLUMN IF NOT EXISTS name VARCHAR;
        ALTER TABLE {schema}.org_roles
            ADD COLUMN IF NOT EXISTS type VARCHAR;
        ALTER TABLE {schema}.org_roles
            ADD COLUMN IF NOT EXISTS base_role VARCHAR;
        ALTER TABLE {schema}.org_roles
            ADD COLUMN IF NOT EXISTS permissions JSON;
        ALTER TABLE {schema}.org_roles
            ADD COLUMN IF NOT EXISTS org_node_id VARCHAR;
        ALTER TABLE {schema}.org_roles
            ADD COLUMN IF NOT EXISTS org_login VARCHAR;

        ALTER TABLE {schema}.org_role_members
            ADD COLUMN IF NOT EXISTS node_id VARCHAR;
        ALTER TABLE {schema}.org_role_members
            ADD COLUMN IF NOT EXISTS org_role_name VARCHAR;
        ALTER TABLE {schema}.org_role_members
            ADD COLUMN IF NOT EXISTS org_login VARCHAR;

        ALTER TABLE {schema}.org_role_teams
            ADD COLUMN IF NOT EXISTS node_id VARCHAR;
        ALTER TABLE {schema}.org_role_teams
            ADD COLUMN IF NOT EXISTS org_role_name VARCHAR;
        ALTER TABLE {schema}.org_role_teams
            ADD COLUMN IF NOT EXISTS org_login VARCHAR;

        ALTER TABLE {schema}.external_identities
            ADD COLUMN IF NOT EXISTS environment_node_id VARCHAR;
        ALTER TABLE {schema}.external_identities
            ADD COLUMN IF NOT EXISTS "user" JSON;

        ALTER TABLE {schema}.environment_branch_policies
            ADD COLUMN IF NOT EXISTS environment_node_id VARCHAR;
        ALTER TABLE {schema}.environment_branch_policies
            ADD COLUMN IF NOT EXISTS name VARCHAR;

        ALTER TABLE {schema}.organization_variables
            ADD COLUMN IF NOT EXISTS name VARCHAR;
        ALTER TABLE {schema}.organization_variables
            ADD COLUMN IF NOT EXISTS org_login VARCHAR;

        ALTER TABLE {schema}.selected_organization_variables
            ADD COLUMN IF NOT EXISTS org_login VARCHAR;
        ALTER TABLE {schema}.selected_organization_variables
            ADD COLUMN IF NOT EXISTS variable_name VARCHAR;
        ALTER TABLE {schema}.selected_organization_variables
            ADD COLUMN IF NOT EXISTS repository_node_id VARCHAR;

        ALTER TABLE {schema}.enterprise
            ADD COLUMN IF NOT EXISTS id VARCHAR;
        ALTER TABLE {schema}.enterprise
            ADD COLUMN IF NOT EXISTS slug VARCHAR;

        ALTER TABLE {schema}.enterprise_organizations
            ADD COLUMN IF NOT EXISTS id VARCHAR;
        ALTER TABLE {schema}.enterprise_organizations
            ADD COLUMN IF NOT EXISTS login VARCHAR;
        ALTER TABLE {schema}.enterprise_organizations
            ADD COLUMN IF NOT EXISTS enterprise_node_id VARCHAR;

        ALTER TABLE {schema}.enterprise_users
            ADD COLUMN IF NOT EXISTS id VARCHAR;
        ALTER TABLE {schema}.enterprise_users
            ADD COLUMN IF NOT EXISTS login VARCHAR;
        ALTER TABLE {schema}.enterprise_users
            ADD COLUMN IF NOT EXISTS enterprise_slug VARCHAR;

        ALTER TABLE {schema}.projected_enterprise_teams ADD COLUMN IF NOT EXISTS id BIGINT;
        ALTER TABLE {schema}.projected_enterprise_teams ADD COLUMN IF NOT EXISTS node_id VARCHAR;
        ALTER TABLE {schema}.projected_enterprise_teams ADD COLUMN IF NOT EXISTS org_login VARCHAR;
        ALTER TABLE {schema}.enterprise_teams ADD COLUMN IF NOT EXISTS native_node_id VARCHAR;

        ALTER TABLE {schema}.enterprise_scim_groups
            ADD COLUMN IF NOT EXISTS id VARCHAR;
        ALTER TABLE {schema}.enterprise_scim_groups
            ADD COLUMN IF NOT EXISTS display_name VARCHAR;
        ALTER TABLE {schema}.enterprise_scim_groups
            ADD COLUMN IF NOT EXISTS enterprise_node_id VARCHAR;
        ALTER TABLE {schema}.enterprise_scim_groups
            ADD COLUMN IF NOT EXISTS members JSON;

        ALTER TABLE {schema}.enterprise_runner_groups
            ADD COLUMN IF NOT EXISTS id BIGINT;
        ALTER TABLE {schema}.enterprise_runner_groups
            ADD COLUMN IF NOT EXISTS name VARCHAR;
        ALTER TABLE {schema}.enterprise_runner_groups
            ADD COLUMN IF NOT EXISTS visibility VARCHAR;
        ALTER TABLE {schema}.enterprise_runner_groups
            ADD COLUMN IF NOT EXISTS restricted_to_workflows BOOLEAN;
        ALTER TABLE {schema}.enterprise_runner_groups
            ADD COLUMN IF NOT EXISTS enterprise_node_id VARCHAR;

        ALTER TABLE {schema}.enterprise_runner_group_organizations
            ADD COLUMN IF NOT EXISTS node_id VARCHAR;
        ALTER TABLE {schema}.enterprise_runner_group_organizations
            ADD COLUMN IF NOT EXISTS runner_group_id BIGINT;
        ALTER TABLE {schema}.enterprise_runner_group_organizations
            ADD COLUMN IF NOT EXISTS enterprise_node_id VARCHAR;

        ALTER TABLE {schema}.enterprise_runner_group_memberships
            ADD COLUMN IF NOT EXISTS runner_group_id BIGINT;
        ALTER TABLE {schema}.enterprise_runner_group_memberships
            ADD COLUMN IF NOT EXISTS runner_id BIGINT;
        ALTER TABLE {schema}.enterprise_runner_group_memberships
            ADD COLUMN IF NOT EXISTS enterprise_node_id VARCHAR;

        ALTER TABLE {schema}.enterprise_runners
            ADD COLUMN IF NOT EXISTS id BIGINT;
        ALTER TABLE {schema}.enterprise_runners
            ADD COLUMN IF NOT EXISTS labels JSON;
        ALTER TABLE {schema}.enterprise_runners
            ADD COLUMN IF NOT EXISTS ephemeral BOOLEAN;
        ALTER TABLE {schema}.enterprise_runners
            ADD COLUMN IF NOT EXISTS enterprise_node_id VARCHAR;

        ALTER TABLE {schema}.runner_groups
            ADD COLUMN IF NOT EXISTS id BIGINT;
        ALTER TABLE {schema}.runner_groups
            ADD COLUMN IF NOT EXISTS name VARCHAR;
        ALTER TABLE {schema}.runner_groups
            ADD COLUMN IF NOT EXISTS org_login VARCHAR;

        ALTER TABLE {schema}.org_runners
            ADD COLUMN IF NOT EXISTS id BIGINT;
        ALTER TABLE {schema}.org_runners
            ADD COLUMN IF NOT EXISTS labels JSON;
        ALTER TABLE {schema}.org_runners
            ADD COLUMN IF NOT EXISTS ephemeral BOOLEAN;
        ALTER TABLE {schema}.org_runners
            ADD COLUMN IF NOT EXISTS org_login VARCHAR;

        ALTER TABLE {schema}.org_runner_group_access
            ADD COLUMN IF NOT EXISTS runner_group_id BIGINT;
        ALTER TABLE {schema}.org_runner_group_access
            ADD COLUMN IF NOT EXISTS runner_group_name VARCHAR;
        ALTER TABLE {schema}.org_runner_group_access
            ADD COLUMN IF NOT EXISTS runner_group_visibility VARCHAR;
        ALTER TABLE {schema}.org_runner_group_access
            ADD COLUMN IF NOT EXISTS allows_public_repositories BOOLEAN;
        ALTER TABLE {schema}.org_runner_group_access
            ADD COLUMN IF NOT EXISTS restricted_to_workflows BOOLEAN;
        ALTER TABLE {schema}.org_runner_group_access
            ADD COLUMN IF NOT EXISTS inherited BOOLEAN;
        ALTER TABLE {schema}.org_runner_group_access
            ADD COLUMN IF NOT EXISTS accessible_repo_node_ids JSON;
        ALTER TABLE {schema}.org_runner_group_access
            ADD COLUMN IF NOT EXISTS org_login VARCHAR;

        ALTER TABLE {schema}.org_runner_group_memberships
            ADD COLUMN IF NOT EXISTS runner_group_id BIGINT;
        ALTER TABLE {schema}.org_runner_group_memberships
            ADD COLUMN IF NOT EXISTS runner_id BIGINT;
        ALTER TABLE {schema}.org_runner_group_memberships
            ADD COLUMN IF NOT EXISTS org_login VARCHAR;

        ALTER TABLE {schema}.repo_runners
            ADD COLUMN IF NOT EXISTS id BIGINT;
        ALTER TABLE {schema}.repo_runners
            ADD COLUMN IF NOT EXISTS labels JSON;
        ALTER TABLE {schema}.repo_runners
            ADD COLUMN IF NOT EXISTS ephemeral BOOLEAN;
        ALTER TABLE {schema}.repo_runners
            ADD COLUMN IF NOT EXISTS repository_node_id VARCHAR;

        ALTER TABLE {schema}.workflows
            ADD COLUMN IF NOT EXISTS name VARCHAR;
        ALTER TABLE {schema}.workflows
            ADD COLUMN IF NOT EXISTS path VARCHAR;
        ALTER TABLE {schema}.workflows
            ADD COLUMN IF NOT EXISTS repository_node_id VARCHAR;
        ALTER TABLE {schema}.workflows
            ADD COLUMN IF NOT EXISTS repository_default_workflow_permissions VARCHAR;
        ALTER TABLE {schema}.workflows
            ADD COLUMN IF NOT EXISTS repository_can_approve_pull_request_reviews BOOLEAN;

        ALTER TABLE {schema}.workflow_steps
            ADD COLUMN IF NOT EXISTS job_node_id VARCHAR;
        ALTER TABLE {schema}.workflow_steps
            ADD COLUMN IF NOT EXISTS secret_references JSON;
        ALTER TABLE {schema}.workflow_steps
            ADD COLUMN IF NOT EXISTS job_environment VARCHAR;
    """)


# TODO:
# This can be optimized to generate the actor_branch_gates table
# in one go instead of intermedaite tables
def ensure_app_installation_input_tables(
    con: duckdb.DuckDBPyConnection, schema: str = "github"
) -> None:
    """Provide lookup columns for empty or older installation inventories."""
    tables = {
        "organization_fine_grained_permissions": {
            "org_login": "VARCHAR",
            "permissions": "JSON",
            "collection_complete": "BOOLEAN",
        },
        "repository_fine_grained_permissions": {
            "org_login": "VARCHAR",
            "permissions": "JSON",
            "collection_complete": "BOOLEAN",
        },
        "pat_repo_access": {
            "pat_id": "BIGINT",
            "node_id": "VARCHAR",
            "org_login": "VARCHAR",
        },
        "app_owners": {
            "node_id": "VARCHAR",
            "type": "VARCHAR",
        },
        "applications": {
            "node_id": "VARCHAR",
            "owner": "JSON",
        },
        "app_installations": {
            "id": "BIGINT",
            "account": "JSON",
            "app_slug": "VARCHAR",
            "target_type": "VARCHAR",
            "repository_selection": "VARCHAR",
            "environment_slug": "VARCHAR",
            "org_login": "VARCHAR",
            "suspended_at": "VARCHAR",
            "permissions": "JSON",
        },
        "app_installation_repo_access": {
            "installation_node_id": "VARCHAR",
            "repository_database_id": "BIGINT",
            "org_login": "VARCHAR",
        },
        "repositories": {
            "id": "BIGINT",
            "node_id": "VARCHAR",
            "database_id": "BIGINT",
            "org_login": "VARCHAR",
            "default_branch": "VARCHAR",
            "archived": "BOOLEAN",
            "disabled": "BOOLEAN",
        },
        "scopes": {
            "org_login": "VARCHAR",
            "org_node_id": "VARCHAR",
            "scope_type": "VARCHAR",
            "scope": "VARCHAR",
        },
    }
    for table, columns in tables.items():
        definitions = ", ".join(f"{name} {kind}" for name, kind in columns.items())
        con.execute(f"CREATE TABLE IF NOT EXISTS {schema}.{table} ({definitions})")
        for name, kind in columns.items():
            con.execute(
                f"ALTER TABLE {schema}.{table} ADD COLUMN IF NOT EXISTS {name} {kind}"
            )


def join_branch_bpr(con, schema: str = "github"):
    con.execute(f"""
        CREATE OR REPLACE TABLE {schema}.branch_bpr AS
        SELECT b.*, r.*
        FROM {schema}.branches b
        JOIN {schema}.branch_protection_rules r
        ON r.id = json_extract_string(b.branch_protection_rule, '$.id');
    """)


def actor_allowances(con, schema: str = "github"):
    con.execute(f"""
        CREATE OR REPLACE TABLE {schema}.actor_branch_bypass AS
        SELECT
            id as branch_id,
            id_1 as rule_id,
            repository_node_id,
            'bypass_pull_request_allowances' AS bypass_type,
            bypass_node->>'$.actor.id'       AS actor_id
        FROM {schema}.branch_bpr,
            UNNEST(json_extract(bypass_pull_request_allowances, '$.nodes')::JSON[]) AS t(bypass_node)

        UNION ALL

        SELECT
            id as branch_id,
            id_1 as rule_id,
            repository_node_id,
            'push_allowances'          AS bypass_type,
            push_node->>'$.actor.id'   AS actor_id
        FROM {schema}.branch_bpr,
            UNNEST(json_extract(push_allowances, '$.nodes')::JSON[]) AS t(push_node)
    """)


def branch_creation_eligibility(con, schema: str = "github"):
    """Share conservative classic-BPR creation restrictions across actor types.

    No rows in the restrictions table means no *collected* broad restriction,
    not proof of complete protection inventory. Require a collected default
    branch before exposing repository eligibility. Rulesets are not evaluated.
    Named exceptions and rule precedence are deliberately not used to prove
    freely named branch creation through an otherwise restrictive rule.
    """
    con.execute(f"""
        CREATE OR REPLACE TABLE {schema}.branch_creation_restrictions (
            rule_id VARCHAR,
            repository_node_id VARCHAR,
            is_admin_enforced BOOLEAN,
            reason VARCHAR
        )
    """)
    restrictions = []
    for rule_id, repository_id, pattern, blocks, pushes, enforced in con.execute(
        f"""SELECT id, repository_node_id, pattern, blocks_creations,
                   restricts_pushes, is_admin_enforced
            FROM {schema}.branch_protection_rules"""
    ).fetchall():
        reason = branch_creation_restriction(pattern, blocks, pushes)
        if reason:
            restrictions.append((rule_id, repository_id, enforced, reason))
    if restrictions:
        con.executemany(
            f"INSERT INTO {schema}.branch_creation_restrictions VALUES (?, ?, ?, ?)",
            restrictions,
        )
    con.execute(f"""
        CREATE OR REPLACE TABLE {schema}.repositories_with_branch_creation_evidence AS
        SELECT DISTINCT r.node_id AS repository_node_id
        FROM {schema}.repositories r
        WHERE r.archived IS NOT TRUE AND r.disabled IS NOT TRUE
        AND EXISTS (
            SELECT 1 FROM {schema}.branches b
            WHERE b.repository_node_id = r.node_id
              AND b.name = r.default_branch
        )
        AND NOT EXISTS (
            SELECT 1 FROM {schema}.branches b
            WHERE b.repository_node_id = r.node_id
              AND json_extract_string(b.branch_protection_rule, '$.id') IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM {schema}.branch_protection_rules rule
                  WHERE rule.repository_node_id = r.node_id
                    AND rule.id = json_extract_string(b.branch_protection_rule, '$.id')
              )
        )
    """)
    con.execute(f"""
        CREATE OR REPLACE TABLE {schema}.repositories_allowing_branch_creation AS
        SELECT evidence.repository_node_id
        FROM {schema}.repositories_with_branch_creation_evidence evidence
        WHERE NOT EXISTS (
            SELECT 1 FROM {schema}.branch_creation_restrictions restriction
            WHERE restriction.repository_node_id = evidence.repository_node_id
        )
    """)


def role_can_create_branch(con, schema: str = "github"):
    con.execute(f"""
        CREATE OR REPLACE TABLE {schema}.role_can_create_branch AS
        SELECT DISTINCT rr.id, rr.repository_node_id
        FROM {schema}.repo_roles rr
        WHERE NOT EXISTS (
            SELECT 1
            FROM {schema}.branch_creation_restrictions bpr
            WHERE bpr.repository_node_id = rr.repository_node_id
            AND NOT (
                bpr.is_admin_enforced IS FALSE
                AND coalesce(
                    rr.name = 'admin'
                    OR rr.base_role = 'admin'
                    OR json_contains(rr.permissions, '"push_protected_branch"'),
                    false
                )
            )
        )""")


def unprotected_branches(con, schema: str = "github"):
    con.execute(f"""
        CREATE OR REPLACE TABLE {schema}.unprotected_branches AS
            SELECT * FROM {schema}.branches
            WHERE branch_protection_rule IS NULL
                OR id IN (SELECT id FROM {schema}.branch_bpr WHERE requires_approving_reviews = false AND lock_branch = false AND restricts_pushes = false);
    """)


def actor_branch_gates(con, schema: str = "github"):
    """Generate a table to check for actor-based allownaces"""
    con.execute(f"""
        CREATE OR REPLACE TABLE {schema}.actor_branch_gates AS
        SELECT
            ab.actor_id,
            ab.branch_id,
            ab.repository_node_id,
            BOOL_OR(ab.bypass_type = 'push_allowances') AS has_push_allowance,
            BOOL_OR(ab.bypass_type = 'bypass_pull_request_allowances') AS has_pr_allowance,
            ANY_VALUE(b.requires_approving_reviews) AS requires_approving_reviews,
            ANY_VALUE(b.lock_branch) AS lock_branch,
            ANY_VALUE(b.restricts_pushes) AS restricts_pushes,
            ANY_VALUE(b.is_admin_enforced) AS is_admin_enforced
        FROM {schema}.actor_branch_bypass ab
        JOIN {schema}.branch_bpr b ON ab.branch_id = b.id
        GROUP BY ab.actor_id, ab.branch_id, ab.repository_node_id
    """)


def resolve_external_identity_scopes(
    con: duckdb.DuckDBPyConnection, schema: str = "github"
) -> None:
    """Resolve legacy slug-only records through an unambiguous collected provider.

    Slugs may differ in case; object IDs are copied unchanged and matched exactly.
    Explicitly collected scope IDs always take precedence.
    """
    con.execute(f"""
        WITH provider_scopes AS (
            SELECT environment_slug, environment_node_id FROM {schema}.saml_provider
            UNION ALL
            SELECT environment_slug, environment_node_id FROM {schema}.oidc_provider
        ), unique_scopes AS (
            SELECT lower(environment_slug) AS slug, min(environment_node_id) AS node_id
            FROM provider_scopes
            WHERE environment_node_id IS NOT NULL
            GROUP BY lower(environment_slug)
            HAVING count(DISTINCT environment_node_id) = 1
        )
        UPDATE {schema}.external_identities AS ei
        SET environment_node_id = scope.node_id
        FROM unique_scopes AS scope
        WHERE ei.environment_node_id IS NULL
          AND lower(ei.environment_slug) = scope.slug
    """)


def consolidate_rulesets(con: duckdb.DuckDBPyConnection, schema: str) -> None:
    con.execute(f"""
        CREATE TABLE IF NOT EXISTS {schema}.repository_rulesets (
            ruleset_id VARCHAR,
            repository_node_id VARCHAR,
            summary JSON,
            details JSON
        );
        ALTER TABLE {schema}.repository_rulesets ADD COLUMN IF NOT EXISTS details JSON;
        ALTER TABLE {schema}.repository_rulesets ADD COLUMN IF NOT EXISTS bypass_actor_count BIGINT;

        CREATE OR REPLACE TABLE {schema}.ruleset_inventory AS
        WITH observations AS (
            SELECT *,
                   nullif(json_extract_string(summary, '$.updated_at'), '') AS summary_version,
                   nullif(json_extract_string(details, '$.updated_at'), '') AS detail_version
            FROM {schema}.repository_rulesets
        )
        SELECT ruleset_id,
               list(DISTINCT repository_node_id ORDER BY repository_node_id) AS repository_ids,
               first(summary ORDER BY
                   nullif(json_extract_string(summary, '$.node_id'), '') IS NULL,
                   repository_node_id
               ) AS summary,
               first(details ORDER BY
                   (json_type(details, '$.bypass_actors') = 'ARRAY') DESC NULLS LAST,
                   repository_node_id
               )
                   FILTER (WHERE details IS NOT NULL) AS details,
               first(bypass_actor_count ORDER BY repository_node_id)
                   FILTER (WHERE bypass_actor_count IS NOT NULL) AS bypass_actor_count
        FROM observations
        GROUP BY ruleset_id
        HAVING min(least(summary_version, detail_version))
            IS NOT DISTINCT FROM max(greatest(summary_version, detail_version));
    """)


def transforms(con: duckdb.DuckDBPyConnection, schema: str = "github") -> None:
    """Apply all preprocessing transformations to the DuckDB lookup database.

    Args:
        con: The DuckDB connection to use for creating computed tables.
        schema: The DuckDB schema name containing the source tables.
    """

    ensure_optional_input_tables(con, schema)
    ensure_app_installation_input_tables(con, schema)
    consolidate_rulesets(con, schema)
    resolve_external_identity_scopes(con, schema)
    join_branch_bpr(con, schema)
    actor_allowances(con, schema)
    unprotected_branches(con, schema)
    actor_branch_gates(con, schema)
    branch_creation_eligibility(con, schema)
    role_can_create_branch(con, schema)
    build_workflow_reference_scope(con, schema)
