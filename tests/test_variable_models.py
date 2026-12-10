from datetime import datetime, timedelta, timezone
import json
from unittest.mock import MagicMock

import duckdb
import pytest
from openhound.sources.opengraph.entries import GraphContent
from openhound.sources.opengraph.source import _generate_graph_content

from openhound_github.app_installation_ids import app_installation_node_id
from openhound_github.kinds import edges as ek
from openhound_github.lookup import GithubLookup
from openhound_github.models.app_installation import AppInstallation
from openhound_github.models.classic_personal_access_token import (
    ClassicPersonalAccessToken,
)
from openhound_github.models.org_role import OrgRole
from openhound_github.models.personal_access_token import PersonalAccessToken
from openhound_github.models.repository_variable import RepoVariable
from openhound_github.models.repository_role import RepoRole
from openhound_github.models.org_variable import OrgVariable, SelectedOrgVariable
from openhound_github.models.scope import (
    ALL_REPOSITORIES_SCOPE,
    ORGANIZATION_VARIABLE_SCOPE_TYPE,
    PRIVATE_OR_INTERNAL_REPOSITORIES_SCOPE,
    Scope,
    scope_node_id,
)
from openhound_github.transforms import (
    ensure_app_installation_input_tables,
    ensure_optional_input_tables,
)
from openhound_github.workflow_reference_scope import build_workflow_reference_scope

from graph_schema_helpers import edge_is_traversable


def test_repository_variable_access_edge_is_traversable() -> None:
    variable = RepoVariable(
        name="DEPLOY_TARGET",
        value="prod",
        created_at=datetime.now(),
        org_login="acme",
        repository_name="repo",
        repository_node_id="R_1",
    )

    edge = next(edge for edge in variable.edges if edge.kind == ek.HAS_VARIABLE)

    assert edge_is_traversable(edge) is True


def test_canonical_org_variable_visibility_uses_target_scope() -> None:
    all_variable = OrgVariable(
        name="DEPLOY_TARGET",
        value="prod",
        created_at=datetime.now(),
        visibility="all",
        org_login="acme",
    )
    private_variable = OrgVariable(
        name="PRIVATE_TARGET",
        value="private",
        created_at=datetime.now(),
        visibility="private",
        org_login="acme",
    )
    lookup = MagicMock()
    lookup.org_id_for_login.return_value = "O_1"
    all_variable._lookup = lookup
    private_variable._lookup = lookup

    all_edge = next(iter(all_variable._all_repo_edges))
    private_edge = next(iter(private_variable._private_repo_edges))

    assert all_edge.kind == ek.SCOPED_TO
    assert all_edge.start.value == scope_node_id(
        "O_1", ORGANIZATION_VARIABLE_SCOPE_TYPE, ALL_REPOSITORIES_SCOPE
    )
    assert private_edge.start.value == scope_node_id(
        "O_1",
        ORGANIZATION_VARIABLE_SCOPE_TYPE,
        PRIVATE_OR_INTERNAL_REPOSITORIES_SCOPE,
    )
    assert edge_is_traversable(all_edge) is True
    lookup.repository_node_ids_for_org.assert_not_called()
    lookup.private_repository_node_ids_for_org.assert_not_called()


def test_selected_org_variable_remains_direct() -> None:
    selected = SelectedOrgVariable(
        name="DEPLOY_TARGET", repository_node_id="R_1", org_login="acme"
    )
    selected._lookup = MagicMock(org_id_for_login=lambda _login: "O_1")

    edges = list(selected.edges)

    assert [edge.kind for edge in edges] == [ek.HAS_VARIABLE]
    assert edges[0].start.value == "R_1"


@pytest.mark.parametrize(
    "scope_name,creation_flags,has_targets,expected",
    [
        (ALL_REPOSITORIES_SCOPE, (False, False, False, False), True, ["owners"]),
        (
            ALL_REPOSITORIES_SCOPE,
            (True, False, False, False),
            True,
            ["owners", "members"],
        ),
        (
            PRIVATE_OR_INTERNAL_REPOSITORIES_SCOPE,
            (True, True, False, False),
            True,
            ["owners"],
        ),
        (
            PRIVATE_OR_INTERNAL_REPOSITORIES_SCOPE,
            (False, False, True, False),
            True,
            ["owners", "members"],
        ),
        (
            PRIVATE_OR_INTERNAL_REPOSITORIES_SCOPE,
            (False, False, False, True),
            True,
            ["owners", "members"],
        ),
        (ALL_REPOSITORIES_SCOPE, (True, True, True, True), False, []),
        ("selected", (True, True, True, True), True, []),
    ],
)
def test_org_variable_scope_read_via_repository_creation(
    scope_name, creation_flags, has_targets, expected
):
    scope = Scope(
        org_node_id="O1",
        org_login="acme",
        scope_type=ORGANIZATION_VARIABLE_SCOPE_TYPE,
        scope=scope_name,
    )
    lookup = MagicMock()
    lookup.canonical_scope_has_targets.return_value = has_targets
    lookup.members_can_create_repository.return_value = creation_flags
    lookup.org_role_node_id.side_effect = lambda org_id, name, *, builtin_only: name
    scope._lookup = lookup

    edges = [edge for edge in scope.edges if edge.kind == ek.CAN_READ_VARIABLE]
    assert [edge.start.value for edge in edges] == expected
    assert all(
        edge.end.value == scope.node_id
        and edge.start.match_by == edge.end.match_by == "id"
        and edge_is_traversable(edge)
        for edge in edges
    )
    assert all(not hasattr(edge.properties, "query_composition") for edge in edges)
    lookup.repository_variable_targets.assert_not_called()

    lookup.org_role_node_id.side_effect = None
    lookup.org_role_node_id.return_value = None
    assert all(edge.kind != ek.CAN_READ_VARIABLE for edge in scope.edges)


@pytest.fixture
def variable_lookup():
    with duckdb.connect() as con:
        con.execute("""
            CREATE SCHEMA github;
            CREATE TABLE github.organizations AS SELECT * FROM
                (VALUES ('O1', 'acme', 1), ('O2', 'other', 2)) AS t(node_id, login, database_id);
            CREATE TABLE github.repositories AS SELECT * FROM
                (VALUES ('R1', 'acme', 'public', 11), ('R2', 'acme', 'internal', 12),
                        ('R3', 'acme', 'private', 13), ('R4', 'other', 'private', 14))
                AS t(node_id, org_login, visibility, database_id);
            CREATE TABLE github.repository_variables AS SELECT * FROM
                (VALUES ('R1', 'TARGET')) AS t(repository_node_id, name);
            CREATE TABLE github.environment_variables AS SELECT * FROM
                (VALUES ('R1', 'E1', 'prod', 'TARGET'), ('R1', 'E2', 'stage', 'TARGET'),
                        ('R2', 'E3', 'prod', 'TARGET'))
                AS t(repository_node_id, environment_node_id, environment_name, name);
            CREATE TABLE github.organization_variables AS SELECT * FROM
                (VALUES ('Acme', 'TARGET', 'all'), ('acme', 'PRIVATE', 'private'),
                        ('acme', 'PICKED', 'selected'), ('acme', 'UNSHARED', 'selected'),
                        ('other', 'TARGET', 'all'))
                AS t(org_login, name, visibility);
            CREATE TABLE github.selected_organization_variables AS SELECT * FROM
                (VALUES ('R1', 'acme', 'picked'), ('R2', 'other', 'picked'),
                        ('R4', 'acme', 'picked'), ('R1', 'acme', 'unknown'))
                AS t(repository_node_id, org_login, variable_name);
        """)
        build_workflow_reference_scope(con, "github")
        yield GithubLookup(con)


def test_variable_scope_resolves_collected_targets_and_repository_visibility(
    variable_lookup,
) -> None:
    lookup = variable_lookup
    public = lookup.repository_variable_targets("R1")
    assert public.repository == {"GH_Variable_R1_TARGET"}
    assert public.environment == {
        "GH_EnvironmentVariable_E1_TARGET",
        "GH_EnvironmentVariable_E2_TARGET",
    }
    assert public.shared_organization == {
        "GH_OrgVariable_O1_TARGET",
        "GH_OrgVariable_O1_PICKED",
    }
    assert lookup.repository_variable_targets("R2").environment == {
        "GH_EnvironmentVariable_E3_TARGET"
    }
    for repo_id in ("R2", "R3"):
        assert lookup.repository_variable_targets(repo_id).shared_organization == {
            "GH_OrgVariable_O1_TARGET",
            "GH_OrgVariable_O1_PRIVATE",
        }
    assert lookup.repository_variable_targets("R4").shared_organization == {
        "GH_OrgVariable_O2_TARGET"
    }
    assert lookup.organization_variable_targets("O1") == {
        "GH_OrgVariable_O1_TARGET",
        "GH_OrgVariable_O1_PRIVATE",
        "GH_OrgVariable_O1_PICKED",
        "GH_OrgVariable_O1_UNSHARED",
    }
    assert not lookup.repository_variable_targets("missing").shared_organization
    assert {
        candidate.node_id
        for candidate in lookup.workflow_reference_candidates(
            "variable", "target", "R1", "prod"
        )
    } == public.repository | {
        "GH_EnvironmentVariable_E1_TARGET",
        "GH_OrgVariable_O1_TARGET",
    }

    repo_role = RepoRole(
        id=100,
        name="writer",
        type="custom",
        permissions=["write_repo_contents"],
        org_login="acme",
        repository_node_id="R1",
        repository_name="repo",
        repository_full_name="acme/repo",
    )
    repo_role._lookup = lookup
    repo_edges = list(repo_role._variable_read_edges)
    assert {
        edge.end.value for edge in repo_edges
    } == public.repository | public.environment | public.shared_organization
    assert all(
        edge.start.value == repo_role.node_id
        and edge.start.match_by == edge.end.match_by == "id"
        and edge_is_traversable(edge)
        for edge in repo_edges
    )
    repo_role.permissions = []
    repo_role.base_role = "write"
    assert list(repo_role._variable_read_edges) == []

    org_role = OrgRole(
        id=200,
        name="variable-reader",
        type="custom",
        created_at=datetime(2026, 1, 1),
        permissions=["write_organization_actions_variables"],
        org_node_id="O1",
        org_login="acme",
    )
    org_role._lookup = lookup
    assert {
        edge.end.value for edge in org_role._variable_read_edges
    } == lookup.organization_variable_targets("O1")

    org_role.permissions = ["write_repo_contents"]
    repo_derived = {edge.end.value for edge in org_role._variable_read_edges}
    assert repo_derived == (
        public.repository
        | public.environment
        | public.shared_organization
        | {"GH_EnvironmentVariable_E3_TARGET", "GH_OrgVariable_O1_PRIVATE"}
    )

    org_role.permissions.append("write_organization_actions_variables")
    combined = list(org_role._variable_read_edges)
    expected = repo_derived | lookup.organization_variable_targets("O1")
    assert {edge.end.value for edge in combined} == expected
    assert len(combined) == len(expected)


def _seed_variable_owner(lookup, owner_grants):
    con = lookup.client
    ensure_optional_input_tables(con)
    con.execute("""
        ALTER TABLE github.enterprise_users ADD COLUMN IF NOT EXISTS database_id BIGINT;
        ALTER TABLE github.repo_roles ADD COLUMN IF NOT EXISTS org_login VARCHAR;
        ALTER TABLE github.repo_roles ADD COLUMN IF NOT EXISTS type VARCHAR;
        INSERT INTO github.enterprise_users (id, database_id) VALUES ('U1', 101);
        INSERT INTO github.enterprise_organizations (id, login, enterprise_node_id)
            VALUES ('O1', 'acme', 'ENT'), ('O2', 'other', 'ENT');
        INSERT INTO github.repo_roles
            (id, name, base_role, repository_node_id, permissions, org_login, type)
            VALUES (1, 'writer', NULL, 'R1', '["write_repo_contents"]', 'acme', 'custom'),
                   (2, 'inheritor', 'writer', 'R1', '[]', 'acme', 'custom');
        INSERT INTO github.org_roles
            (id, name, type, permissions, org_node_id, org_login)
            VALUES (42, 'variable-manager', 'custom',
                    '["write_organization_actions_variables"]', 'O1', 'acme');
    """)
    if "repo" in owner_grants:
        con.execute("""
            INSERT INTO github.repo_role_assignments
                (node_id, assignee_type, repo_node_id, role_name)
                VALUES ('U1', 'user', 'R1', 'inheritor')
        """)
    if "org" in owner_grants:
        con.execute("""
            INSERT INTO github.org_role_members (node_id, org_role_name, org_login)
                VALUES ('U1', 'variable-manager', 'acme')
        """)


@pytest.mark.parametrize(
    "scopes,overrides,owner_grants,expected_routes",
    [
        (["repo"], {}, {"repo", "org"}, {"repo"}),
        (["admin:org"], {}, {"repo", "org"}, {"org"}),
        (["repo", "admin:org"], {}, {"repo", "org"}, {"repo", "org"}),
        (["repo", "admin:org"], {}, {"repo"}, {"repo"}),
        (["repo", "admin:org"], {}, {"org"}, {"org"}),
        (["repo", "admin:org"], {}, set(), set()),
        (["public_repo"], {}, {"repo", "org"}, set()),
        (["repo"], {"authorized_organizations": []}, {"repo", "org"}, set()),
        (["repo"], {"authorized_organizations": ["other"]}, {"repo", "org"}, set()),
        (["repo"], {"owner_id": None}, {"repo", "org"}, set()),
        (["repo"], {"credential_state": "revoked"}, {"repo", "org"}, set()),
        (["repo"], {"expires_at": datetime(2000, 1, 1)}, {"repo", "org"}, set()),
    ],
)
def test_classic_pat_variable_reads_are_bounded_by_scope_and_owner(
    variable_lookup, scopes, overrides, owner_grants, expected_routes
):
    lookup = variable_lookup
    _seed_variable_owner(lookup, owner_grants)

    data = {
        "credential_id": 12,
        "owner_id": 101,
        "scopes": scopes,
        "credential_state": "active",
        "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
        "authorized_organizations": ["Acme", "acme"],
        "enterprise_node_id": "ENT",
        "enterprise_name": "enterprise",
    }
    expected = set()
    if "repo" in expected_routes:
        targets = lookup.repository_variable_targets("R1")
        expected.update(
            targets.repository, targets.environment, targets.shared_organization
        )
    if "org" in expected_routes:
        expected.update(lookup.organization_variable_targets("O1"))
    _assert_variable_export(
        lookup, ClassicPersonalAccessToken, {**data, **overrides}, expected
    )


def _assert_variable_export(lookup, model, data, expected):
    entries = _generate_graph_content(
        [data],
        model,
        150,
        apply_context=lambda token: setattr(token, "_lookup", lookup),
    )
    token_id = next(entries)["graph"]["content"]["id"]
    result = [
        edge
        for entry in entries
        for edge in json.loads(GraphContent(**entry).model_dump_json())["graph"][
            "content"
        ]
        if edge["kind"] == ek.CAN_READ_VARIABLE
    ]
    assert {edge["end"]["value"] for edge in result} == expected
    assert len(result) == len(expected)
    assert all(
        edge["start"]["value"] == token_id
        and edge["start"]["match_by"] == edge["end"]["match_by"] == "id"
        and edge_is_traversable(edge)
        and "query_composition" not in edge["properties"]
        for edge in result
    )


@pytest.mark.parametrize(
    "permissions,selection,owner_grants,overrides,expected_routes",
    [
        ({"repository": {"actions_variables": "read"}}, "all", {"repo"}, {}, {"repo"}),
        (
            {"repository": {"environments": "read"}},
            "selected",
            {"repo"},
            {},
            {"environment"},
        ),
        (
            {"repository": {"actions_variables": "write"}},
            "subset",
            {"repo"},
            {},
            {"repo"},
        ),
        (
            {"organization": {"organization_actions_variables": "read"}},
            "none",
            {"org"},
            {},
            {"org"},
        ),
        (
            {
                "repository": {"actions_variables": "write", "environments": "write"},
                "organization": {"organization_actions_variables": "write"},
            },
            "all",
            {"repo", "org"},
            {},
            {"repo", "environment", "org"},
        ),
        (
            {"repository": {"actions_variables": "read", "environments": "read"}},
            "subset",
            {"repo"},
            {"id": 99},
            set(),
        ),
        (
            {"repository": {"actions_variables": "read"}},
            "none",
            {"repo"},
            {},
            set(),
        ),
        ({"repository": {"contents": "write"}}, "all", {"repo", "org"}, {}, set()),
        (
            {"repository": {"actions_variables": "read"}},
            "all",
            {"org"},
            {},
            set(),
        ),
        (
            {"organization": {"organization_actions_variables": "read"}},
            "all",
            {"repo"},
            {},
            set(),
        ),
        (
            {"repository": {"environments": "read"}},
            "all",
            {"repo"},
            {"token_expired": True},
            set(),
        ),
        (
            {"repository": {"environments": "read"}},
            "all",
            {"repo"},
            {"token_expires_at": datetime(2000, 1, 1)},
            set(),
        ),
        (
            {"repository": {"environments": "read"}},
            "all",
            {"repo"},
            {"expires_at": datetime(2000, 1, 1)},
            set(),
        ),
    ],
)
def test_fine_grained_pat_variable_reads_follow_scope_and_owner(
    variable_lookup, permissions, selection, owner_grants, overrides, expected_routes
):
    lookup = variable_lookup
    _seed_variable_owner(lookup, owner_grants)
    ensure_app_installation_input_tables(lookup.client)
    if "repo" in owner_grants:
        lookup.client.execute("""
            INSERT INTO github.repo_roles
                (id, name, repository_node_id, permissions, org_login, type)
                VALUES (3, 'writer', 'R2', '["write_repo_contents"]', 'acme', 'custom'),
                       (4, 'writer', 'R4', '["write_repo_contents"]', 'other', 'custom');
            INSERT INTO github.repo_role_assignments
                (node_id, assignee_type, repo_node_id, role_name)
                VALUES ('U1', 'user', 'R2', 'writer'), ('U1', 'user', 'R4', 'writer');
        """)
    lookup.client.execute("""
        INSERT INTO github.pat_repo_access (pat_id, node_id, org_login)
            VALUES (12, 'R1', 'acme'), (12, 'R4', 'acme'), (12, 'R2', 'other');
    """)
    data = {
        "id": 12,
        "token_id": 34,
        "token_name": "test",
        "token_expired": False,
        "owner": {"login": "owner", "id": 101, "type": "User", "node_id": "U1"},
        "org_login": "acme",
        "permissions": permissions,
        "repository_selection": selection,
    }
    expected = set()
    for repo_id in ("R1", "R2") if selection == "all" else ("R1",):
        targets = lookup.repository_variable_targets(repo_id)
        if "repo" in expected_routes:
            expected.update(targets.repository, targets.shared_organization)
        if "environment" in expected_routes:
            expected.update(targets.environment)
    if "org" in expected_routes:
        expected.update(lookup.organization_variable_targets("O1"))
    _assert_variable_export(
        lookup, PersonalAccessToken, {**data, **overrides}, expected
    )


@pytest.mark.parametrize(
    "permissions,selection,creation_flags,overrides,expected_routes,expected_scopes",
    [
        (
            {"actions_variables": "read"},
            "all",
            (True, True, True, True),
            {},
            {"repo"},
            (),
        ),
        (
            {"environments": "read"},
            "selected",
            (None, None, None, None),
            {},
            {"environment"},
            (),
        ),
        (
            {"organization_actions_variables": "read"},
            "selected",
            (None, None, None, None),
            {},
            {"org"},
            (),
        ),
        (
            {"actions_variables": "write", "administration": "write"},
            "selected",
            (True, True, True, True),
            {},
            {"repo"},
            (),
        ),
        (
            {"actions_variables": "read", "administration": "write"},
            "all",
            (True, True, False, False),
            {},
            {"repo"},
            (ALL_REPOSITORIES_SCOPE,),
        ),
        (
            {"actions_variables": "read", "administration": "write"},
            "all",
            (False, False, False, True),
            {},
            {"repo"},
            (ALL_REPOSITORIES_SCOPE, PRIVATE_OR_INTERNAL_REPOSITORIES_SCOPE),
        ),
        (
            {"actions_variables": "read", "repository_creation": "write"},
            "all",
            (False, False, False, True),
            {},
            {"repo"},
            (ALL_REPOSITORIES_SCOPE, PRIVATE_OR_INTERNAL_REPOSITORIES_SCOPE),
        ),
        (
            {"actions_variables": "read", "repository_creation": "read"},
            "all",
            (False, False, False, True),
            {},
            {"repo"},
            (),
        ),
        (
            {"actions_variables": "read", "administration": "write"},
            "all",
            (None, None, None, None),
            {},
            {"repo"},
            (),
        ),
        (
            {"actions_variables": "read", "administration": "write"},
            "all",
            (True, True, True, True),
            {"suspended_at": datetime(2026, 1, 1)},
            set(),
            (),
        ),
        (
            {"organization_actions_variables": "read", "actions_variables": "read"},
            "all",
            (True, True, True, True),
            {"target_type": "Enterprise", "enterprise_node_id": "ENT"},
            set(),
            (),
        ),
    ],
)
def test_app_installation_reads_variables_with_its_own_grants(
    variable_lookup,
    permissions,
    selection,
    creation_flags,
    overrides,
    expected_routes,
    expected_scopes,
):
    lookup = variable_lookup
    con = lookup.client
    ensure_app_installation_input_tables(con)
    con.execute("""
        ALTER TABLE github.organizations ADD COLUMN members_can_create_repositories BOOLEAN;
        ALTER TABLE github.organizations ADD COLUMN members_can_create_public_repositories BOOLEAN;
        ALTER TABLE github.organizations ADD COLUMN members_can_create_internal_repositories BOOLEAN;
        ALTER TABLE github.organizations ADD COLUMN members_can_create_private_repositories BOOLEAN;
        INSERT INTO github.scopes (org_login, org_node_id, scope_type, scope)
            VALUES ('acme', 'O1', 'organization_variable', 'all'),
                   ('acme', 'O1', 'organization_variable', 'private_or_internal');
    """)
    con.execute(
        """
        UPDATE github.organizations SET members_can_create_repositories = ?,
            members_can_create_public_repositories = ?,
            members_can_create_internal_repositories = ?,
            members_can_create_private_repositories = ?
        WHERE node_id = 'O1'
    """,
        list(creation_flags),
    )
    installation_id = app_installation_node_id(12, "Organization", 1)
    con.execute(
        """
        INSERT INTO github.app_installation_repo_access
            (installation_node_id, repository_database_id, org_login)
            VALUES (?, 11, 'acme'), (?, 14, 'acme'), (?, 12, 'other')
    """,
        [installation_id] * 3,
    )
    data = {
        "id": 12,
        "app_id": 34,
        "account": {"id": 1},
        "created_at": datetime(2026, 1, 1),
        "target_type": "Organization",
        "org_login": "acme",
        "permissions": permissions,
        "repository_selection": selection,
    }
    expected = {
        scope_node_id("O1", ORGANIZATION_VARIABLE_SCOPE_TYPE, scope)
        for scope in expected_scopes
    }
    for repo_id in ("R1", "R2", "R3") if selection == "all" else ("R1",):
        targets = lookup.repository_variable_targets(repo_id)
        if "repo" in expected_routes:
            expected.update(targets.repository, targets.shared_organization)
        if "environment" in expected_routes:
            expected.update(targets.environment)
    if "org" in expected_routes:
        expected.update(lookup.organization_variable_targets("O1"))

    _assert_variable_export(lookup, AppInstallation, {**data, **overrides}, expected)
    if expected_scopes:
        scope_targets = {
            scope_node_id("O1", ORGANIZATION_VARIABLE_SCOPE_TYPE, scope)
            for scope in expected_scopes
        }
        con.execute("DELETE FROM github.repositories WHERE org_login = 'acme'")
        _assert_variable_export(GithubLookup(con), AppInstallation, data, scope_targets)
        con.execute("DELETE FROM github.scopes")
        _assert_variable_export(GithubLookup(con), AppInstallation, data, set())
