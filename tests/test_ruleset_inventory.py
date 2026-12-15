import json
from collections import Counter
from types import SimpleNamespace

import dlt
import duckdb
import pytest
import requests

from openhound_github.kinds import edges as ek
from openhound_github.kinds import nodes as nk
from openhound_github.lookup import GithubLookup
from openhound_github.models.repository import RepositoryQL
from openhound_github.models.ruleset import Ruleset
from openhound_github.resources.organization import (
    OrgContext,
    SourceContext,
    repository_rulesets,
)
from openhound_github.ruleset_refs import RulesetRefCondition
from openhound_github.transforms import consolidate_rulesets


def _repo(repo_id, count):
    return RepositoryQL(
        id=f"R_{repo_id}",
        name=f"repo-{repo_id}",
        database_id=repo_id,
        refs={"nodes": [], "pageInfo": {"endCursor": None, "hasNextPage": False}},
        org_login="acme",
        branch_ruleset_count=count,
    )


def test_failed_ruleset_page_discards_repository_applicability(caplog):
    calls = []

    def get(path, params, allow_redirects):
        assert path == "/repositories/1/rulesets"
        calls.append(params["page"])
        if params["page"] == 2:
            raise requests.HTTPError("page unavailable")
        return SimpleNamespace(
            status_code=200,
            json=lambda: [{"id": 10, "name": "Shared", "target": "branch"}],
            links={"next": {"url": "/repositories/1/rulesets?page=2"}},
        )

    client = SimpleNamespace(get=get)
    ctx = SourceContext(client=client, organizations=[])
    repositories = dlt.resource([_repo(1, 2)], name="test_repositories")
    rows = list(
        repositories | repository_rulesets(ctx, fetched={}, bypass_counts_collected=set())
    )

    assert calls == [1, 2]
    assert rows == []
    assert "Unable to list rulesets for repository R_1" in caplog.text


@pytest.mark.parametrize(
    ("second_summary", "detail_version", "expected"),
    [
        ("2026-12-13T12:00:00Z", "2026-12-13T12:00:00Z", [(["R_1", "R_2"],)]),
        ("2026-12-14T12:00:00Z", "2026-12-13T12:00:00Z", []),
        ("2026-12-13T12:00:00Z", "2026-12-14T12:00:00Z", []),
    ],
)
def test_consolidate_rulesets_requires_consistent_versions(
    second_summary, detail_version, expected
):
    with duckdb.connect() as con:
        con.execute("CREATE SCHEMA github")
        consolidate_rulesets(con, "github")
        con.executemany(
            "INSERT INTO github.repository_rulesets VALUES (?, ?, ?, ?, ?)",
            [
                (
                    "ruleset:10",
                    "R_1",
                    json.dumps({"updated_at": "2026-12-13T12:00:00Z"}),
                    json.dumps({"updated_at": detail_version, "bypass_actors": []}),
                    None,
                ),
                (
                    "ruleset:10",
                    "R_2",
                    json.dumps({"updated_at": second_summary}),
                    None,
                    None,
                ),
            ],
        )
        consolidate_rulesets(con, "github")
        assert con.execute(
            "SELECT repository_ids FROM github.ruleset_inventory"
        ).fetchall() == expected


@pytest.mark.parametrize(
    ("rest_actors", "expected_count", "first_count_succeeds"),
    [(False, 2, False), (False, 0, False), (True, 1, False), (True, 1, True)],
)
def test_collect_and_consolidate_branch_rulesets(
    caplog, rest_actors, expected_count, first_count_succeeds
):
    shared = {
        "id": 10,
        "name": "Shared",
        "target": "branch",
        "source_type": "Organization",
        "source": "acme",
        "enforcement": "active",
    }
    local = {
        "id": 11,
        "name": "Local",
        "target": "branch",
        "source_type": "Repository",
        "source": "acme/repo-1",
    }
    unavailable = {
        "id": 12,
        "name": "Unavailable",
        "target": "branch",
        "node_id": "RRS_unavailable",
    }
    missing_node_id = {
        "id": 14,
        "name": "Missing native ID",
        "target": "branch",
        "bypass_actors": [],
    }
    local_rules = [
        {"type": "pull_request", "parameters": {"required_approving_review_count": 2}}
    ]
    shared_detail = {
        **shared,
        "rules": [{"type": "non_fast_forward"}],
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
    }
    actors = [{"actor_type": "OrganizationAdmin", "actor_id": None}]
    responses = {
        ("/repositories/1/rulesets", 1): (
            [shared, local, {"id": 13, "name": "Tag", "target": "tag"}],
            True,
        ),
        ("/repositories/1/rulesets", 2): ([unavailable, missing_node_id], False),
        ("/repositories/1/rulesets/10", None): (shared_detail, False),
        ("/repositories/1/rulesets/11", None): (
            {
                **local,
                "node_id": "RRS_local",
                "rules": local_rules,
                "bypass_actors": [],
            },
            False,
        ),
        ("/repositories/1/rulesets/12", None): (
            requests.HTTPError("unavailable"),
            False,
        ),
        ("/repositories/1/rulesets/14", None): (
            {**missing_node_id, "rules": local_rules},
            False,
        ),
        ("/repositories/2/rulesets", 1): ([shared], False),
        ("/repositories/2/rulesets/10", None): (
            {**shared_detail, "bypass_actors": actors}
            if rest_actors
            else requests.HTTPError("unavailable"),
            False,
        ),
        ("/repositories/3/rulesets", 1): ([{**shared, "node_id": "RRS_shared"}], False),
    }
    if not rest_actors:
        responses[("/repositories/3/rulesets/10", None)] = (shared_detail, False)
    calls = []

    def get(path, params, allow_redirects):
        assert params["includes_parents"] == "true"
        assert not allow_redirects
        if "page" in params:
            assert params["targets"] == "branch"
        request = (path, params.get("page"))
        calls.append(request)
        payload, has_next = responses[request]
        if isinstance(payload, Exception):
            raise payload
        return SimpleNamespace(
            status_code=200,
            json=lambda: payload,
            links={"next": {"url": "/repos/acme/repo-1/rulesets?page=2"}}
            if has_next
            else {},
        )

    graphql_calls = []

    def post(path, json):
        assert path == "/graphql"
        assert "includeParents: true" in json["query"]
        args = json["variables"]
        graphql_calls.append((args["repositoryId"], args["rulesetId"]))
        if args["repositoryId"] == "R_1" and (
            args["rulesetId"] != 10 or not first_count_succeeds
        ):
            payload = {"data": {"node": None}, "errors": [{"type": "FORBIDDEN"}]}
        else:
            payload = {
                "data": {
                    "node": {"ruleset": {"bypassActors": {"totalCount": expected_count}}}
                }
            }
        return SimpleNamespace(status_code=200, json=lambda: payload)

    client = SimpleNamespace(get=get, post=post)
    ctx = SourceContext(
        client=client, organizations=[OrgContext(client=client, org_name="acme")]
    )
    repositories = dlt.resource(
        [_repo(1, 4), _repo(2, 1), _repo(3, 1), _repo(4, 0), _repo(5, None)],
        name="test_repositories",
    )
    rows = list(
        repositories
        | repository_rulesets(ctx, fetched={}, bypass_counts_collected=set())
    )
    assert Counter(calls) == Counter(responses.keys())
    expected_graphql_calls = [("R_1", 10), ("R_1", 12)]
    if not rest_actors:
        expected_graphql_calls.append(("R_2", 10))
    assert Counter(graphql_calls) == Counter(expected_graphql_calls)
    assert "Unable to fetch ruleset 12 for repository R_1" in caplog.text

    with duckdb.connect() as con:
        con.execute("""
            CREATE SCHEMA github;
            CREATE TABLE github.organizations (login VARCHAR, node_id VARCHAR);
            INSERT INTO github.organizations VALUES ('acme', 'O_1');
            CREATE TABLE github.repositories (full_name VARCHAR, node_id VARCHAR, default_branch VARCHAR);
            INSERT INTO github.repositories VALUES ('Acme/Repo-1', 'R_1', 'main'),
                ('Acme/Repo-2', 'R_2', 'trunk'), ('Acme/Repo-3', 'R_3', NULL),
                ('Acme/Repo-4', 'R_4', 'main');
            CREATE TABLE github.branches (id VARCHAR, name VARCHAR, repository_node_id VARCHAR);
            INSERT INTO github.branches VALUES ('B_1', 'main', 'R_1'), ('B_2', 'trunk', 'R_2'),
                ('B_3', 'main', 'R_2'), ('B_4', 'main', 'R_3'), ('B_5', 'main', 'R_4');
        """)
        consolidate_rulesets(con, "github")
        con.executemany(
            "INSERT INTO github.repository_rulesets VALUES (?, ?, ?, ?, ?)",
            [
                (
                    row["ruleset_id"],
                    row["repository_node_id"],
                    json.dumps(row["summary"]),
                    json.dumps(row["details"])
                    if row.get("details") is not None
                    else None,
                    row.get("bypass_actor_count"),
                )
                for row in rows
            ],
        )
        consolidate_rulesets(con, "github")
        lookup = GithubLookup(con)
        nodes = {}
        relationships = []
        for row in rows:
            asset = Ruleset(**row)
            asset._lookup = lookup
            if node := asset.as_node:
                assert node.id == node.properties.node_id
                assert asset.github_id not in nodes
                expected_kinds = {
                    10: [nk.ORG_RULESET, nk.RULESET, "GitHub"],
                    11: [nk.REPO_RULESET, nk.RULESET, "GitHub"],
                    12: [nk.RULESET, "GitHub"],
                }
                assert node.kinds == expected_kinds[asset.github_id]
                nodes[asset.github_id] = node.properties
            for edge in asset.edges:
                assert edge.properties.traversable is not True
                relationships.append((edge.kind, edge.start.value, edge.end.value))

    assert len(nodes) == 3
    assert (
        "Skipping ruleset github:github.com:ruleset:14: missing GitHub node ID"
        in caplog.text
    )
    shared_node = nodes[10]
    assert shared_node.node_id == shared_node.github_node_id == "RRS_shared"
    assert shared_node.repository_ids == ["R_1", "R_2", "R_3"]
    assert shared_node.details_available is True
    assert shared_node.environmentid == "O_1"
    if rest_actors:
        assert json.loads(shared_node.bypass_actors) == actors
    else:
        assert shared_node.bypass_actors is None
    assert shared_node.bypass_actor_count == expected_count
    assert json.loads(shared_node.rules) == [{"type": "non_fast_forward"}]
    local_node = nodes[11]
    assert local_node.node_id == local_node.github_node_id == "RRS_local"
    assert json.loads(local_node.rules) == local_rules
    assert local_node.bypass_actors == "[]"
    assert local_node.bypass_actor_count == 0
    unavailable_node = nodes[12]
    assert unavailable_node.details_available is False
    assert unavailable_node.bypass_actor_count is None
    assert (
        unavailable_node.node_id
        == unavailable_node.github_node_id
        == "RRS_unavailable"
    )
    assert Counter(relationships) == Counter(
        [
            (ek.CONTAINS, "O_1", "RRS_shared"),
            (ek.APPLIES_TO, "RRS_shared", "R_1"),
            (ek.APPLIES_TO, "RRS_shared", "R_2"),
            (ek.APPLIES_TO, "RRS_shared", "R_3"),
            (ek.PROTECTED_BY, "RRS_shared", "B_1"),
            (ek.PROTECTED_BY, "RRS_shared", "B_2"),
            (ek.CONTAINS, "R_1", "RRS_local"),
            (ek.APPLIES_TO, "RRS_local", "R_1"),
            (ek.APPLIES_TO, unavailable_node.node_id, "R_1"),
        ]
    )


@pytest.mark.parametrize(
    ("include", "exclude", "branch", "default", "expected"),
    [
        (["~DEFAULT_BRANCH"], [], "trunk", "trunk", True),
        (["~DEFAULT_BRANCH"], [], "main", "trunk", False),
        (["~ALL"], ["~DEFAULT_BRANCH"], "main", None, False),
        (["~ALL"], ["~DEFAULT_BRANCH"], "other", "main", True),
        (["~ALL"], ["refs/heads/agent/**/*"], "agent/nested/name", "main", False),
        (["refs/heads/agent/**/*"], [], "agent/name", "main", True),
        (["refs/heads/agent/**/*"], [], "agent/nested/name", "main", True),
        (["refs/heads/agent/*"], [], "agent/nested/name", "main", False),
        (["refs/heads/agent/**"], [], "agent/nested/name", "main", False),
        (["refs/heads/a[!x]b"], [], "a/b", "main", False),
        (["refs/heads/release/[12].?"], [], "release/2.x", "main", True),
        (["refs/heads/Main"], [], "main", "main", False),
        ([], [], "main", "main", False),
    ],
)
def test_ruleset_ref_matching(include, exclude, branch, default, expected):
    condition = RulesetRefCondition.from_conditions(
        {"ref_name": {"include": include, "exclude": exclude}}
    )
    assert condition is not None and condition.matches(branch, default) is expected


def test_ruleset_ref_matching_preserves_unknown_exclusions():
    assert (
        RulesetRefCondition.from_conditions(
            {"ref_name": {"include": ["~ALL"], "exclude": ["~UNKNOWN"]}}
        )
        is None
    )


def test_ruleset_bypass_edges_resolve_only_unambiguous_actor_nodes():
    policy = {
        "name": "Shared",
        "node_id": "RRS_shared",
        "bypass_actors": [
            {"actor_type": "User", "actor_id": 1, "bypass_mode": "pull_request"},
            {"actor_type": "Team", "actor_id": 1, "bypass_mode": "always"},
            {"actor_type": "Integration", "actor_id": 1, "bypass_mode": "exempt"},
            {"actor_type": "Integration", "actor_id": 1, "bypass_mode": "exempt"},
            {"actor_type": "User", "actor_id": 2, "bypass_mode": "always"},
            {"actor_type": "Team", "actor_id": 3, "bypass_mode": "always"},
            {"actor_type": "DeployKey", "actor_id": None, "bypass_mode": "always"},
            {"actor_type": "RepositoryRole", "actor_id": 1, "bypass_mode": "always"},
        ],
    }
    raw = Ruleset(
        ruleset_id="github:github.com:ruleset:10",
        github_id=10,
        repository_node_id="R_1",
        summary=policy,
    )
    with duckdb.connect() as con:
        con.execute("""
            CREATE SCHEMA github;
            CREATE TABLE github.users (database_id BIGINT, id VARCHAR);
            INSERT INTO github.users VALUES (1, 'U_1'), (2, 'U_2');
            CREATE TABLE github.enterprise_users (database_id BIGINT, id VARCHAR);
            INSERT INTO github.enterprise_users VALUES (1, 'U_1'), (2, 'ambiguous');
            CREATE TABLE github.teams (database_id BIGINT, id VARCHAR);
            INSERT INTO github.teams VALUES (1, 'T_1');
            CREATE TABLE github.applications (id BIGINT, node_id VARCHAR);
            INSERT INTO github.applications VALUES (1, 'A_1');
        """)
        consolidate_rulesets(con, "github")
        con.execute(
            "INSERT INTO github.repository_rulesets (ruleset_id, repository_node_id, summary, details) VALUES (?, ?, ?, ?)",
            [
                raw.ruleset_id,
                raw.repository_node_id,
                json.dumps(policy),
                json.dumps(policy),
            ],
        )
        consolidate_rulesets(con, "github")
        raw._lookup = GithubLookup(con)
        bypass_edges = [edge for edge in raw.edges if edge.kind == ek.BYPASS_RULESET]
        assert (
            json.loads(raw.as_node.properties.bypass_actors) == policy["bypass_actors"]
        )
        assert raw.as_node.properties.bypass_actor_count == len(policy["bypass_actors"])
        con.execute("ALTER TABLE github.enterprise_users DROP COLUMN database_id")
        con.execute("ALTER TABLE github.applications DROP COLUMN id")
        legacy_lookup = GithubLookup(con)
        assert legacy_lookup.ruleset_bypass_actor_node_id("User", 1) == "U_1"
        assert legacy_lookup.ruleset_bypass_actor_node_id("Integration", 1) is None

    assert Counter(
        (edge.start.value, edge.end.value, edge.properties.bypass_mode)
        for edge in bypass_edges
    ) == Counter(
        [
            ("U_1", "RRS_shared", "pull_request"),
            ("T_1", "RRS_shared", "always"),
            ("A_1", "RRS_shared", "exempt"),
        ]
    )
