"""One capability from role properties, installation grants, and bounded PATs."""

from graph_schema_helpers import edge_is_traversable

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest

from openhound_github.kinds import edges as ek
from openhound_github.kinds import nodes as nk
from openhound_github.lookup import GithubLookup
from openhound_github.models.app_installation import AppInstallation
from openhound_github.models.classic_personal_access_token import (
    ClassicPersonalAccessToken,
)
from openhound_github.models.org_role import OrgRole
from openhound_github.models.organization_role_management import ROLE_PERMISSION
from openhound_github.models.personal_access_token import PersonalAccessToken
from openhound_github.models.personal_access_token_request import (
    PersonalAccessTokenRequest,
)
from openhound_github.transforms import (
    ensure_app_installation_input_tables,
    ensure_optional_input_tables,
)


NOW = datetime.now(timezone.utc)


@pytest.fixture
def lookup():
    with duckdb.connect(":memory:") as con:
        con.execute("CREATE SCHEMA github")
        con.execute(
            "CREATE TABLE github.organizations (node_id VARCHAR, login VARCHAR, database_id BIGINT)"
        )
        con.execute(
            "INSERT INTO github.organizations VALUES ('O_1', 'Acme', 1), ('O_2', 'Other', 2)"
        )
        ensure_optional_input_tables(con)
        ensure_app_installation_input_tables(con)
        con.execute(
            "ALTER TABLE github.enterprise_users ADD COLUMN IF NOT EXISTS database_id BIGINT"
        )
        con.execute(
            "INSERT INTO github.enterprise_users (id, database_id) VALUES ('U_1', 101)"
        )
        con.execute(
            "INSERT INTO github.enterprise_organizations (id, login, enterprise_node_id) VALUES ('O_1', 'Acme', 'E_1'), ('O_2', 'Other', 'E_1')"
        )
        con.execute("ALTER TABLE github.org_role_members ADD COLUMN org_role_id BIGINT")
        con.execute("ALTER TABLE github.org_role_members ADD COLUMN assignment VARCHAR")
        con.execute("ALTER TABLE github.org_role_teams ADD COLUMN org_role_id BIGINT")
        con.execute("ALTER TABLE github.org_roles ADD COLUMN source VARCHAR")
        for org, login in [("O_1", "Acme"), ("O_2", "Other")]:
            con.executemany(
                "INSERT INTO github.org_roles (id, name, type, base_role, permissions, org_node_id, org_login) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (1, "owners", "default", "admin", "[]", org, login),
                    (2, "members", "default", "read", "[]", org, login),
                    (
                        42,
                        "manager",
                        "custom",
                        None,
                        json.dumps([ROLE_PERMISSION]),
                        org,
                        login,
                    ),
                ],
            )
        yield GithubLookup(con)


def assign(lookup, org="Acme", *, role_id=42, assignment="direct"):
    lookup.client.execute(
        "INSERT INTO github.org_role_members (node_id, org_role_name, org_login, org_role_id, assignment) VALUES ('U_1', 'manager', ?, ?, ?)",
        [org, role_id, assignment],
    )


def asset(kind, lookup, **overrides):
    data = {
        "role": dict(
            id=42,
            name="manager",
            type="custom",
            permissions=[ROLE_PERMISSION],
            created_at=NOW,
            org_node_id="O_1",
            org_login="Acme",
        ),
        "installation": dict(
            id=11,
            app_id=22,
            target_type="Organization",
            permissions={"organization_custom_org_roles": "write"},
            created_at=NOW,
            org_login="Acme",
        ),
        "fine_grained": dict(
            id=33,
            token_id=44,
            token_name="test",
            token_expired=False,
            org_login="Acme",
            permissions={"organization": {"organization_custom_org_roles": "write"}},
            owner={"id": 101, "node_id": "U_1", "login": "alice", "type": "User"},
        ),
        "classic": dict(
            credential_id=55,
            owner_id=101,
            scopes=["admin:org"],
            credential_state="active",
            authorized_organizations=["Acme"],
            enterprise_node_id="E_1",
            enterprise_name="enterprise",
        ),
    }[kind]
    cls = {
        "role": OrgRole,
        "installation": AppInstallation,
        "fine_grained": PersonalAccessToken,
        "classic": ClassicPersonalAccessToken,
    }[kind]
    item = cls.model_validate({**data, **overrides})
    item._lookup = lookup
    return item


def capability_edges(item):
    edges = [
        edge
        for edge in item.edges
        if edge.kind == ek.WRITE_ORGANIZATION_CUSTOM_ORG_ROLE
    ]
    assert all(edge_is_traversable(e) is True for e in edges)
    assert all(e.start.value == item.node_id for e in edges)
    return edges


@pytest.mark.parametrize("kind", ["role", "installation", "fine_grained", "classic"])
def test_equivalent_grants_emit_one_capability_without_supporting_edges(lookup, kind):
    assign(lookup)
    # No graph edge table is created. Capability generation reads raw inventory
    # projected through the same permission helpers used for node properties.
    item = asset(kind, lookup)
    assert [e.end.value for e in capability_edges(item)] == ["O_1"]


@pytest.mark.parametrize("kind", ["fine_grained", "classic"])
@pytest.mark.parametrize(
    "case", ["no_assignment", "wrong_org", "indirect_only", "wrong_role_id"]
)
def test_token_grants_require_matching_owner_authority(lookup, kind, case):
    if case == "wrong_org":
        assign(lookup, org="Other")
    elif case == "indirect_only":
        assign(lookup, assignment="indirect")
    elif case == "wrong_role_id":
        assign(lookup, role_id=999)
    assert capability_edges(asset(kind, lookup)) == []


@pytest.mark.parametrize("kind", ["fine_grained", "classic"])
def test_team_and_parent_team_assignments_confer_owner_authority(lookup, kind):
    con = lookup.client
    con.execute("INSERT INTO github.team_members (team_id, id) VALUES ('CHILD', 'U_1')")
    con.execute(
        "INSERT INTO github.teams (id, parent_team) VALUES ('CHILD', '{\"id\":\"PARENT\"}'), ('PARENT', '{\"id\":\"CHILD\"}')"
    )
    con.execute(
        "INSERT INTO github.org_role_teams (node_id, org_role_name, org_login, org_role_id) VALUES ('PARENT', 'manager', 'acME', 42)"
    )
    assert len(capability_edges(asset(kind, lookup))) == 1


def test_organization_permission_resolves_users_teams_and_roles_within_their_scope(
    lookup,
    monkeypatch,
):
    assign(lookup, role_id=None)
    lookup.client.execute(
        """INSERT INTO github.teams (id, parent_team)
        VALUES ('CHILD', '{"id":"PARENT"}')"""
    )
    lookup.client.execute(
        """INSERT INTO github.org_role_teams
        (node_id, org_role_name, org_login, org_role_id)
        VALUES ('PARENT', 'manager', 'Acme', 42)"""
    )
    role = asset("role", lookup)
    access = lookup.repository_role_access()
    rows = access.rows

    def organization_only_rows(table):
        assert table not in {"repositories", "repo_roles", "repo_role_assignments"}
        return rows(table)

    monkeypatch.setattr(access, "rows", organization_only_rows)
    has_permission = access.has_organization_permission

    for principal in (
        (nk.USER, "U_1"),
        (nk.TEAM, "CHILD"),
        (nk.ORG_ROLE, role.node_id),
    ):
        assert has_permission(principal, ROLE_PERMISSION, "O_1")
        assert not has_permission(principal, ROLE_PERMISSION, "O_2")
    assert not has_permission((nk.REPO_ROLE, role.node_id), ROLE_PERMISSION, "O_1")


def test_repository_base_role_does_not_grant_organization_authority(lookup):
    lookup.client.execute("""
        ALTER TABLE github.repo_roles ADD COLUMN type VARCHAR;
        ALTER TABLE github.repo_roles ADD COLUMN org_login VARCHAR;
        INSERT INTO github.repositories (node_id, database_id, org_login)
        VALUES ('R_1', 101, 'Acme');
        INSERT INTO github.repo_roles (id, name, repository_node_id, permissions, type, org_login)
        VALUES (1, 'admin', 'R_1', '[]', 'default', 'Acme');
        INSERT INTO github.users (id, login, role, org_login)
        VALUES ('U_1', 'alice', 'ADMIN', 'Acme');
    """)
    principal = (nk.USER, "U_1")
    access = lookup.repository_role_access()

    assert access.has_repository_permission(principal, "edit_repo_protections", "R_1")
    assert not access.has_organization_permission(principal, "edit_repo_protections", "O_1")
    assert not access.has_organization_permission(principal, ROLE_PERMISSION, "O_1")
    assert capability_edges(asset("fine_grained", lookup)) == []
    assert capability_edges(asset("classic", lookup)) == []


@pytest.mark.parametrize("kind", ["role", "installation", "fine_grained", "classic"])
def test_read_only_grants_do_not_emit_management_edges(lookup, kind):
    assign(lookup)
    overrides = {
        "role": {"permissions": ["read_organization_custom_org_role"]},
        "installation": {"permissions": {"organization_custom_org_roles": "read"}},
        "fine_grained": {
            "permissions": {"organization": {"organization_custom_org_roles": "read"}}
        },
        "classic": {"scopes": ["read:org"]},
    }[kind]
    assert capability_edges(asset(kind, lookup, **overrides)) == []


@pytest.mark.parametrize("state", [None, "expired", "revoked", "deleted"])
def test_inactive_classic_tokens_have_no_capability(lookup, state):
    assign(lookup)
    assert capability_edges(asset("classic", lookup, credential_state=state)) == []


@pytest.mark.parametrize("kind", ["fine_grained", "classic"])
@pytest.mark.parametrize("aware", [True, False])
def test_expired_dates_override_token_flags(lookup, kind, aware):
    assign(lookup)
    expiration = NOW - timedelta(days=1)
    if not aware:
        expiration = expiration.replace(tzinfo=None)
    assert capability_edges(asset(kind, lookup, expires_at=expiration)) == []


def test_expired_fine_grained_flags_and_secondary_expiration(lookup):
    assign(lookup)
    assert capability_edges(asset("fine_grained", lookup, token_expired=True)) == []
    assert (
        capability_edges(
            asset("fine_grained", lookup, token_expires_at=NOW - timedelta(days=1))
        )
        == []
    )


@pytest.mark.parametrize(
    "expiration_fields",
    [(), ("expires_at",), ("token_expires_at",), ("expires_at", "token_expires_at")],
)
def test_fine_grained_pat_exports_unexpired_bounds(lookup, expiration_fields):
    assign(lookup)
    expiration_bounds = {
        "expires_at": NOW + timedelta(days=1),
        "token_expires_at": NOW + timedelta(days=2),
    }
    item = asset(
        "fine_grained",
        lookup,
        **{
            field: expiration_bounds[field].replace(tzinfo=None)
            for field in expiration_fields
        },
    )

    properties = item.as_node.model_dump()["properties"]
    for field, expiration in expiration_bounds.items():
        if field in expiration_fields:
            assert properties[field].isoformat() == expiration.isoformat()
        else:
            assert properties[field] is None
    assert capability_edges(item)


@pytest.mark.parametrize(
    "overrides",
    [
        {"suspended_at": NOW},
        {"target_type": "Enterprise", "enterprise_node_id": "E_1"},
        {"org_login": "unknown"},
    ],
)
def test_installation_state_and_target_bound_capability(lookup, overrides):
    assert capability_edges(asset("installation", lookup, **overrides)) == []


def test_classic_authorizations_are_required_and_deduplicated(lookup):
    assign(lookup)
    assert (
        capability_edges(
            asset(
                "classic",
                lookup,
                authorized_organizations=[],
                enterprise_authorized=True,
            )
        )
        == []
    )
    item = asset("classic", lookup, authorized_organizations=["Acme", "acME", "Other"])
    assert [e.end.value for e in capability_edges(item)] == ["O_1"]


def test_property_classification_controls_role_and_owner_authority(lookup):
    assign(lookup)
    # A catalog conflict prevents this raw permission from being classified as
    # an organization grant. Both the role and its owner's PAT must lose it.
    for table in [
        "organization_fine_grained_permissions",
        "repository_fine_grained_permissions",
    ]:
        lookup.client.execute(
            f"INSERT INTO github.{table} VALUES ('Acme', ?, true)",
            [json.dumps([{"name": ROLE_PERMISSION}])],
        )
    role = asset("role", lookup)
    assert ROLE_PERMISSION not in role.as_node.properties.permissions_organization
    assert capability_edges(role) == []
    assert capability_edges(asset("fine_grained", lookup)) == []


@pytest.mark.parametrize("kind", ["role", "fine_grained", "classic"])
def test_collected_owner_baseline_uses_properties_not_name_shortcut(lookup, kind):
    lookup.client.execute(
        "INSERT INTO github.users (id, login, role, org_login) VALUES ('U_1', 'alice', 'ADMIN', 'acME')"
    )
    # Without a collected baseline, a built-in role name supplies no grant.
    item = (
        asset("role", lookup, id=1, name="owners", type="default", permissions=[])
        if kind == "role"
        else asset(kind, lookup)
    )
    assert capability_edges(item) == []
    lookup.client.execute(
        "INSERT INTO github.organization_fine_grained_permissions VALUES ('Acme', ?, true)",
        [json.dumps([{"name": ROLE_PERMISSION}])],
    )
    lookup.role_permission_catalog.cache_clear()
    lookup.repository_role_access.cache_clear()
    assert len(capability_edges(item)) == 1


def test_pending_request_has_no_management_capability(lookup):
    assign(lookup)
    token = asset("fine_grained", lookup)
    data = token.model_dump()
    data["owner"]["site_admin"] = False
    request = PersonalAccessTokenRequest.model_validate(data)
    request._lookup = lookup
    assert capability_edges(request) == []


def test_missing_owner_is_not_authority(lookup):
    assign(lookup)
    assert capability_edges(asset("classic", lookup, owner_id=999)) == []
    item = asset("fine_grained", lookup)
    item.owner.node_id = ""
    assert capability_edges(item) == []


def test_schema_panels_include_new_source_kinds():
    schema = json.loads(
        (Path(__file__).parents[1] / "extension/schema.json").read_text()
    )
    nodes = {n["name"]: n for n in schema["node_kinds"]}
    for kind in [
        "GH_OrgRole",
        "GH_AppInstallation",
        "GH_PersonalAccessToken",
        "GH_ClassicPersonalAccessToken",
    ]:
        assert (
            ek.WRITE_ORGANIZATION_CUSTOM_ORG_ROLE
            in nodes[kind]["info"]["outbound_traversable_relationships"]["markdown"][
                "content"
            ]
        )
    inbound = nodes["GH_Organization"]["info"]["inbound_traversable_relationships"][
        "markdown"
    ]["content"]
    assert "(:GH_OrgRole)-[:GH_WriteOrganizationCustomOrgRole]" not in inbound
    expiration_check = (
        "source.token_expired = false AND "
        "(source.token_expires_at IS NULL OR datetime() < datetime(source.token_expires_at)) AND "
        "(source.expires_at IS NULL OR datetime() < datetime(source.expires_at))"
    )
    relationships = {edge["name"]: edge for edge in schema["relationship_kinds"]}
    for kind in (
        ek.WRITE_ORGANIZATION_CUSTOM_ORG_ROLE,
        ek.CAN_READ_SECRET_SCANNING_ALERT,
    ):
        panel = relationships[kind]["info"]["supporting_access"]
        assert expiration_check in panel["markdown"]["content"]
