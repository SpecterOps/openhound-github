from openhound_github.app_installation_ids import app_installation_node_id
from types import SimpleNamespace
from unittest.mock import MagicMock

import duckdb
import pytest
from requests import HTTPError, Response

from openhound_github.kinds import edges as ek
from openhound_github.lookup import GithubLookup
from openhound_github.models.app_installation import (
    AppInstallation,
    AppInstallationRepoAccess,
)
from openhound_github.resources.organization import (
    SourceContext,
    app_installation_repo_access,
)

from graph_schema_helpers import edge_is_traversable


def _installation(selection="selected"):
    """Build a minimal installation for repository access tests."""
    return SimpleNamespace(
        id=42,
        node_id="GH_AppInstallation_42",
        environment_slug="example-org",
        target_type="Organization",
        repository_selection=selection,
    )


def test_selected_installation_lists_all_pages_with_enterprise_client():
    """Collect every page of repositories granted to a selected installation."""
    client = MagicMock()
    client.paginate.return_value = [
        [{"id": 101, "name": "one", "full_name": "example-org/one"}],
        [{"id": 102, "name": "two", "full_name": "example-org/two"}],
    ]
    ctx = SourceContext(
        client=client, enterprise_name="enterprise", deployment_type="ghec"
    )

    rows = list(app_installation_repo_access.__wrapped__(_installation(), ctx))

    assert rows == [
        {
            "installation_node_id": "GH_AppInstallation_42",
            "repository_database_id": 101,
            "repo_full_name": "example-org/one",
            "org_login": "example-org",
        },
        {
            "installation_node_id": "GH_AppInstallation_42",
            "repository_database_id": 102,
            "repo_full_name": "example-org/two",
            "org_login": "example-org",
        },
    ]
    client.paginate.assert_called_once_with(
        "/enterprises/enterprise/apps/organizations/example-org/"
        "installations/42/repositories",
        params={"per_page": 100},
        headers={"X-GitHub-Api-Version": "2026-03-10"},
    )


def test_all_repositories_do_not_need_extra_request():
    """Skip the repository lookup when an installation already selects all."""
    client = MagicMock()
    ctx = SourceContext(
        client=client, enterprise_name="enterprise", deployment_type="ghec"
    )

    assert (
        list(app_installation_repo_access.__wrapped__(_installation("all"), ctx)) == []
    )
    client.paginate.assert_not_called()


def test_failed_later_page_does_not_emit_partial_access(caplog):
    """Discard earlier pages if a later page fails."""
    client = MagicMock()

    def pages(*args, **kwargs):
        """Yield one page before simulating a pagination failure."""
        yield [{"id": 101, "full_name": "example-org/one"}]
        raise PermissionError("403 Forbidden")

    client.paginate.side_effect = pages
    ctx = SourceContext(
        client=client, enterprise_name="enterprise", deployment_type="ghec"
    )

    assert list(app_installation_repo_access.__wrapped__(_installation(), ctx)) == []
    assert "Skipping repository access" in caplog.text


def test_rate_limit_stops_remaining_selected_installation_requests(caplog):
    """Stop further selected-installation lookups after a rate limit."""
    response = Response()
    response.status_code = 429
    error = HTTPError("429 Too Many Requests", response=response)
    client = MagicMock()
    client.paginate.side_effect = error
    ctx = SourceContext(
        client=client, enterprise_name="enterprise", deployment_type="ghec"
    )

    assert list(app_installation_repo_access.__wrapped__(_installation(), ctx)) == []
    assert list(app_installation_repo_access.__wrapped__(_installation(), ctx)) == []

    client.paginate.assert_called_once()
    assert ctx.selected_installation_repo_access_stopped is True
    assert "skipping remaining installations" in caplog.text


def test_selected_repository_id_resolves_to_access_edge():
    """Resolve repository access within the installation organization."""
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github")
    connection.execute(
        "CREATE TABLE github.repositories (node_id VARCHAR, database_id BIGINT, org_login VARCHAR)"
    )
    connection.execute(
        "INSERT INTO github.repositories VALUES ('R_1', 101, 'example-org'), ('R_2', 101, 'other-org')"
    )
    connection.execute(
        "CREATE TABLE github.organizations (login VARCHAR, database_id BIGINT)"
    )
    connection.execute("INSERT INTO github.organizations VALUES ('example-org', 101)")
    access = AppInstallationRepoAccess(
        installation_node_id="GH_AppInstallation_42",
        repository_database_id=101,
        org_login="example-org",
    )
    access._lookup = GithubLookup(connection)

    edges = access.edges

    assert len(edges) == 1
    assert edges[0].start.value == app_installation_node_id(42, "Organization", 101)
    assert edges[0].end.value == "R_1"
    assert edge_is_traversable(edges[0]) is False


@pytest.mark.parametrize("scope_collected", [True, False])
@pytest.mark.parametrize(
    ("selection", "permissions", "suspended_at", "target_type", "expected"),
    [
        ("selected", {"administration": "write"}, None, "Organization", ["R_1"]),
        ("all", {"administration": "write"}, None, "Organization", ["R_1", "R_2"]),
        (
            "selected",
            {"administration": "write", "contents": "read"},
            None,
            "Organization",
            ["R_1"],
        ),
        (
            "selected",
            {"administration": "write", "contents": "write"},
            None,
            "Organization",
            ["R_1", "B_1"],
        ),
        (
            "all",
            {"administration": "write", "contents": "write"},
            None,
            "Organization",
            ["R_1", "B_1", "R_2", "B_2"],
        ),
        (
            "selected",
            {"administration": "read", "contents": "write"},
            None,
            "Organization",
            [],
        ),
        ("all", {}, None, "Organization", []),
        (
            "all",
            {"administration": "write", "contents": "write"},
            "2026-11-25T00:00:00Z",
            "Organization",
            [],
        ),
        (
            "all",
            {"administration": "write", "contents": "write"},
            None,
            "Enterprise",
            [],
        ),
        (None, {"administration": "write"}, None, "Organization", []),
    ],
)
def test_app_administration_edges_follow_the_installation_grant(
    selection, permissions, suspended_at, target_type, expected, scope_collected
):
    model = AppInstallation(
        id=42,
        app_id=7,
        account={"id": 100},
        environment_slug="example-org",
        target_type=target_type,
        repository_selection=selection,
        permissions=permissions,
        created_at="2026-01-01T00:00:00Z",
        suspended_at=suspended_at,
    )
    client = MagicMock()
    client.paginate.return_value = [[{"id": 101, "full_name": "example-org/one"}]]
    ctx = SourceContext(
        client=client, enterprise_name="enterprise", deployment_type="ghec"
    )
    with duckdb.connect(":memory:") as connection:
        connection.execute("CREATE SCHEMA github")
        connection.execute(
            """CREATE TABLE github.organizations AS SELECT * FROM (VALUES
            ('O_1', 'example-org', 100), ('O_2', 'other-org', 200))
            AS t(node_id, login, database_id)"""
        )
        connection.execute(
            """CREATE TABLE github.repositories AS SELECT * FROM (VALUES
            ('R_1', 101, 'example-org'), ('R_2', 102, 'example-org'),
            ('R_OTHER', 101, 'other-org')) AS t(node_id, database_id, org_login)"""
        )
        connection.execute(
            """CREATE TABLE github.app_installation_repo_access (
            installation_node_id VARCHAR, repository_database_id BIGINT, org_login VARCHAR
            )"""
        )
        connection.execute(
            """CREATE TABLE github.scopes (
            org_login VARCHAR, org_node_id VARCHAR, scope_type VARCHAR, scope VARCHAR
            )"""
        )
        if scope_collected:
            connection.execute(
                "INSERT INTO github.scopes VALUES ('example-org', 'O_1', 'repository', 'all')"
            )
        connection.execute("""
            CREATE TABLE github.branch_protection_rules (id VARCHAR, repository_node_id VARCHAR);
            CREATE TABLE github.branches
                (id VARCHAR, repository_node_id VARCHAR, branch_protection_rule JSON);
            INSERT INTO github.branch_protection_rules VALUES
                ('RULE_1', 'R_1'), ('RULE_2', 'R_2'), ('RULE_OTHER', 'R_OTHER');
            INSERT INTO github.branches VALUES
                ('B_1', 'R_1', '{"id":"RULE_1"}'),
                ('B_2', 'R_2', '{"id":"RULE_2"}'),
                ('B_OTHER', 'R_OTHER', '{"id":"RULE_OTHER"}'),
                ('B_FOREIGN_RULE', 'R_1', '{"id":"RULE_2"}'),
                ('B_DANGLING', 'R_1', '{"id":"MISSING"}'),
                ('B_UNPROTECTED', 'R_1', NULL);
            CREATE TABLE github.environments (node_id VARCHAR, repository_node_id VARCHAR);
            INSERT INTO github.environments VALUES
                ('ENV_1', 'R_1'), ('ENV_1', 'R_1'), ('ENV_2', 'R_2'), ('ENV_OTHER', 'R_OTHER');
        """)
        model._lookup = GithubLookup(connection)
        for row in app_installation_repo_access.__wrapped__(model, ctx):
            connection.execute(
                "INSERT INTO github.app_installation_repo_access VALUES (?, ?, ?)",
                [
                    row["installation_node_id"],
                    row["repository_database_id"],
                    row["org_login"],
                ],
            )

        relationships = list(model.edges)
        environment_edits = [
            edge for edge in relationships if edge.kind == ek.CAN_EDIT_ENVIRONMENT
        ]
        environment_by_repository = {"R_1": "ENV_1", "R_2": "ENV_2"}
        assert [edge.end.value for edge in environment_edits] == [
            environment_by_repository[repository_id]
            for repository_id in expected
            if repository_id in environment_by_repository
        ]
        assert all(
            edge.start.value == model.node_id
            and edge.start.match_by == edge.end.match_by == "id"
            and edge_is_traversable(edge)
            for edge in environment_edits
        )

        edges = [edge for edge in relationships if edge.kind == ek.CAN_EDIT_PROTECTION]

        if selection == "all" and scope_collected and expected:
            expected = [
                "GH_Scope_O_1_repository_all",
                *(target for target in expected if target.startswith("B_")),
            ]
        assert [edge.end.value for edge in edges] == expected
        assert all(edge.start.value == model.node_id for edge in edges)
        assert all(edge.start.match_by == edge.end.match_by == "id" for edge in edges)
        assert all(edge_is_traversable(edge) for edge in edges)
        assert all(not edge.properties.composed for edge in edges)
        assert all(not hasattr(edge.properties, "query_composition") for edge in edges)
