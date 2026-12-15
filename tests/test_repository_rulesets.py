import duckdb
import json
from unittest.mock import MagicMock

import requests

from openhound_github.lookup import GithubLookup
from openhound_github.models.repository import Repository
from openhound_github.resources.organization import (
    OrgContext,
    SourceContext,
    repositories,
    repositories_graphql,
)


class _FakeClient:
    def __init__(self, *responses: requests.Response | BaseException) -> None:
        self.responses = list(responses) or [
            _graphql_response(
                _repository_page_data("R_1", "repo", branch_ruleset_count=2)
            )
        ]
        self.request_paths: list[str] = []
        self.request_variables: list[dict[str, object]] = []

    def paginate(self, path, **kwargs):
        return iter(
            [
                [
                    {
                        "id": 1296269,
                        "node_id": "R_1",
                        "name": "repo",
                        "full_name": "org/repo",
                    }
                ]
            ]
        )

    def post(self, path: str, *, json: dict[str, object]):
        self.request_paths.append(path)
        variables = json["variables"]
        assert isinstance(variables, dict)
        self.request_variables.append({**variables})
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


class _FakeRepositoryRESTClient:
    def __init__(self) -> None:
        self.get_calls: list[str] = []
        self.paginate_calls: list[str] = []

    def get(self, path: str):
        self.get_calls.append(path)
        return type(
            "Response",
            (),
            {"json": lambda _self: {"enabled_repositories": "all"}},
        )()

    def paginate(self, path: str, **_kwargs):
        self.paginate_calls.append(path)
        return iter(
            [
                [
                    {
                        "id": 1296269,
                        "node_id": "R_1",
                        "name": "repo",
                        "full_name": "org/repo",
                    }
                ]
            ]
        )


def _repository_page_data(
    repository_id: str,
    repository_name: str,
    *,
    branch_ruleset_count: int | None = None,
    branch_protection_rule_count: int | None = None,
    branch_count: int | None = None,
    environment_count: int | None = None,
    deploy_key_count: int | None = None,
    repository_end_cursor: str | None = None,
    repositories_has_next_page: bool = False,
) -> dict:
    return {
        "nodes": [
            {
                "id": repository_id,
                "name": repository_name,
                "branchRulesets": {"totalCount": branch_ruleset_count},
                "branchProtectionRules": {"totalCount": branch_protection_rule_count},
                "refs": {
                    "totalCount": branch_count,
                    "nodes": [],
                    "pageInfo": {"endCursor": None, "hasNextPage": False},
                },
                "environments": {"totalCount": environment_count},
                "deployKeys": {"totalCount": deploy_key_count},
            }
        ]
    }


def _graphql_response(
    data: dict[str, object] | None = None,
    *,
    status_code: int = 200,
    text: str | None = None,
) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    if text is not None:
        response._content = text.encode("utf-8")
    else:
        response._content = json.dumps({"data": data or {}}).encode("utf-8")
    response.request = requests.Request(
        "POST", "https://api.github.com/graphql"
    ).prepare()
    return response


def _make_repository() -> Repository:
    return Repository(
        id=1296269,
        node_id="R_1",
        name="repo",
        full_name="org/repo",
        database_id=1296269,
        private=False,
        size=0,
        owner={
            "login": "org",
            "id": 123456,
            "node_id": "O_1",
            "avatar_url": "",
            "gravatar_id": "",
            "url": "",
            "html_url": "",
            "followers_url": "",
            "following_url": "",
            "gists_url": "",
            "starred_url": "",
            "subscriptions_url": "",
            "organizations_url": "",
            "repos_url": "",
            "events_url": "",
            "received_events_url": "",
            "type": "User",
            "site_admin": False,
        },
        org_login="org",
    )


def test_repositories_graphql_flattens_repository_counts() -> None:
    client = _FakeClient(
        _graphql_response(
            _repository_page_data(
                "R_1",
                "repo",
                branch_ruleset_count=2,
                branch_protection_rule_count=4,
                branch_count=7,
                environment_count=3,
                deploy_key_count=2,
            )
        )
    )
    ctx = SourceContext(
        client=client,
        organizations=[OrgContext(client=client, org_name="org")],
    )

    rows = list(repositories_graphql.__wrapped__(ctx))

    assert rows == [
        {
            "id": "R_1",
            "name": "repo",
            "database_id": 1296269,
            "refs": {
                "totalCount": 7,
                "nodes": [],
                "pageInfo": {"endCursor": None, "hasNextPage": False},
            },
            "branch_ruleset_count": 2,
            "branch_protection_rule_count": 4,
            "branch_count": 7,
            "environment_count": 3,
            "deploy_key_count": 2,
            "org_login": "org",
        }
    ]


def test_repositories_preserve_numeric_database_id_from_rest_payload() -> None:
    client = _FakeRepositoryRESTClient()
    ctx = SourceContext(
        client=client,
        organizations=[OrgContext(client=client, org_name="org")],
    )

    rows = list(repositories.__wrapped__(ctx))

    assert rows == [
        {
            "id": 1296269,
            "node_id": "R_1",
            "name": "repo",
            "full_name": "org/repo",
            "database_id": 1296269,
            "actions_enabled": True,
            "self_hosted_runners_enabled": True,
            "org_login": "org",
        }
    ]


def test_repositories_graphql_uses_dedicated_graphql_client_path() -> None:
    rest_client = _FakeClient()
    graphql_client = _FakeClient()
    ctx = SourceContext(
        client=rest_client,
        organizations=[
            OrgContext(
                client=rest_client,
                graphql_client=graphql_client,
                org_name="org",
            )
        ],
    )

    rows = list(repositories_graphql.__wrapped__(ctx))

    assert [row["id"] for row in rows] == ["R_1"]
    assert graphql_client.request_paths == [""]
    assert rest_client.request_paths == []


def test_repository_node_surfaces_branch_ruleset_presence() -> None:
    repo = _make_repository()
    lookup = MagicMock()
    lookup.org_id_for_login.return_value = "O_1"
    lookup.repository_branch_ruleset_count.return_value = 2
    lookup.repository_graphql_counts.return_value = (7, 3, 2)
    lookup.repository_workflow_permissions.return_value = ("read", False)
    repo._lookup = lookup

    node = repo.as_node

    assert node.properties.branch_ruleset_count == 2
    assert node.properties.has_branch_rulesets is True
    assert node.properties.branch_count == 7
    assert node.properties.environment_count == 3
    assert node.properties.deploy_key_count == 2
    assert node.properties.default_workflow_permissions == "read"
    assert node.properties.can_approve_pull_request_reviews is False
    assert node.properties.size == 0
    assert node.properties.database_id == 1296269
    assert node.properties.owner_database_id == 123456
    assert node.properties.node_id == "R_1"
    assert node.properties.owner_id == "O_1"
    assert [(edge.start.value, edge.end.value) for edge in repo.edges] == [
        ("GH_Scope_O_1_repository_all", "R_1"),
        ("R_1", "GH_Scope_O_1_runner_group_all"),
        ("R_1", "GH_Scope_O_1_organization_secret_all"),
        ("R_1", "GH_Scope_O_1_organization_variable_all"),
        ("O_1", "R_1"),
    ]
    lookup.repository_branch_ruleset_count.assert_called_once_with("R_1")
    lookup.repository_graphql_counts.assert_called_once_with("R_1")
    lookup.repository_workflow_permissions.assert_called_once_with("R_1")


def test_repository_node_preserves_unknown_branch_ruleset_presence() -> None:
    repo = _make_repository()
    lookup = MagicMock()
    lookup.org_id_for_login.return_value = "O_1"
    lookup.repository_branch_ruleset_count.return_value = None
    lookup.repository_graphql_counts.return_value = (None, None, None)
    lookup.repository_workflow_permissions.return_value = None
    repo._lookup = lookup

    node = repo.as_node

    assert node.properties.branch_ruleset_count is None
    assert node.properties.has_branch_rulesets is None
    assert node.properties.branch_count is None
    assert node.properties.environment_count is None
    assert node.properties.deploy_key_count is None
    assert node.properties.default_workflow_permissions is None
    assert node.properties.can_approve_pull_request_reviews is None


def test_repository_branch_ruleset_count_lookup_returns_int() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github")
    connection.execute(
        "CREATE TABLE github.repositories_graphql (id VARCHAR, branch_ruleset_count BIGINT)"
    )
    connection.execute(
        "INSERT INTO github.repositories_graphql VALUES ('R_1', 2), ('R_2', NULL)"
    )

    lookup = GithubLookup(connection)

    assert lookup.repository_branch_ruleset_count("R_1") == 2
    assert lookup.repository_branch_ruleset_count("R_2") is None


def test_repository_graphql_counts_lookup_returns_ints() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github")
    connection.execute(
        "CREATE TABLE github.repositories_graphql (id VARCHAR, branch_count BIGINT, environment_count BIGINT, deploy_key_count BIGINT)"
    )
    connection.execute(
        "INSERT INTO github.repositories_graphql VALUES ('R_1', 7, 3, 2), ('R_2', NULL, NULL, NULL)"
    )

    lookup = GithubLookup(connection)

    assert lookup.repository_graphql_counts("R_1") == (7, 3, 2)
    assert lookup.repository_graphql_counts("R_2") == (None, None, None)
    assert lookup.repository_graphql_counts("R_3") == (None, None, None)


def test_repository_workflow_permissions_lookup_returns_collected_policy() -> None:
    connection = duckdb.connect(":memory:")
    connection.execute("CREATE SCHEMA github")
    connection.execute(
        "CREATE TABLE github.workflows (repository_node_id VARCHAR, repository_default_workflow_permissions VARCHAR, repository_can_approve_pull_request_reviews BOOLEAN)"
    )
    connection.execute(
        "INSERT INTO github.workflows VALUES "
        "('R_1', NULL, NULL), ('R_1', 'read', false), ('R_2', NULL, NULL)"
    )

    lookup = GithubLookup(connection)

    assert lookup.repository_workflow_permissions("R_1") == ("read", False)
    assert lookup.repository_workflow_permissions("R_2") == (None, None)
    assert lookup.repository_workflow_permissions("R_3") is None


def test_repository_collectors_share_rest_inventory() -> None:
    rest_client = _FakeRepositoryRESTClient()
    graphql_client = _FakeClient()
    ctx = SourceContext(
        client=rest_client,
        organizations=[
            OrgContext(
                client=rest_client, graphql_client=graphql_client, org_name="org"
            )
        ],
    )
    assert len(list(repositories_graphql.__wrapped__(ctx))) == 1
    assert len(list(repositories.__wrapped__(ctx))) == 1
    assert rest_client.paginate_calls == ["/orgs/org/repos"]
    assert graphql_client.request_variables == [{"ids": ["R_1"], "branch_count": 50}]


def test_repository_collector_uses_configured_batch_size() -> None:
    client = _FakeClient(
        _graphql_response(_repository_page_data("R_1", "one")),
        _graphql_response(_repository_page_data("R_2", "two")),
    )
    ctx = SourceContext(
        client=client,
        organizations=[OrgContext(client=client, org_name="org")],
        graphql_repository_batch_size=1,
        graphql_initial_branch_count=10,
        repository_rest_cache={"org": [{"node_id": "R_1"}, {"node_id": "R_2"}]},
    )
    assert [row["id"] for row in repositories_graphql.__wrapped__(ctx)] == ["R_1", "R_2"]
    assert client.request_variables == [{"ids": ["R_1"], "branch_count": 10}, {"ids": ["R_2"], "branch_count": 10}]
