"""Enterprise owners can change their own affiliation in contained organizations."""

from graph_schema_helpers import edge_is_traversable

import json
from pathlib import Path

import duckdb
import pytest

from openhound_github.kinds import edges as ek
from openhound_github.lookup import GithubLookup
from openhound_github.models.enterprise_role import EnterpriseRole
from openhound_github.models.enterprise_role_user import EnterpriseRoleUser
from openhound_github.role_ids import role_node_id


@pytest.fixture
def lookup():
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA inventory")
    connection.execute(
        "CREATE TABLE inventory.enterprise (id VARCHAR, database_id BIGINT)"
    )
    connection.execute("INSERT INTO inventory.enterprise VALUES ('E_1', 100)")
    connection.execute(
        "CREATE TABLE inventory.organizations (node_id VARCHAR, database_id BIGINT)"
    )
    connection.execute(
        "INSERT INTO inventory.organizations VALUES "
        "('O_1', 1), ('O_2', 2), ('O_other', 3), ('O_partial', 4), "
        "('O_custom', 5), ('O_no_database_id', NULL)"
    )
    connection.execute(
        "CREATE TABLE inventory.enterprise_organizations (id VARCHAR, enterprise_node_id VARCHAR)"
    )
    connection.execute(
        "INSERT INTO inventory.enterprise_organizations VALUES "
        "('O_1', 'E_1'), ('O_2', 'E_1'), ('O_other', 'E_2'), "
        "('O_stub', 'E_1'), ('O_partial', 'E_1'), ('O_custom', 'E_1'), "
        "('O_no_database_id', 'E_1')"
    )
    connection.execute(
        "CREATE TABLE inventory.org_roles (org_node_id VARCHAR, id BIGINT, name VARCHAR, type VARCHAR)"
    )
    connection.execute(
        "INSERT INTO inventory.org_roles VALUES "
        "('O_1', 1, 'owners', 'default'), ('O_1', 2, 'members', 'default'), "
        "('O_2', 1, 'owners', 'default'), ('O_2', 2, 'members', 'default'), "
        "('O_other', 1, 'owners', 'default'), "
        "('O_other', 2, 'members', 'default'), "
        "('O_partial', 1, 'owners', 'default'), "
        "('O_custom', 42, 'owners', 'custom'), "
        "('O_custom', 43, 'members', 'custom'), "
        "('O_1', 44, 'app_manager', 'custom'), "
        "('O_no_database_id', 1, 'owners', 'default')"
    )
    yield GithubLookup(connection, schema="inventory")
    connection.close()


def make_role(lookup, *, name="owners", source="Default"):
    role = EnterpriseRole(
        id=name if source == "Default" else 42,
        name=name,
        source=source,
        enterprise_node_id="E_1",
        enterprise_slug="enterprise-one",
    )
    role._lookup = lookup
    return role


def test_enterprise_owners_emit_only_collected_affiliation_role_targets(lookup):
    role = make_role(lookup)
    edges = [edge for edge in role.edges if edge.kind == ek.CAN_ASSIGN_SELF]

    expected = {
        role_node_id("organization", org_id, name, builtin=True)
        for org_id, names in [
            (1, ("owners", "members")),
            (2, ("owners", "members")),
            (4, ("owners",)),
        ]
        for name in names
    }
    assert len(edges) == len(expected) == 5
    assert {edge.end.value for edge in edges} == expected
    assert all(edge.start.value == role.node_id for edge in edges)
    assert all(edge_is_traversable(edge) is True for edge in edges)
    assert all(edge.start.match_by == edge.end.match_by == "id" for edge in edges)
    assert not any(edge.kind == ek.HAS_ROLE for edge in role.edges)

    assignment = EnterpriseRoleUser(
        node_id="USER_1",
        assignment="direct",
        role_id="owners",
        enterprise_node_id="E_1",
        enterprise_slug="enterprise-one",
    )
    assignment._lookup = lookup
    membership = list(assignment.edges)
    assert len(membership) == 1
    assert membership[0].start.value == "USER_1"
    assert membership[0].kind == ek.HAS_ROLE
    assert membership[0].end.value == edges[0].start.value
    assert edge_is_traversable(membership[0]) is True


@pytest.mark.parametrize(
    ("name", "source"),
    [
        ("members", "Default"),
        ("owners", "Organization"),
        ("owners", "Predefined"),
        ("enterprise_app_manager", "Predefined"),
    ],
)
def test_other_enterprise_roles_cannot_assign_themselves(lookup, name, source):
    role = make_role(lookup, name=name, source=source)
    assert not any(edge.kind == ek.CAN_ASSIGN_SELF for edge in role.edges)


def test_missing_hierarchy_emits_no_self_assignment_edges(lookup):
    lookup.client.execute("DELETE FROM inventory.enterprise_organizations")
    assert not any(edge.kind == ek.CAN_ASSIGN_SELF for edge in make_role(lookup).edges)


@pytest.mark.parametrize("custom_first", [True, False])
def test_same_named_custom_roles_cannot_replace_builtin_targets(lookup, custom_first):
    defaults = [("O_1", 1, "owners", "default"), ("O_1", 2, "members", "default")]
    customs = [("O_1", 101, "owners", "custom"), ("O_1", 102, "members", "custom")]
    lookup.client.execute("DELETE FROM inventory.org_roles WHERE org_node_id = 'O_1'")
    lookup.client.executemany(
        "INSERT INTO inventory.org_roles VALUES (?, ?, ?, ?)",
        customs + defaults if custom_first else defaults + customs,
    )
    targets = {
        edge.end.value
        for edge in make_role(lookup).edges
        if edge.kind == ek.CAN_ASSIGN_SELF
    }
    for name, custom_id in [("owners", 101), ("members", 102)]:
        assert role_node_id("organization", 1, name, builtin=True) in targets
        assert role_node_id("organization", 1, custom_id, builtin=False) not in targets


def test_builtin_only_lookup_requires_same_organization_definition(lookup):
    # Other organizations have built-ins; this one has only same-named customs.
    assert lookup.org_role_node_id("O_custom", "owners") == role_node_id(
        "organization", 5, 42, builtin=False
    )
    assert lookup.org_role_node_id("O_custom", "owners", builtin_only=True) is None
    assert lookup.org_role_node_id("O_custom", "members", builtin_only=True) is None
    assert lookup.org_role_node_id("O_partial", "members", builtin_only=True) is None


def test_schema_exposes_capability_without_counting_it_as_membership():
    schema = json.loads(
        (Path(__file__).parents[1] / "extension/schema.json").read_text()
    )
    edge = next(
        edge
        for edge in schema["relationship_kinds"]
        if edge["name"] == ek.CAN_ASSIGN_SELF
    )
    assert edge["is_traversable"] is True
    nodes = {node["name"]: node for node in schema["node_kinds"]}
    for kind, panel in [
        ("GH_EnterpriseRole", "outbound_traversable_relationships"),
        ("GH_OrgRole", "inbound_traversable_relationships"),
    ]:
        assert ek.CAN_ASSIGN_SELF in nodes[kind]["info"][panel]["markdown"]["content"]
        assert (
            ek.CAN_ASSIGN_SELF
            not in nodes[kind]["info"]["effective_members"]["markdown"]["content"]
        )
