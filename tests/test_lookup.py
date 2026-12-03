import duckdb
import pytest

from openhound_github.lookup import GithubLookup
from openhound_github.transforms import (
    ensure_optional_input_tables,
    resolve_external_identity_scopes,
)


def test_external_identity_lookup_uses_exact_scope_and_guid_and_rejects_ambiguity():
    """Match case-sensitive scope and resource IDs and reject ambiguous identity matches."""
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github")
    ensure_optional_input_tables(connection)
    connection.execute(
        "INSERT INTO github.external_identities (id, guid, environment_slug, environment_node_id) VALUES "
        "('EI_1', 'Guid-1', 'mixed-SLUG', 'Scope-1'), "
        "('EI_2', 'Guid-1', 'mixed-SLUG', 'OtherScope'), "
        "('EI_3', 'ambiguous', 'mixed-SLUG', 'Scope-1'), "
        "('EI_4', 'ambiguous', 'mixed-SLUG', 'Scope-1')"
    )
    lookup = GithubLookup(connection)
    assert lookup.external_identity_id_for_guid("Guid-1", "Scope-1") == "EI_1"
    assert lookup.external_identity_id_for_guid("Guid-1", "OtherScope") == "EI_2"
    assert lookup.external_identity_id_for_guid("Guid-1", "scope-1") is None
    assert lookup.external_identity_id_for_guid("guid-1", "Scope-1") is None
    assert lookup.external_identity_id_for_guid("ambiguous", "Scope-1") is None


def test_scim_user_lookup_requires_unique_scoped_identity_and_user_mapping():
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github")
    ensure_optional_input_tables(connection)
    connection.executemany(
        'INSERT INTO github.external_identities (id, guid, environment_node_id, "user") '
        'VALUES (?, ?, ?, ?)',
        [
            ("EI_1", "Guid-1", "Scope-1", '{"id":"U_1","login":"alice"}'),
            ("EI_2", "Guid-1", "OtherScope", '{"id":"U_2"}'),
            ("EI_3", "no-user", "Scope-1", None),
            ("EI_4", "no-id", "Scope-1", '{"login":"alice"}'),
            ("EI_5", "ambiguous", "Scope-1", '{"id":"U_1"}'),
            ("EI_6", "ambiguous", "Scope-1", '{"id":"U_2"}'),
            ("EI_7", "conflicting-user", "Scope-1", '{"id":"U_1"}'),
            ("EI_7", "conflicting-user", "Scope-1", '{"id":"U_2"}'),
        ],
    )
    lookup = GithubLookup(connection)
    assert lookup.github_user_id_for_scim_guid("Guid-1", "Scope-1") == "U_1"
    assert lookup.github_user_id_for_scim_guid("Guid-1", "OtherScope") == "U_2"
    assert lookup.github_user_id_for_scim_guid("Guid-1", "scope-1") is None
    assert lookup.github_user_id_for_scim_guid("guid-1", "Scope-1") is None
    for guid in ("missing", "no-user", "no-id", "ambiguous", "conflicting-user"):
        assert lookup.github_user_id_for_scim_guid(guid, "Scope-1") is None


def test_legacy_external_identity_scope_resolution_preserves_exact_ids():
    """Resolve legacy slugs without changing explicit IDs or accepting conflicting scopes."""
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github")
    ensure_optional_input_tables(connection)
    connection.execute(
        "INSERT INTO github.saml_provider (environment_slug, environment_node_id) VALUES "
        "('Enterprise', 'CaseSensitiveID'), ('conflict', 'ScopeA'), ('conflict', 'scopea')"
    )
    connection.execute(
        "INSERT INTO github.oidc_provider (environment_slug, environment_node_id) VALUES "
        "('enterprise', 'CaseSensitiveID'), ('org', 'OrgID')"
    )
    connection.execute(
        "INSERT INTO github.external_identities (id, guid, environment_slug, environment_node_id) VALUES "
        "('legacy', 'g1', 'ENTERPRISE', NULL), "
        "('explicit', 'g2', 'enterprise', 'ExplicitID'), "
        "('ambiguous', 'g3', 'CONFLICT', NULL), "
        "('missing', 'g4', 'missing', NULL), "
        "('org-identity', 'g5', 'ORG', NULL)"
    )
    resolve_external_identity_scopes(connection)
    actual = dict(
        connection.execute(
            "SELECT id, environment_node_id FROM github.external_identities"
        ).fetchall()
    )
    assert actual == {
        "legacy": "CaseSensitiveID",
        "explicit": "ExplicitID",
        "ambiguous": None,
        "missing": None,
        "org-identity": "OrgID",
    }


def test_github_lookup_accepts_plain_schema_identifiers() -> None:
    """Verify native-team lookups work with an explicitly selected valid schema."""
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github_test")
    ensure_optional_input_tables(connection, "github_test")
    lookup = GithubLookup(connection, schema="github_test")
    assert lookup.enterprise_team_node_id("E_kgDOAAiv9g", 16703656) == "ET_kwDOAAiv9s4A_uCo"


def test_github_lookup_rejects_untrusted_schema_identifiers() -> None:
    connection = duckdb.connect(":memory:")

    with pytest.raises(ValueError, match="Invalid DuckDB schema identifier"):
        GithubLookup(connection, schema="github; DROP SCHEMA github")


def test_tenant_organization_lookup_matches_collected_and_enterprise_orgs() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github_test")
    connection.execute(
        "CREATE TABLE github_test.organizations (node_id VARCHAR)"
    )
    connection.execute(
        "CREATE TABLE github_test.enterprise_organizations (id VARCHAR)"
    )
    connection.execute(
        "INSERT INTO github_test.organizations VALUES ('ORG_COLLECTED')"
    )
    connection.execute(
        "INSERT INTO github_test.enterprise_organizations VALUES ('ORG_ENTERPRISE')"
    )
    lookup = GithubLookup(connection, schema="github_test")

    assert lookup.is_tenant_organization_node_id("ORG_COLLECTED") is True
    assert lookup.is_tenant_organization_node_id("ORG_ENTERPRISE") is True
    assert lookup.is_tenant_organization_node_id("ORG_EXTERNAL") is False


def test_collected_user_lookup_matches_organization_and_enterprise_users() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github_test")
    connection.execute("CREATE TABLE github_test.users (id VARCHAR)")
    connection.execute("CREATE TABLE github_test.enterprise_users (id VARCHAR)")
    connection.execute("INSERT INTO github_test.users VALUES ('USER_ORG')")
    connection.execute(
        "INSERT INTO github_test.enterprise_users VALUES ('USER_ENTERPRISE')"
    )
    lookup = GithubLookup(connection, schema="github_test")

    assert lookup.is_collected_user_node_id("USER_ORG") is True
    assert lookup.is_collected_user_node_id("USER_ENTERPRISE") is True
    assert lookup.is_collected_user_node_id("USER_EXTERNAL") is False


def test_canonical_scope_activation_requires_matching_target() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github_test")
    connection.execute(
        "CREATE TABLE github_test.organization_secrets "
        "(org_login VARCHAR, visibility VARCHAR)"
    )
    connection.execute(
        "CREATE TABLE github_test.organization_variables "
        "(org_login VARCHAR, visibility VARCHAR)"
    )
    connection.execute(
        "CREATE TABLE github_test.org_runner_group_access "
        "(org_login VARCHAR, runner_group_visibility VARCHAR, "
        "allows_public_repositories BOOLEAN)"
    )
    connection.execute(
        "INSERT INTO github_test.organization_secrets VALUES ('acme', 'all')"
    )
    connection.execute(
        "INSERT INTO github_test.organization_variables VALUES ('acme', 'private')"
    )
    connection.execute(
        "INSERT INTO github_test.org_runner_group_access VALUES "
        "('acme', 'all', false)"
    )
    lookup = GithubLookup(connection, schema="github_test")

    assert lookup.canonical_scope_has_targets("acme", "organization_secret", "all")
    assert lookup.canonical_scope_target_count(
        "acme", "organization_secret", "all"
    ) == 1
    assert not lookup.canonical_scope_has_targets(
        "acme", "organization_secret", "private_or_internal"
    )
    assert lookup.canonical_scope_has_targets(
        "acme", "organization_variable", "private_or_internal"
    )
    assert not lookup.canonical_scope_has_targets("acme", "runner_group", "all")
    assert lookup.canonical_scope_has_targets(
        "acme", "runner_group", "private_or_internal"
    )


def test_external_group_for_team_is_scoped_to_org_login() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github_test")
    connection.execute(
        "CREATE TABLE github_test.team_external_groups "
        "(org_login VARCHAR, team_database_id BIGINT, "
        "external_group_id BIGINT, external_group_name VARCHAR)"
    )
    connection.execute(
        "INSERT INTO github_test.team_external_groups VALUES "
        "('acme', 7, 100, 'Acme Engineering'), "
        "('other', 7, 200, 'Other Engineering')"
    )

    lookup = GithubLookup(connection, schema="github_test")

    assert lookup.external_group_for_team("acme", 7) == (100, "Acme Engineering")
    assert lookup.external_group_for_team("other", 7) == (200, "Other Engineering")


def test_scim_group_id_for_team_external_group_is_scoped_to_enterprise_org() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github_test")
    connection.execute(
        "CREATE TABLE github_test.enterprise_organizations "
        "(login VARCHAR, enterprise_node_id VARCHAR)"
    )
    connection.execute(
        "CREATE TABLE github_test.enterprise_scim_groups "
        "(id VARCHAR, display_name VARCHAR, enterprise_node_id VARCHAR)"
    )
    connection.execute(
        "INSERT INTO github_test.enterprise_organizations VALUES "
        "('acme', 'ENT_1'), ('other', 'ENT_2')"
    )
    connection.execute(
        "INSERT INTO github_test.enterprise_scim_groups VALUES "
        "('SCIM_1', 'Engineering', 'ENT_1'), "
        "('SCIM_2', 'Engineering', 'ENT_2')"
    )

    lookup = GithubLookup(connection, schema="github_test")

    assert (
        lookup.scim_group_id_for_team_external_group("acme", "Engineering")
        == "SCIM_1"
    )
    assert (
        lookup.scim_group_id_for_team_external_group("other", "Engineering")
        == "SCIM_2"
    )


def test_scim_group_id_for_team_external_group_skips_ambiguous_names() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github_test")
    connection.execute(
        "CREATE TABLE github_test.enterprise_organizations "
        "(login VARCHAR, enterprise_node_id VARCHAR)"
    )
    connection.execute(
        "CREATE TABLE github_test.enterprise_scim_groups "
        "(id VARCHAR, display_name VARCHAR, enterprise_node_id VARCHAR)"
    )
    connection.execute(
        "INSERT INTO github_test.enterprise_organizations VALUES ('acme', 'ENT_1')"
    )
    connection.execute(
        "INSERT INTO github_test.enterprise_scim_groups VALUES "
        "('SCIM_1', 'Engineering', 'ENT_1'), "
        "('SCIM_2', 'Engineering', 'ENT_1')"
    )

    lookup = GithubLookup(connection, schema="github_test")

    assert lookup.scim_group_id_for_team_external_group("acme", "Engineering") is None


def test_scim_group_id_for_team_external_group_skips_org_only_context() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github_test")
    ensure_optional_input_tables(connection, schema="github_test")

    lookup = GithubLookup(connection, schema="github_test")

    assert lookup.scim_group_id_for_team_external_group("acme", "Engineering") is None


def test_user_node_id_for_login_is_case_insensitive_and_scoped_to_org() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github_test")
    connection.execute(
        "CREATE TABLE github_test.users (id VARCHAR, login VARCHAR, org_login VARCHAR)"
    )
    connection.execute(
        "CREATE TABLE github_test.enterprise (id VARCHAR, slug VARCHAR)"
    )
    connection.execute(
        "CREATE TABLE github_test.enterprise_organizations "
        "(login VARCHAR, enterprise_node_id VARCHAR)"
    )
    connection.execute(
        "CREATE TABLE github_test.enterprise_users "
        "(id VARCHAR, login VARCHAR, enterprise_slug VARCHAR)"
    )
    connection.execute(
        "INSERT INTO github_test.users VALUES "
        "('USER_1', 'Alice', 'Acme'), "
        "('USER_2', 'Alice', 'Other')"
    )

    lookup = GithubLookup(connection, schema="github_test")

    assert lookup.user_node_id_for_login("acme", "alice") == "USER_1"
    assert lookup.user_node_id_for_login("other", "ALICE") == "USER_2"


def test_user_node_id_for_login_falls_back_to_enterprise_user_for_org() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github_test")
    ensure_optional_input_tables(connection, schema="github_test")
    connection.execute("INSERT INTO github_test.enterprise VALUES ('ENT_1', 'acme-ent')")
    connection.execute(
        "INSERT INTO github_test.enterprise_organizations "
        "(login, enterprise_node_id) VALUES "
        "('acme', 'ENT_1'), ('other', 'ENT_2')"
    )
    connection.execute(
        "INSERT INTO github_test.enterprise_users VALUES "
        "('USER_1', 'Alice', 'acme-ent'), "
        "('USER_2', 'Alice', 'other-ent')"
    )

    lookup = GithubLookup(connection, schema="github_test")

    assert lookup.user_node_id_for_login("acme", "alice") == "USER_1"
    assert lookup.user_node_id_for_login("other", "alice") is None


def test_workflow_step_secret_references_deduplicate_by_name_and_environment() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github_test")
    connection.execute(
        "CREATE TABLE github_test.workflow_steps "
        "(job_node_id VARCHAR, secret_references JSON, job_environment VARCHAR)"
    )
    connection.executemany(
        "INSERT INTO github_test.workflow_steps VALUES (?, ?, ?)",
        [
            ("JOB_1", '[{"name":"DEPLOY_TOKEN"}]', "prod"),
            ("JOB_1", '[{"name":"deploy_token"}, {"name":"API_KEY"}]', "prod"),
            ("JOB_1", '[{"name":"DEPLOY_TOKEN"}]', None),
            ("JOB_2", '[{"name":"OTHER_TOKEN"}]', "prod"),
        ],
    )

    lookup = GithubLookup(connection, schema="github_test")

    assert lookup.workflow_step_secret_references("JOB_1") == (
        ("DEPLOY_TOKEN", "prod"),
        ("API_KEY", "prod"),
        ("DEPLOY_TOKEN", None),
    )
