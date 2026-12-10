"""Secret scanning access is permission-based and bounded by repository scope."""

from graph_schema_helpers import edge_is_traversable

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest

from openhound_github.app_installation_ids import app_installation_node_id
from openhound_github.kinds import edges as ek
from openhound_github.kinds import nodes as nk
from openhound_github.lookup import GithubLookup
from openhound_github.models.app_installation import AppInstallation
from openhound_github.models.classic_personal_access_token import (
    ClassicPersonalAccessToken,
)
from openhound_github.models.org_role import OrgRole
from openhound_github.models.personal_access_token import PersonalAccessToken
from openhound_github.models.personal_access_token_request import (
    PersonalAccessTokenRequest,
)
from openhound_github.models.secret_scanning_alert import SecretScanningAlert
from openhound_github.models.secret_scanning_access import MANAGE, VIEW
from openhound_github.role_ids import role_node_id
from openhound_github.secret_scanning_ids import secret_scanning_alert_node_id as ssa_id
from openhound_github.transforms import (
    ensure_optional_input_tables,
    ensure_app_installation_input_tables,
)


NOW = datetime.now(timezone.utc)


def insert(con, table, row):
    columns = ", ".join(row)
    values = [json.dumps(v) if isinstance(v, (dict, list)) else v for v in row.values()]
    con.execute(
        f"INSERT INTO github.{table} ({columns}) VALUES ({','.join('?' for _ in row)})",
        values,
    )


def alert_row(
    repo_id="R_1", org="Acme", private=True, owner_id="O_1", owner_type="Organization"
):
    return dict(
        number=1,
        created_at=NOW.isoformat(),
        url="https://api.example.test/alert/1",
        html_url="https://example.test/alert/1",
        state="open",
        secret_type="test",
        secret="DO_NOT_LOAD_SECRET_VALUES",
        org_login=org,
        repository=dict(
            id=int(repo_id.split("_")[-1]),
            node_id=repo_id,
            name=repo_id,
            full_name=f"{org}/{repo_id}",
            private=private,
            owner=dict(id=1, node_id=owner_id, type=owner_type, login=org),
        ),
    )


@pytest.fixture
def lookup():
    with duckdb.connect(":memory:") as con:
        con.execute("CREATE SCHEMA github")
        con.execute(
            "CREATE TABLE github.organizations (node_id VARCHAR, login VARCHAR, database_id BIGINT)"
        )
        con.execute(
            "INSERT INTO github.organizations VALUES ('O_1', 'Acme', 101), ('O_2', 'Other', 102)"
        )
        ensure_optional_input_tables(con)
        ensure_app_installation_input_tables(con)
        con.execute("ALTER TABLE github.repositories ADD COLUMN visibility VARCHAR")
        con.execute("ALTER TABLE github.repo_roles ADD COLUMN type VARCHAR")
        con.execute("ALTER TABLE github.repo_roles ADD COLUMN org_login VARCHAR")
        con.execute("ALTER TABLE github.org_roles ADD COLUMN source VARCHAR")
        con.execute("ALTER TABLE github.org_role_members ADD COLUMN org_role_id BIGINT")
        con.execute("ALTER TABLE github.org_role_members ADD COLUMN assignment VARCHAR")
        con.execute("ALTER TABLE github.org_role_teams ADD COLUMN org_role_id BIGINT")
        con.execute("ALTER TABLE github.enterprise_users ADD COLUMN database_id BIGINT")
        con.execute(
            "CREATE TABLE github.secret_scanning_alerts (number BIGINT, created_at VARCHAR, url VARCHAR, html_url VARCHAR, state VARCHAR, secret_type VARCHAR, secret VARCHAR, repository JSON, org_login VARCHAR)"
        )
        insert(con, "enterprise", dict(id="E_1", slug="enterprise"))
        for oid, login in [("O_1", "Acme"), ("O_2", "Other")]:
            insert(
                con,
                "enterprise_organizations",
                dict(id=oid, login=login, enterprise_node_id="E_1"),
            )
            for rid, name, typ, permissions, base, source in [
                (1, "owners", "default", [], "admin", None),
                (2, "members", "default", [], "read", None),
                (3, "security_manager", "custom", [], "read", "Predefined"),
                (42, "scoped", "custom", [VIEW], None, "Organization"),
                (43, "ordinary", "custom", [], None, "Organization"),
                (44, "org_security", "custom", [MANAGE], None, "Organization"),
            ]:
                insert(
                    con,
                    "org_roles",
                    dict(
                        id=rid,
                        name=name,
                        type=typ,
                        permissions=permissions,
                        base_role=base,
                        source=source,
                        org_node_id=oid,
                        org_login=login,
                    ),
                )
        for rid, org, private in [
            ("R_1", "Acme", True),
            ("R_2", "Acme", False),
            ("R_3", "Other", True),
        ]:
            insert(
                con,
                "repositories",
                dict(
                    node_id=rid,
                    database_id=int(rid[-1]),
                    org_login=org,
                    visibility="private" if private else "public",
                ),
            )
            insert(
                con,
                "secret_scanning_alerts",
                alert_row(rid, org, private, "O_1" if org == "Acme" else "O_2"),
            )
            for role_id, name, typ, perms, base in [
                (1, "admin", "default", [], None),
                (2, "read", "default", [], None),
                (77, "reader", "custom", [VIEW], None),
                (78, "inherited", "custom", [], "admin"),
            ]:
                insert(
                    con,
                    "repo_roles",
                    dict(
                        id=role_id,
                        name=name,
                        type=typ,
                        permissions=perms,
                        base_role=base,
                        repository_node_id=rid,
                        org_login=org,
                    ),
                )
        for uid, role in [
            ("U_1", "ADMIN"),
            ("U_2", "MEMBER"),
            ("U_3", "MEMBER"),
            ("U_4", "MEMBER"),
        ]:
            insert(con, "users", dict(id=uid, login=uid, role=role, org_login="Acme"))
            insert(
                con,
                "enterprise_users",
                dict(
                    id=uid,
                    database_id=int(uid[-1]),
                    login=uid,
                    enterprise_slug="enterprise",
                ),
            )
        insert(
            con,
            "org_role_members",
            dict(
                node_id="U_2",
                org_role_name="security_manager",
                org_role_id=3,
                org_login="Acme",
                assignment="direct",
            ),
        )
        insert(
            con,
            "repo_role_assignments",
            dict(
                node_id="U_3",
                assignee_type="user",
                repo_node_id="R_1",
                role_name="reader",
            ),
        )
        yield GithubLookup(con)


def test_repository_permission_resolution_uses_scoped_roles_and_parent_teams(lookup):
    lookup.client.execute(
        "INSERT INTO github.repo_role_assignments (node_id, assignee_type, repo_node_id, role_name) "
        "VALUES ('T_PARENT', 'team', 'R_1', 'inherited'), "
        "('U_3', NULL, 'R_1', 'inherited'), ('T_PARENT', NULL, 'R_2', 'inherited')"
    )
    insert(lookup.client, "teams", dict(id="T_CHILD", parent_team={"id": "T_PARENT"}))
    insert(lookup.client, "team_members", dict(id="U_4", team_id="T_CHILD"))

    has_permission = lookup.repository_role_access().has_repository_permission
    permission = "edit_repo_protections"
    custom_role = role_node_id("repository", 1, 78, builtin=False)

    for principal in (
        (nk.USER, "U_4"),
        (nk.TEAM, "T_CHILD"),
        (nk.TEAM, "T_PARENT"),
        (nk.REPO_ROLE, custom_role),
    ):
        assert has_permission(principal, permission, "R_1")
        assert not has_permission(principal, permission, "R_2")
    assert has_permission((nk.USER, "U_1"), permission, "R_2")
    assert not has_permission((nk.USER, "U_1"), permission, "R_3")
    assert not has_permission((nk.USER, "U_3"), permission, "R_1")
    assert has_permission((nk.USER, "U_3"), VIEW, "R_1")


@pytest.mark.parametrize("is_app", [False, True])
def test_selected_repository_grants_are_indexed_once_and_stay_in_scope(
    lookup, monkeypatch, is_app
):
    access = lookup.repository_role_access()
    rows = access.rows
    table = "app_installation_repo_access" if is_app else "pat_repo_access"
    principal_field = "installation_node_id" if is_app else "pat_id"
    repository_field = "repository_database_id" if is_app else "node_id"
    lookup.client.execute(
        "UPDATE github.repositories SET database_id = 1 WHERE node_id = 'R_3'"
    )
    for grant, repository, organization in [
        (10, 1 if is_app else "R_1", "Acme"),
        (20, 2 if is_app else "R_2", "acME"),
        (20, 1 if is_app else "R_1", "Other"),
        (10, 3 if is_app else "R_3", "Acme"),
    ]:
        insert(
            lookup.client,
            table,
            {
                principal_field: f"GH_AppInstallation_{grant}" if is_app else grant,
                repository_field: repository,
                "org_login": organization,
            },
        )
    grant_reads = 0

    def count_grant_reads(name):
        nonlocal grant_reads
        if name == table:
            grant_reads += 1
        return rows(name)

    monkeypatch.setattr(access, "rows", count_grant_reads)
    for grant, expected in [(10, {"R_1"}), (20, {"R_2"}), (30, set())]:
        principal_id = (
            app_installation_node_id(grant, "Organization", 101) if is_app else grant
        )
        assert (
            access.repository_scope(
                org_id="O_1",
                selection="selected",
                access_rows=table,
                principal_id=principal_id,
                id_field=principal_field,
                repository_field=repository_field,
            )
            == expected
        )
    assert grant_reads == 1


@pytest.mark.parametrize("has_org_base_role", [False, True])
def test_organization_owner_inherits_protection_edits_through_role_edges(
    lookup, has_org_base_role
):
    if has_org_base_role:
        insert(
            lookup.client,
            "org_roles",
            dict(
                id=45,
                name="all_repo_admin",
                type="custom",
                source="Predefined",
                base_role="admin",
                org_login="Acme",
                org_node_id="O_1",
                permissions=[],
            ),
        )
    role = OrgRole(
        id=1,
        name="owners",
        type="default",
        base_role="admin",
        permissions=[],
        org_node_id="O_1",
        org_login="Acme",
        created_at=NOW,
    )
    role._lookup = lookup

    edges = list(role.edges)
    assert all(edge.kind != ek.CAN_EDIT_PROTECTION for edge in edges)
    inherited = [edge for edge in edges if edge.kind == ek.HAS_BASE_ROLE]
    if has_org_base_role:
        expected = {role_node_id("organization", 101, 45, builtin=False)}
    else:
        expected = {
            role_node_id("repository", repo_id, "admin", builtin=True)
            for repo_id in (1, 2)
        }
    assert {edge.end.value for edge in inherited} == expected
    assert all(edge.start.value == role.node_id for edge in inherited)
    assert all(edge_is_traversable(edge) for edge in inherited)


def test_organization_role_emits_protection_edges_for_its_direct_grant(lookup):
    role = OrgRole(
        id=45,
        name="Protection Editor",
        type="custom",
        permissions=["edit_repo_protections"],
        org_node_id="O_1",
        org_login="Acme",
        created_at=NOW,
    )
    role._lookup = lookup

    protection_edges = [edge for edge in role.edges if edge.kind == ek.CAN_EDIT_PROTECTION]
    assert {edge.end.value for edge in protection_edges} == {"R_1", "R_2"}
    assert all(edge.start.value == role.node_id for edge in protection_edges)
    assert all(edge_is_traversable(edge) for edge in protection_edges)
    assert all(not edge.properties.composed for edge in protection_edges)
    assert all(not hasattr(edge.properties, "query_composition") for edge in protection_edges)


def credential(lookup, kind="fine", **overrides):
    data = {
        "fine": dict(
            id=10,
            token_id=20,
            token_name="test",
            token_expired=False,
            repository_selection="all",
            org_login="Acme",
            permissions={"repository": {"secret_scanning_alerts": "read"}},
            owner=dict(id=3, node_id="U_3", login="reader", type="User"),
        ),
        "app": dict(
            id=30,
            app_id=40,
            target_type="Organization",
            org_login="Acme",
            created_at=NOW,
            repository_selection="all",
            permissions={"secret_scanning_alerts": "read"},
        ),
        "classic": dict(
            credential_id=50,
            owner_id=3,
            scopes=["security_events"],
            credential_state="active",
            authorized_organizations=["Acme"],
            enterprise_node_id="E_1",
            enterprise_name="enterprise",
        ),
    }[kind]
    item = {
        "fine": PersonalAccessToken,
        "app": AppInstallation,
        "classic": ClassicPersonalAccessToken,
    }[kind].model_validate({**data, **overrides})
    item._lookup = lookup
    return item


@pytest.mark.parametrize(
    ("selection", "grant_repositories", "overrides", "expected"),
    [
        ("all", [], {}, {"R_1"}),
        ("selected", ["R_1", "R_2"], {}, {"R_1"}),
        ("subset", ["R_1"], {}, {"R_1"}),
        ("selected", ["R_2"], {}, set()),
        ("selected", [], {}, set()),
        (
            "all",
            [],
            {"owner": dict(id=3, node_id="U_3", login="reader", type="User")},
            set(),
        ),
        (
            "all",
            [],
            {"owner": dict(id=4, node_id="", login="editor", type="User")},
            set(),
        ),
        ("all", [], {"permissions": {"repository": {"administration": "read"}}}, set()),
        (
            "all",
            [],
            {"permissions": {"organization": {"organization_administration": "write"}}},
            set(),
        ),
        ("all", [], {"token_expired": True}, set()),
        ("all", [], {"expires_at": NOW - timedelta(days=1)}, set()),
        (
            "all",
            [],
            {"token_expires_at": (NOW - timedelta(days=1)).replace(tzinfo=None)},
            set(),
        ),
    ],
    ids=[
        "all-repository-grant",
        "selected-capped-by-owner",
        "legacy-subset",
        "owner-repository-excluded",
        "selected-grant-missing",
        "owner-lacks-permission",
        "owner-identity-missing",
        "read-only",
        "wrong-permission-scope",
        "expired-flag",
        "grant-expired",
        "token-expired",
    ],
)
def test_fine_grained_pat_protection_edits_require_both_token_and_owner_grants(
    lookup, selection, grant_repositories, overrides, expected
):
    insert(
        lookup.client,
        "repo_role_assignments",
        dict(
            node_id="U_4",
            assignee_type="user",
            repo_node_id="R_1",
            role_name="inherited",
        ),
    )
    for repo_id in grant_repositories:
        insert(
            lookup.client,
            "pat_repo_access",
            dict(pat_id=10, node_id=repo_id, org_login="ACME"),
        )
    settings = {
        "repository_selection": selection,
        "permissions": {"repository": {"administration": "write"}},
        "owner": dict(id=4, node_id="U_4", login="editor", type="User"),
        **overrides,
    }
    item = credential(lookup, **settings)

    protection_edges = [
        edge for edge in item.edges if edge.kind == ek.CAN_EDIT_PROTECTION
    ]

    assert {edge.end.value for edge in protection_edges} == expected
    assert len(protection_edges) == len(expected)
    assert all(edge.start.value == item.node_id for edge in protection_edges)
    assert all(edge_is_traversable(edge) for edge in protection_edges)
    assert all(not edge.properties.composed for edge in protection_edges)
    assert all(not hasattr(edge.properties, "query_composition") for edge in protection_edges)


@pytest.mark.parametrize(
    ("selection", "grant_repositories", "overrides", "expected"),
    [
        ("all", [], {}, {"ENV_ADMIN"}),
        ("selected", ["R_1", "R_2", "R_3"], {}, {"ENV_ADMIN"}),
        ("subset", ["R_1"], {}, {"ENV_ADMIN"}),
        ("selected", ["R_2", "R_3"], {}, set()),
        ("selected", [], {}, set()),
        ("all", [], {"permissions": {"repository": {"administration": "read"}}}, set()),
        ("all", [], {"permissions": {"repository": {"contents": "write"}}}, set()),
        ("all", [], {"token_expired": True}, set()),
        ("all", [], {"expires_at": NOW - timedelta(days=1)}, set()),
        ("all", [], {"token_expires_at": NOW - timedelta(days=1)}, set()),
        ("all", [], {"owner": dict(id=3, node_id="U_3", login="reader", type="User")}, set()),
    ],
)
def test_fine_grained_pat_environment_edits_require_token_and_owner_grants(
    lookup, selection, grant_repositories, overrides, expected
):
    lookup.client.execute("""
        INSERT INTO github.repo_roles
            (id, name, type, permissions, repository_node_id, org_login)
            VALUES (79, 'environment_editor', 'custom', '["admin_repo"]', 'R_1', 'Acme'),
                   (80, 'environment_delegate', 'custom', '[]', 'R_1', 'Acme'),
                   (81, 'protection_editor', 'custom', '["edit_repo_protections"]', 'R_2', 'Acme');
        UPDATE github.repo_roles SET base_role = 'environment_editor' WHERE name = 'environment_delegate';
        INSERT INTO github.repo_role_assignments
            (node_id, assignee_type, repo_node_id, role_name)
            VALUES ('U_4', 'user', 'R_1', 'environment_delegate'),
                   ('U_4', 'user', 'R_2', 'protection_editor'),
                   ('U_4', 'user', 'R_3', 'admin');
        CREATE TABLE github.environments (node_id VARCHAR, repository_node_id VARCHAR);
        INSERT INTO github.environments VALUES
            ('ENV_ADMIN', 'R_1'), ('ENV_PROTECTION_ONLY', 'R_2'), ('ENV_OTHER', 'R_3');
    """)
    for repository_id in grant_repositories:
        insert(
            lookup.client,
            "pat_repo_access",
            dict(pat_id=10, node_id=repository_id, org_login="ACME"),
        )
    settings = {
        "repository_selection": selection,
        "permissions": {"repository": {"administration": "write"}},
        "owner": dict(id=4, node_id="U_4", login="editor", type="User"),
        **overrides,
    }
    item = credential(lookup, **settings)

    edits = [edge for edge in item.edges if edge.kind == ek.CAN_EDIT_ENVIRONMENT]

    assert {edge.end.value for edge in edits} == expected
    assert len(edits) == len(expected)
    assert all(
        edge.start.match_by == edge.end.match_by == "id"
        and edge.start.value == item.node_id
        and edge_is_traversable(edge)
        for edge in edits
    )


@pytest.mark.parametrize(
    ("contents_grant", "owner_role", "expected"),
    [
        ("write", "inherited", {"R_1", "B_PROTECTED"}),
        ("read", "inherited", {"R_1"}),
        (None, "inherited", {"R_1"}),
        ("write", "edit_only", {"R_1"}),
        ("write", "read", set()),
    ],
)
def test_fine_grained_pat_branch_protection_edges_require_contents_write(
    lookup, contents_grant, owner_role, expected
):
    insert(
        lookup.client,
        "repo_roles",
        dict(
            id=79,
            name="edit_only",
            type="custom",
            permissions=["edit_repo_protections"],
            repository_node_id="R_1",
            org_login="Acme",
        ),
    )
    insert(
        lookup.client,
        "repo_role_assignments",
        dict(node_id="U_4", assignee_type="user", repo_node_id="R_1", role_name=owner_role),
    )
    for branch_id, rule in [
        ("B_PROTECTED", {"id": "RULE_1"}),
        ("B_DANGLING", {"id": "MISSING_RULE"}),
        ("B_UNPROTECTED", None),
    ]:
        insert(
            lookup.client,
            "branches",
            dict(id=branch_id, repository_node_id="R_1", branch_protection_rule=rule),
        )
    insert(
        lookup.client,
        "branch_protection_rules",
        dict(id="RULE_1", repository_node_id="R_1"),
    )
    grants = {"administration": "write"}
    if contents_grant is not None:
        grants["contents"] = contents_grant
    item = credential(
        lookup,
        permissions={"repository": grants},
        owner=dict(id=4, node_id="U_4", login="editor", type="User"),
    )

    protection_edges = [
        edge for edge in item.edges if edge.kind == ek.CAN_EDIT_PROTECTION
    ]

    assert {edge.end.value for edge in protection_edges} == expected
    assert len(protection_edges) == len(expected)
    assert all(edge.start.value == item.node_id for edge in protection_edges)
    assert all(edge_is_traversable(edge) for edge in protection_edges)
    assert all(not edge.properties.composed for edge in protection_edges)
    assert all(not hasattr(edge.properties, "query_composition") for edge in protection_edges)


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, {"R_1", "B_1", "R_2", "B_2"}),
        ({"scopes": ["public_repo"]}, {"R_2", "B_2"}),
        ({"scopes": ["public_repo"], "owner_id": 4}, {"R_2"}),
        ({"scopes": ["repo"], "owner_id": 4}, {"R_1", "B_1", "R_2"}),
        ({"scopes": ["security_events"]}, set()),
        ({"owner_id": 3}, set()),
        ({"owner_id": 999}, set()),
        ({"authorized_organizations": ["Other"]}, set()),
        ({"authorized_organizations": [], "enterprise_authorized": True}, set()),
        ({"authorized_organizations": ["Acme", "acME"]}, {"R_1", "B_1", "R_2", "B_2"}),
        ({"credential_state": "revoked"}, set()),
        ({"expires_at": NOW - timedelta(days=1)}, set()),
    ],
)
def test_classic_pat_protection_edits_use_scope_authorization_and_owner_permissions(
    lookup, overrides, expected
):
    lookup.client.execute("""
        INSERT INTO github.repo_roles (id, name, type, permissions, repository_node_id, org_login)
          VALUES (79, 'edit_only', 'custom', '["edit_repo_protections"]', 'R_2', 'Acme');
        INSERT INTO github.repo_role_assignments (node_id, assignee_type, repo_node_id, role_name)
          VALUES ('U_4', 'user', 'R_1', 'inherited'), ('U_4', 'user', 'R_2', 'edit_only');
        INSERT INTO github.branch_protection_rules (id, repository_node_id)
          VALUES ('RULE_1', 'R_1'), ('RULE_2', 'R_2');
        INSERT INTO github.branches (id, repository_node_id, branch_protection_rule)
          VALUES ('B_1', 'R_1', '{"id":"RULE_1"}'), ('B_2', 'R_2', '{"id":"RULE_2"}'),
            ('B_WRONG_REPO', 'R_2', '{"id":"RULE_1"}'), ('B_UNPROTECTED', 'R_2', NULL);
    """)
    settings = {"scopes": ["repo"], "owner_id": 1, **overrides}
    item = credential(lookup, "classic", **settings)

    protection_edges = [
        edge for edge in item.edges if edge.kind == ek.CAN_EDIT_PROTECTION
    ]

    assert {edge.end.value for edge in protection_edges} == expected
    assert len(protection_edges) == len(expected)
    assert all(edge.start.value == item.node_id for edge in protection_edges)
    assert all(edge_is_traversable(edge) for edge in protection_edges)
    assert all(not edge.properties.composed for edge in protection_edges)
    assert all(not hasattr(edge.properties, "query_composition") for edge in protection_edges)


@pytest.mark.parametrize(
    ("visibility", "private", "expected"),
    [
        ("internal", False, set()),
        ("private", False, set()),
        ("public", True, set()),
        (None, None, set()),
        (None, False, {"R_2"}),
    ],
)
def test_classic_public_repo_protection_edge_requires_positive_public_evidence(
    lookup, visibility, private, expected
):
    lookup.client.execute("ALTER TABLE github.repositories ADD COLUMN private BOOLEAN")
    lookup.client.execute(
        "UPDATE github.repositories SET visibility = ?, private = ? WHERE node_id = 'R_2'",
        [visibility, private],
    )
    item = credential(lookup, "classic", scopes=["public_repo"], owner_id=1)

    assert {
        edge.end.value for edge in item.edges if edge.kind == ek.CAN_EDIT_PROTECTION
    } == expected


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, {"ENV_PRIVATE", "ENV_PUBLIC", "ENV_INTERNAL"}),
        ({"scopes": ["public_repo"]}, {"ENV_PUBLIC"}),
        ({"scopes": ["repo", "public_repo"]}, {"ENV_PRIVATE", "ENV_PUBLIC", "ENV_INTERNAL"}),
        ({"scopes": ["security_events"]}, set()),
        ({"owner_id": 3}, set()),
        ({"owner_id": 999}, set()),
        ({"authorized_organizations": ["Other"]}, {"ENV_OTHER"}),
        ({"authorized_organizations": [], "enterprise_authorized": True}, set()),
        ({"authorized_organizations": ["Acme", "ACME"]}, {"ENV_PRIVATE", "ENV_PUBLIC", "ENV_INTERNAL"}),
        ({"credential_state": "revoked"}, set()),
        ({"expires_at": NOW - timedelta(days=1)}, set()),
    ],
)
def test_classic_pat_environment_edits_require_scope_and_owner_authority(
    lookup, overrides, expected
):
    lookup.client.execute("""
        INSERT INTO github.repositories (node_id, database_id, org_login, visibility)
            VALUES ('R_4', 4, 'Acme', 'internal');
        INSERT INTO github.repo_roles
            (id, name, type, permissions, repository_node_id, org_login)
            VALUES (79, 'environment_editor', 'custom', '["admin_repo"]', 'R_2', 'Acme'),
                   (80, 'writer', 'custom', '["write_repo_contents"]', 'R_2', 'Acme'),
                   (1, 'admin', 'default', '[]', 'R_4', 'Acme');
        INSERT INTO github.repo_role_assignments
            (node_id, assignee_type, repo_node_id, role_name)
            VALUES ('U_4', 'user', 'R_1', 'inherited'),
                   ('U_4', 'user', 'R_2', 'environment_editor'),
                   ('U_4', 'user', 'R_3', 'admin'),
                   ('U_4', 'user', 'R_4', 'admin'),
                   ('U_3', 'user', 'R_2', 'writer');
        CREATE TABLE github.environments (node_id VARCHAR, repository_node_id VARCHAR);
        INSERT INTO github.environments VALUES
            ('ENV_PRIVATE', 'R_1'), ('ENV_PUBLIC', 'R_2'), ('ENV_PUBLIC', 'R_2'),
            ('ENV_INTERNAL', 'R_4'), ('ENV_OTHER', 'R_3'), (NULL, 'R_2');
    """)
    item = credential(lookup, "classic", **{"scopes": ["repo"], "owner_id": 4, **overrides})

    edits = [edge for edge in item.edges if edge.kind == ek.CAN_EDIT_ENVIRONMENT]

    assert {edge.end.value for edge in edits} == expected
    assert len(edits) == len(expected)
    assert all(
        edge.start.match_by == edge.end.match_by == "id"
        and edge.start.value == item.node_id
        and edge_is_traversable(edge)
        for edge in edits
    )


def edges(item):
    return [e for e in item.edges if e.kind == ek.CAN_READ_SECRET_SCANNING_ALERT]


def targets(item):
    result = edges(item)
    assert all(edge_is_traversable(e) for e in result)
    assert all(e.properties.composed is True for e in result)
    assert all(not hasattr(e.properties, "query_composition") for e in result)
    assert len(result) == len({(e.start.value, e.end.value) for e in result})
    return {e.end.value for e in result}


def test_role_permissions_distinguish_org_wide_and_scoped_access(lookup):
    access = lookup.secret_scanning_access()
    first = access.alerts[0]
    readers = {r.start.value: r for r in access.role_edges(first)}
    for name in ["owners", "security_manager", "scoped", "org_security"]:
        builtin = name == "owners"
        raw_id = {"security_manager": 3, "scoped": 42, "org_security": 44}.get(name)
        rid = role_node_id(
            "organization", 101, name if builtin else raw_id, builtin=builtin
        )
        assert rid in readers
        expected = (
            "scoped_repository_alert_permission"
            if name == "scoped"
            else "organization_security_products"
        )
        assert readers[rid].properties.reason == expected
    assert role_node_id("repository", 1, 77, builtin=False) in readers
    assert role_node_id("repository", 2, 77, builtin=False) not in readers
    assert not any(
        r.start.value.startswith(
            role_node_id("organization", 102, "owners", builtin=True)
        )
        for r in readers.values()
    )


def test_org_and_repo_permission_contexts_do_not_leak(lookup):
    role = OrgRole(
        id=44,
        name="org_security",
        type="custom",
        permissions=[MANAGE],
        created_at=NOW,
        org_login="Acme",
        org_node_id="O_1",
    )
    role._lookup = lookup
    p = role.as_node.properties
    assert p.permissions_organization == [MANAGE]
    assert p.permissions_repository == []
    assert not list(role._repository_scope_edges)


@pytest.mark.parametrize("kind", ["app", "fine"])
@pytest.mark.parametrize("level", ["read", "write"])
def test_fine_grained_read_and_write_require_repository_grant(lookup, kind, level):
    permissions = {"secret_scanning_alerts": level}
    if kind == "fine":
        permissions = {"repository": permissions}
    expected = {ssa_id(1, 1), ssa_id(2, 1)} if kind == "app" else {ssa_id(1, 1)}
    assert targets(credential(lookup, kind, permissions=permissions)) == expected


@pytest.mark.parametrize("kind", ["app", "fine"])
@pytest.mark.parametrize(
    "permissions", [{}, {"contents": "write"}, {"secret_scanning_alerts": "none"}]
)
def test_unrelated_permissions_do_not_grant_alert_read(lookup, kind, permissions):
    if kind == "fine":
        permissions = {"repository": permissions}
    assert targets(credential(lookup, kind, permissions=permissions)) == set()


@pytest.mark.parametrize("kind", ["app", "fine"])
@pytest.mark.parametrize(
    "installation_reference",
    [30, "GH_AppInstallation_30", app_installation_node_id(30, "Organization", 101)],
)
def test_selected_grants_intersect_owner_and_installation_scope(
    lookup, kind, installation_reference
):
    if kind == "app":
        insert(
            lookup.client,
            "app_installation_repo_access",
            dict(
                installation_node_id=installation_reference,
                repository_database_id=2,
                org_login="acME",
            ),
        )
        expected = {ssa_id(2, 1)}
    else:
        insert(
            lookup.client,
            "pat_repo_access",
            dict(pat_id=10, node_id="R_2", org_login="Acme"),
        )
        expected = set()  # Owner only reads R_1.
    assert (
        targets(credential(lookup, kind, repository_selection="selected")) == expected
    )


@pytest.mark.parametrize("user", ["U_1", "U_2"])
def test_pat_owner_org_privilege_is_still_limited_by_token_selection(lookup, user):
    insert(
        lookup.client,
        "pat_repo_access",
        dict(pat_id=10, node_id="R_2", org_login="Acme"),
    )
    item = credential(
        lookup,
        owner=dict(id=int(user[-1]), node_id=user, login=user, type="User"),
        repository_selection="selected",
    )
    assert targets(item) == {ssa_id(2, 1)}


def test_no_owner_authority_and_wrong_organization(lookup):
    item = credential(
        lookup, owner=dict(id=4, node_id="U_4", login="ordinary", type="User")
    )
    assert targets(item) == set()
    item = credential(lookup, org_login="Other")  # U_3 has no access there.
    assert targets(item) == set()


def test_team_parent_membership_and_role_inheritance(lookup):
    con = lookup.client
    con.execute("DELETE FROM github.repo_role_assignments")
    insert(con, "team_members", dict(id="U_3", team_id="CHILD"))
    insert(con, "teams", dict(id="CHILD", parent_team={"id": "PARENT"}))
    insert(con, "teams", dict(id="PARENT", parent_team={"id": "CHILD"}))
    insert(
        con,
        "repo_role_assignments",
        dict(
            node_id="PARENT",
            assignee_type="team",
            repo_node_id="R_2",
            role_name="inherited",
        ),
    )
    assert targets(credential(lookup)) == {ssa_id(2, 1)}


def test_org_repository_permission_and_inherited_base_are_scoped(lookup):
    con = lookup.client
    insert(
        con,
        "org_role_members",
        dict(node_id="U_3", org_role_name="scoped", org_role_id=42, org_login="Acme"),
    )
    con.execute("DELETE FROM github.repo_role_assignments")
    assert targets(credential(lookup)) == {ssa_id(1, 1), ssa_id(2, 1)}


@pytest.mark.parametrize(
    "overrides",
    [
        {"token_expired": True},
        {"expires_at": NOW - timedelta(days=1)},
        {"token_expires_at": (NOW - timedelta(days=1)).replace(tzinfo=None)},
    ],
)
def test_expired_fine_tokens_have_no_edges(lookup, overrides):
    assert targets(credential(lookup, **overrides)) == set()


@pytest.mark.parametrize(
    "overrides",
    [
        {"suspended_at": NOW},
        {"target_type": "Enterprise", "enterprise_node_id": "E_1"},
        {"repository_selection": "none"},
        {"org_login": "missing"},
    ],
)
def test_suspended_enterprise_and_unscoped_apps_have_no_edges(lookup, overrides):
    assert targets(credential(lookup, "app", **overrides)) == set()


@pytest.mark.parametrize("scope", ["repo", "security_events"])
def test_classic_scopes_intersect_owner_authority(lookup, scope):
    assert targets(credential(lookup, "classic", scopes=[scope])) == {ssa_id(1, 1)}


def test_public_repo_does_not_grant_private_alerts(lookup):
    assert targets(
        credential(lookup, "classic", owner_id=1, scopes=["public_repo"])
    ) == {ssa_id(2, 1)}


@pytest.mark.parametrize(
    "overrides",
    [
        {"credential_state": "revoked"},
        {"credential_state": None},
        {"expires_at": NOW - timedelta(days=1)},
        {"scopes": ["admin:org"]},
        {"owner_id": 999},
        {"authorized_organizations": []},
    ],
)
def test_classic_missing_grants_owner_or_authorization(lookup, overrides):
    assert targets(credential(lookup, "classic", **overrides)) == set()


@pytest.mark.parametrize("owner", [1, 2])
def test_enterprise_classic_route_filters_to_org_owners_and_security_managers(
    lookup, owner
):
    item = credential(
        lookup,
        "classic",
        owner_id=owner,
        enterprise_authorized=True,
        authorized_organizations=[],
    )
    assert targets(item) == {ssa_id(1, 1), ssa_id(2, 1)}
    assert {e.properties.reason for e in edges(item)} == {
        "enterprise_filtered_classic_access"
    }


@pytest.mark.parametrize(
    "overrides",
    [
        {"owner_id": 3},
        {"enterprise_node_id": "E_other"},
        {"enterprise_authorized": False},
        {"scopes": ["public_repo"]},
    ],
)
def test_enterprise_membership_alone_and_public_scope_are_insufficient(
    lookup, overrides
):
    data = dict(owner_id=1, enterprise_authorized=True, authorized_organizations=[])
    assert targets(credential(lookup, "classic", **{**data, **overrides})) == set()


def test_enterprise_access_requires_collected_membership(lookup):
    lookup.client.execute("DELETE FROM github.enterprise_users")
    assert (
        targets(
            credential(
                lookup,
                "classic",
                owner_id=1,
                enterprise_authorized=True,
                authorized_organizations=[],
            )
        )
        == set()
    )


def test_known_personal_repository_owner_enterprise_route(lookup):
    insert(
        lookup.client,
        "secret_scanning_alerts",
        alert_row("R_9", "enterprise", True, "U_3", "User"),
    )
    assert targets(
        credential(
            lookup, "classic", enterprise_authorized=True, authorized_organizations=[]
        )
    ) == {ssa_id(9, 1)}


def test_pending_requests_have_no_alert_capabilities(lookup):
    data = credential(lookup).model_dump()
    data["owner"]["site_admin"] = False
    item = PersonalAccessTokenRequest.model_validate(data)
    item._lookup = lookup
    assert targets(item) == set()


def test_duplicate_alert_rows_do_not_duplicate_credential_edges(lookup):
    insert(lookup.client, "secret_scanning_alerts", alert_row())
    assert targets(credential(lookup, "app")) == {ssa_id(1, 1), ssa_id(2, 1)}


def test_alert_metadata_projection_does_not_load_values(lookup):
    rows = lookup.secret_scanning_access().rows("secret_scanning_alerts")
    assert all("secret" not in r for r in rows)


def test_secret_scanning_alert_asset_uses_new_property_evaluator(lookup):
    item = SecretScanningAlert.model_validate(alert_row())
    item._lookup = lookup
    assert not any(name.startswith("query_") for name in vars(item.as_node.properties))
    result = edges(item)
    assert result
    assert all(not hasattr(e.properties, "query_composition") for e in result)
    assert all(e.properties.composed for e in result)


def test_custom_security_manager_name_does_not_grant_baseline(lookup):
    role = OrgRole(
        id=999,
        name="security_manager",
        type="custom",
        source="Organization",
        permissions=[],
        created_at=NOW,
        org_node_id="O_1",
        org_login="Acme",
    )
    role._lookup = lookup
    assert role.as_node.properties.permissions_organization == []
    assert role.as_node.properties.permissions_repository == []


def test_inconsistent_alert_ownership_does_not_cross_organizations(lookup):
    access = lookup.secret_scanning_access()
    wrong = access.alert_target(
        1, alert_row("R_3", "Other", True, "O_1")["repository"], "Acme"
    )
    assert wrong is None
    assert list(access.role_edges(wrong)) == []


def test_public_only_scope_respects_known_private_repository(lookup):
    lookup.client.execute(
        "UPDATE github.secret_scanning_alerts SET repository = json_merge_patch(repository, '{\"private\":false}') WHERE org_login = 'Acme'"
    )
    assert targets(
        credential(lookup, "classic", owner_id=1, scopes=["public_repo"])
    ) == {ssa_id(2, 1)}


def test_missing_numeric_parent_ids_do_not_fabricate_role_ids(lookup):
    lookup.client.execute(
        "UPDATE github.organizations SET database_id = NULL WHERE node_id = 'O_1'"
    )
    access = lookup.secret_scanning_access()
    result = list(access.role_edges(access.alerts[0]))
    assert result  # Repository roles retain their own valid parent IDs.
    assert all(e.start.value.startswith("GH_RR_") for e in result)


def test_legacy_no_alert_inventory_has_no_credential_edges(lookup):
    lookup.client.execute("DROP TABLE github.secret_scanning_alerts")
    assert targets(credential(lookup, "app")) == set()


def test_repository_security_management_does_not_grant_org_wide_alert_access(lookup):
    insert(
        lookup.client,
        "repo_roles",
        dict(
            id=88,
            name="security_only",
            type="custom",
            permissions=[MANAGE],
            repository_node_id="R_1",
            org_login="Acme",
        ),
    )
    access = lookup.secret_scanning_access()
    role = next(r for r in access.roles if r.row["name"] == "security_only")
    assert MANAGE in role.properties["permissions_repository"]
    assert access.direct_access(role, access.alerts[0]) is None
    assert access.direct_access(role, access.alerts[1]) is None


def test_same_named_custom_repository_role_cannot_supply_builtin_read_authority(lookup):
    lookup.client.execute("DELETE FROM github.repo_role_assignments")
    insert(
        lookup.client,
        "repo_roles",
        dict(
            id=99,
            name="read",
            type="custom",
            permissions=[VIEW],
            repository_node_id="R_1",
            org_login="Acme",
        ),
    )
    insert(
        lookup.client,
        "repo_role_assignments",
        dict(node_id="U_3", assignee_type="user", repo_node_id="R_1", role_name="read"),
    )
    assert targets(credential(lookup)) == set()


def test_schema_keeps_scanning_capability_visible_for_all_credential_types():
    schema = json.loads(
        (Path(__file__).parents[1] / "extension/schema.json").read_text()
    )
    nodes = {n["name"]: n for n in schema["node_kinds"]}
    for kind in [
        "GH_AppInstallation",
        "GH_PersonalAccessToken",
        "GH_ClassicPersonalAccessToken",
    ]:
        assert (
            ek.CAN_READ_SECRET_SCANNING_ALERT
            in nodes[kind]["info"]["outbound_traversable_relationships"]["markdown"][
                "content"
            ]
        )
    edge = next(
        r
        for r in schema["relationship_kinds"]
        if r["name"] == ek.CAN_READ_SECRET_SCANNING_ALERT
    )
    assert edge["is_traversable"] is True
    panel = edge["info"]["supporting_access"]
    assert panel["title"] == "Composition"
    query = panel["markdown"]["content"]
    assert ".Properties.reason" in query
    assert ".Source.Properties.node_id" in query
    assert ".Target.Properties.node_id" in query
    assert ek.CAN_READ_SECRET_SCANNING_ALERT not in query
    assert "query_composition" not in query
    assert "OPTIONAL MATCH repository_path=" in query
    assert "'public_repo' IN source.scopes AND alert.repository_private = false" in query


@pytest.mark.parametrize(
    "kind,reason",
    [
        ("app", "installation_repository_grant"),
        ("fine", "token_and_owner_repository_authority"),
        ("classic", "classic_scope_and_owner_authority"),
    ],
)
def test_credential_alert_edges_export_reason_without_query(lookup, kind, reason):
    edge = next(e for e in edges(credential(lookup, kind)) if e.end.value == ssa_id(1, 1))
    assert edge.properties.reason == reason
    assert not hasattr(edge.properties, "query_composition")


def test_org_alert_without_repository_identity_is_skipped(lookup):
    row = alert_row()
    row["repository"] = None
    insert(lookup.client, "secret_scanning_alerts", row)
    item = SecretScanningAlert.model_validate(row)
    item._lookup = lookup
    assert item.as_node is None
    assert list(item.edges) == []
    assert targets(credential(lookup, "classic", owner_id=1)) == {
        ssa_id(1, 1),
        ssa_id(2, 1),
    }


def test_selected_installation_grant_cannot_claim_a_different_target(lookup):
    insert(
        lookup.client,
        "app_installation_repo_access",
        dict(
            installation_node_id=app_installation_node_id(30, "Organization", 102),
            repository_database_id=2,
            org_login="Acme",
        ),
    )
    assert targets(credential(lookup, "app", repository_selection="selected")) == set()


@pytest.mark.parametrize("scope", ["repo", "security_events"])
def test_classic_org_grant_survives_uncollected_repository(lookup, scope):
    lookup.client.execute("DELETE FROM github.repositories WHERE node_id = 'R_1'")
    item = credential(lookup, "classic", owner_id=1, scopes=[scope])
    edge = next(e for e in edges(item) if e.end.value == ssa_id(1, 1))
    assert edge.properties.reason == "classic_scope_and_owner_authority"


def test_public_only_classic_scope_still_needs_positive_public_evidence(lookup):
    lookup.client.execute("DELETE FROM github.repositories")
    lookup.client.execute(
        "UPDATE github.secret_scanning_alerts SET repository = json_merge_patch(repository, '{\"private\":null}')"
    )
    assert (
        targets(credential(lookup, "classic", owner_id=1, scopes=["public_repo"]))
        == set()
    )


@pytest.mark.parametrize(
    "flags",
    [
        (False, True),
        (True, False),
        (False, False),
        (True, True),
        (None, None),
        (False, None),
        (None, False),
    ],
)
def test_conflicting_duplicate_visibility_is_private_in_any_order(lookup, flags):
    lookup.client.execute("DELETE FROM github.secret_scanning_alerts")
    lookup.client.execute("DELETE FROM github.repositories")
    for flag in flags:
        insert(lookup.client, "secret_scanning_alerts", alert_row("R_2", private=flag))
    access = lookup.secret_scanning_access()
    (target,) = access.alerts
    expected = flags[0] if flags[0] == flags[1] else True
    assert target.private is expected
    public_targets = targets(
        credential(lookup, "classic", owner_id=1, scopes=["public_repo"])
    )
    assert public_targets == ({ssa_id(2, 1)} if expected is False else set())
    # Broad scopes still work for the same org-wide owner authority.
    assert targets(
        credential(lookup, "classic", owner_id=1, scopes=["security_events"])
    ) == {ssa_id(2, 1)}


@pytest.mark.parametrize("kind", ["fine", "classic"])
@pytest.mark.parametrize("canonical_assignment", [True, False])
def test_pat_owner_native_enterprise_team_grants_only_assigned_repositories(
    lookup, kind, canonical_assignment
):
    lookup.client.execute("DELETE FROM github.repo_role_assignments")
    lookup.client.execute(
        "ALTER TABLE github.repo_role_assignments ADD COLUMN enterprise_node_id VARCHAR"
    )
    lookup.client.execute(
        "ALTER TABLE github.repo_role_assignments ADD COLUMN enterprise_team_id BIGINT"
    )
    for enterprise, native in [("E_1", "ET_NATIVE_1"), ("E_2", "ET_NATIVE_2")]:
        insert(
            lookup.client,
            "enterprise_teams",
            dict(id=7, enterprise_node_id=enterprise, native_node_id=native),
        )
    insert(
        lookup.client,
        "enterprise_team_members",
        dict(node_id="U_3", team_id=7, enterprise_node_id="E_1"),
    )
    # Same numeric team ID in a different enterprise must not count as membership.
    for repo, enterprise in [("R_1", "E_1"), ("R_2", "E_2"), ("R_3", "E_2")]:
        row = dict(
            node_id="ET_NATIVE_1" if enterprise == "E_1" else "ET_NATIVE_2",
            assignee_type="team",
            repo_node_id=repo,
            role_name="reader",
        )
        if not canonical_assignment:
            row.update(
                node_id="OLD_TEAM_REFERENCE",
                enterprise_node_id=enterprise,
                enterprise_team_id=7,
            )
        insert(lookup.client, "repo_role_assignments", row)
    assert targets(credential(lookup, kind)) == {ssa_id(1, 1)}
    lookup.client.execute("DELETE FROM github.enterprise_team_members")
    lookup.secret_scanning_access.cache_clear()
    assert targets(credential(lookup, kind)) == set()


def test_fine_token_eligibility_checks_both_expirations(lookup):
    later = NOW + timedelta(days=2)
    expired = (NOW - timedelta(days=1)).replace(tzinfo=None)
    for expirations in (
        {"expires_at": later, "token_expires_at": expired},
        {"expires_at": expired, "token_expires_at": later},
    ):
        assert targets(credential(lookup, "fine", **expirations)) == set()


def test_public_only_grant_uses_alert_visibility_without_repository_node(lookup):
    lookup.client.execute("DELETE FROM github.repositories WHERE node_id = 'R_2'")
    row = alert_row("R_2", private=False)
    alert = SecretScanningAlert.model_validate(row)
    alert._lookup = lookup
    assert alert.as_node.properties.repository_private is False
    (edge,) = edges(credential(lookup, "classic", owner_id=1, scopes=["public_repo"]))
    assert edge.end.value == alert.node_id
    assert edge.properties.reason == "classic_scope_and_owner_authority"


@pytest.mark.parametrize("flags", [(False, True), (True, False)])
def test_alert_export_uses_reconciled_private_flag_for_each_copy(lookup, flags):
    lookup.client.execute("DELETE FROM github.secret_scanning_alerts")
    rows = [alert_row("R_2", private=flag) for flag in flags]
    for row in rows:
        insert(lookup.client, "secret_scanning_alerts", row)
    for row in rows:
        alert = SecretScanningAlert.model_validate(row)
        alert._lookup = lookup
        assert alert.as_node.properties.repository_private is True
    assert (
        targets(credential(lookup, "classic", owner_id=1, scopes=["public_repo"]))
        == set()
    )


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "owners",
    [
        (("O_1", "Organization", "Acme"), ("O_2", "Organization", "Other")),
        (("O_1", "Organization", "Acme"), ("U_3", "User", "enterprise")),
        (("U_3", "User", "enterprise"), ("U_4", "User", "enterprise")),
    ],
)
def test_conflicting_alert_ownership_never_depends_on_record_order(
    lookup, reverse, owners
):
    lookup.client.execute("DELETE FROM github.repositories WHERE node_id='R_1'")
    lookup.client.execute("DELETE FROM github.secret_scanning_alerts")
    rows = [alert_row("R_1", org, True, owner, typ) for owner, typ, org in owners]
    if reverse:
        rows.reverse()
    # The third copy must not restore a previously disputed authority scope.
    for row in [*rows, rows[0]]:
        insert(lookup.client, "secret_scanning_alerts", row)
    assert lookup.secret_scanning_access().alerts == []
    assert targets(credential(lookup, "classic", owner_id=1)) == set()
    assert (
        targets(
            credential(
                lookup,
                "classic",
                enterprise_authorized=True,
                authorized_organizations=[],
            )
        )
        == set()
    )
    for row in rows:
        alert = SecretScanningAlert.model_validate(row)
        alert._lookup = lookup
        assert alert.as_node is None
        assert list(alert.edges) == []


@pytest.mark.parametrize("reverse", [False, True])
def test_known_repository_resolves_conflicting_alert_owner(lookup, reverse):
    lookup.client.execute("DELETE FROM github.secret_scanning_alerts")
    valid = alert_row("R_1", "Acme", True, "O_1")
    invalid = alert_row("R_1", "Other", True, "O_2")
    for row in [invalid, valid] if reverse else [valid, invalid]:
        insert(lookup.client, "secret_scanning_alerts", row)
    (target,) = lookup.secret_scanning_access().alerts
    assert target.org_id == "O_1"
    assert targets(credential(lookup, "classic", owner_id=1)) == {ssa_id(1, 1)}
    alert = SecretScanningAlert.model_validate(invalid)
    alert._lookup = lookup
    assert alert.as_node is None
    assert list(alert.edges) == []


@pytest.mark.parametrize(
    "flags",
    [
        (False, True),
        (True, False),
        (False, False),
        (True, True),
        (False, None),
        (None, False),
    ],
)
def test_missing_repository_visibility_is_shared_across_distinct_alerts(lookup, flags):
    lookup.client.execute("DELETE FROM github.repositories WHERE node_id = 'R_2'")
    lookup.client.execute("DELETE FROM github.secret_scanning_alerts")
    rows = []
    for number, flag in enumerate(flags, start=1):
        row = alert_row("R_2", private=flag)
        row["number"] = number
        # The database ID, rather than the opaque node ID, defines the grouping.
        if number == 2:
            row["repository"]["node_id"] = "R_2_ALTERNATE_ENCODING"
        insert(lookup.client, "secret_scanning_alerts", row)
        rows.append(row)
    # Another public repository must not be affected by this repository's conflict.
    unrelated = alert_row("R_9", private=False)
    insert(lookup.client, "secret_scanning_alerts", unrelated)
    expected = flags[0] if flags[0] == flags[1] else True
    access = lookup.secret_scanning_access()
    assert all(t.private is expected for t in access.alerts if t.repo_database_id == 2)
    assert targets(
        credential(lookup, "classic", owner_id=1, scopes=["public_repo"])
    ) == (
        {ssa_id(9, 1), ssa_id(2, 1), ssa_id(2, 2)}
        if expected is False
        else {ssa_id(9, 1)}
    )
    assert targets(
        credential(lookup, "classic", owner_id=1, scopes=["security_events"])
    ) == {ssa_id(9, 1), ssa_id(2, 1), ssa_id(2, 2)}
    for row in rows:
        if row["repository"]["private"] is None:
            continue  # The raw lookup can retain missing visibility from old collections.
        alert = SecretScanningAlert.model_validate(row)
        alert._lookup = lookup
        assert alert.as_node.properties.repository_private is expected
