from role_id_helpers import configure_role_ids
import duckdb
import pytest
from unittest.mock import MagicMock

from openhound_github.kinds import edges as ek
from openhound_github.lookup import GithubLookup
from openhound_github.models.repo_role_assignment import RepoRoleAssignment
from openhound_github.models.repository_role import RepoRole

from graph_schema_helpers import edge_is_traversable


def _make_repo_role() -> RepoRole:
    role = RepoRole(
        id=1,
        name="admin",
        permissions=[],
        org_login="org",
        type="default",
        repository_node_id="R_1",
        repository_name="repo",
        repository_full_name="org/repo",
    )
    lookup = configure_role_ids(MagicMock())
    lookup.org_id_for_login.return_value = "O_1"
    lookup.unprotected_branches.return_value = [("B_feature",)]
    lookup._write_admin_bypass.return_value = [("B_protected",)]
    lookup.role_can_create_branch.return_value = "R_1"
    lookup.branches_with_resolved_protection_rule.return_value = [("B_protected",)]
    role._lookup = lookup
    return role


def test_repository_default_branch_collected_requires_default_branch_row() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github")
    connection.execute(
        "CREATE TABLE github.repositories (node_id VARCHAR, default_branch VARCHAR)"
    )
    connection.execute(
        "CREATE TABLE github.branches (id VARCHAR, name VARCHAR, repository_node_id VARCHAR)"
    )
    connection.execute(
        "INSERT INTO github.repositories VALUES ('R_1', 'main'), ('R_2', 'main'), ('R_3', NULL)"
    )
    connection.execute(
        "INSERT INTO github.branches VALUES ('B_1', 'main', 'R_1'), ('B_2', 'feature', 'R_2')"
    )

    lookup = GithubLookup(connection)

    assert lookup.repository_default_branch_collected("R_1") is True
    assert lookup.repository_default_branch_collected("R_2") is False
    assert lookup.repository_default_branch_collected("R_3") is False


def test_repo_role_branch_edges_require_collected_default_branch() -> None:
    role = _make_repo_role()
    role._lookup.repository_default_branch_collected.return_value = False

    edges = list(role.edges)

    assert not any(
        edge.kind in {ek.CAN_WRITE_BRANCH, ek.CAN_CREATE_BRANCH} for edge in edges
    )
    assert [
        edge.end.value for edge in edges if edge.kind == ek.CAN_EDIT_PROTECTION
    ] == ["R_1", "B_protected"]
    role._lookup.unprotected_branches.assert_not_called()
    role._lookup._write_admin_bypass.assert_not_called()
    role._lookup.role_can_create_branch.assert_not_called()
    role._lookup.branches_with_resolved_protection_rule.assert_called_once_with("R_1")


def test_repo_role_branch_edges_emit_after_default_branch_is_collected() -> None:
    role = _make_repo_role()
    role._lookup.repository_default_branch_collected.return_value = True

    edges = list(role.edges)

    assert {edge.kind for edge in edges} >= {
        ek.CAN_WRITE_BRANCH,
        ek.CAN_CREATE_BRANCH,
        ek.CAN_EDIT_PROTECTION,
    }
    assert {
        edge.end.value for edge in edges if edge.kind == ek.CAN_EDIT_PROTECTION
    } == {"R_1", "B_protected"}
    protection_edges = [edge for edge in edges if edge.kind == ek.CAN_EDIT_PROTECTION]
    assert all(edge_is_traversable(edge) for edge in protection_edges)
    assert all(not edge.properties.composed for edge in protection_edges)
    assert all(not hasattr(edge.properties, "query_composition") for edge in protection_edges)


@pytest.mark.parametrize(
    "target_type, expected", [("Repository", True), ("Organization", False)]
)
def test_repo_protection_edit_uses_normalized_permission(target_type, expected) -> None:
    role = _make_repo_role().model_copy(
        update={
            "name": "protection_editor",
            "type": "custom",
            "base_role": "write",
            "permissions": ["edit_repo_protections"],
        }
    )
    role._lookup.role_permission_catalog.return_value = (
        {"edit_repo_protections": target_type},
        None,
    )
    role._lookup.repository_default_branch_collected.return_value = False
    role._lookup.repository_role_access().has_repository_permission.return_value = False

    edges = [edge for edge in role.edges if edge.kind == ek.CAN_EDIT_PROTECTION]

    assert [edge.end.value for edge in edges] == (["R_1"] if expected else [])
    assert all(edge_is_traversable(edge) for edge in edges)


@pytest.mark.parametrize(
    ("direct", "inherited", "expected"),
    [
        (["edit_repo_protections"], [], {"R_1"}),
        (["write_repo_contents"], [], set()),
        (["edit_repo_protections", "write_repo_contents"], [], {"R_1", "B_protected"}),
        (["edit_repo_protections"], ["write_repo_contents"], {"R_1", "B_protected"}),
        (["write_repo_contents"], ["edit_repo_protections"], {"B_protected"}),
        (
            ["write_repo_contents"],
            ["edit_repo_protections", "write_repo_contents"],
            set(),
        ),
    ],
)
def test_custom_role_combines_direct_and_inherited_branch_edit_permissions(
    direct, inherited, expected
) -> None:
    role = _make_repo_role().model_copy(
        update={
            "id": 2,
            "name": "protection_editor",
            "type": "custom",
            "base_role": "custom_base",
            "permissions": direct,
        }
    )
    role._lookup.repository_default_branch_collected.return_value = False
    access = role._lookup.repository_role_access()
    access.has_repository_permission.side_effect = (
        lambda principal, permission, repo_id: permission in inherited
    )

    assert {
        edge.end.value for edge in role.edges if edge.kind == ek.CAN_EDIT_PROTECTION
    } == expected


def test_branch_protection_rule_must_resolve_in_the_same_repository() -> None:
    with duckdb.connect(":memory:") as connection:
        connection.execute("CREATE SCHEMA github")
        connection.execute("""
            CREATE TABLE github.branches
                (id VARCHAR, repository_node_id VARCHAR, branch_protection_rule JSON);
            CREATE TABLE github.branch_protection_rules
                (id VARCHAR, repository_node_id VARCHAR);
            INSERT INTO github.branches VALUES
                ('B_VALID', 'R_1', '{"id":"RULE_1"}'),
                ('B_MISSING', 'R_1', '{"id":"MISSING"}'),
                ('B_FOREIGN', 'R_1', '{"id":"RULE_2"}'),
                ('B_UNPROTECTED', 'R_1', NULL),
                ('B_OTHER', 'R_2', '{"id":"RULE_2"}');
            INSERT INTO github.branch_protection_rules VALUES
                ('RULE_1', 'R_1'), ('RULE_2', 'R_2');
        """)

        assert GithubLookup(connection).branches_with_resolved_protection_rule(
            "R_1"
        ) == [("B_VALID",)]


def test_actor_branch_write_edges_require_collected_default_branch() -> None:
    assignment = RepoRoleAssignment(
        id=1,
        node_id="U_1",
        type="User",
        org_login="org",
        assignee_type="user",
        repo_node_id="R_1",
        repo_name="repo",
        role_name="write",
        base_role="write",
    )
    lookup = configure_role_ids(MagicMock())
    lookup.repository_default_branch_collected.return_value = False
    lookup.actor_gate_bypass.return_value = [("B_1",)]
    assignment._lookup = lookup

    edges = list(assignment.edges)

    assert not any(edge.kind == ek.CAN_WRITE_BRANCH for edge in edges)
    lookup.actor_gate_bypass.assert_not_called()
