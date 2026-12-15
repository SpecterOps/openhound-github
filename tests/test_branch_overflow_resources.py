import json
from unittest.mock import Mock

import pytest
from dlt.sources.helpers.rest_client.client import RESTClient
from requests import Response, Session

from openhound_github.models.repository import RepositoryQL
from openhound_github.resources.organization import (
    OrgContext,
    SourceContext,
    branch_protection_rules,
    branches,
)


@pytest.mark.parametrize("initial_count", [10, 25, 50, 100])
@pytest.mark.parametrize("overflow", [0, 1, 101])
def test_branches_and_protection_rules_follow_initial_page_cursor(monkeypatch, initial_count, overflow):
    total = initial_count + overflow
    def branch(index):
        return {
            "id": f"B_{index}", "name": f"branch-{index}", "target": {"oid": "sha"},
            "branchProtectionRule": {"id": "RULE_initial" if index <= initial_count else "RULE_overflow"},
        }

    repository = RepositoryQL(
        id="R_1", name="repo", org_login="acme",
        refs={
            "nodes": [branch(index) for index in range(1, initial_count + 1)],
            "totalCount": total,
            "pageInfo": {"hasNextPage": total > initial_count, "endCursor": str(initial_count)},
        },
    )
    session = Session()
    calls = []

    def send(request, **kwargs):
        body = json.loads(request.body)
        variables = body["variables"]
        calls.append(variables)
        if "after" in variables:
            start = int(variables["after"])
            end = min(start + variables["count"], total)
            assert "repository: node(id: $id)" in body["query"]
            assert variables["id"] == repository.id
            payload = {"repository": {"id": repository.id, "refs": {
                "nodes": [branch(index) for index in range(start + 1, end + 1)],
                "pageInfo": {"hasNextPage": end < total, "endCursor": str(end)},
            }}}
        else:
            payload = {"nodes": [{"id": rule_id} for rule_id in variables["ids"]]}
        response = Response()
        response.status_code = 200
        response.request = request
        response.headers["Content-Type"] = "application/json"
        response._content = json.dumps({"data": payload}).encode()
        return response

    monkeypatch.setattr(session, "send", send)
    client = RESTClient("https://api.github.com", session=session)
    ctx = SourceContext(client=client, organizations=[OrgContext(client=client, org_name="acme")])

    rows = list(branches.__wrapped__(repository, ctx))
    assert [row["id"] for row in rows] == [f"B_{index}" for index in range(1, total + 1)]
    expected_overflow = [] if overflow == 0 else [str(initial_count)] if overflow == 1 else [str(initial_count), str(initial_count + 100)]
    assert [call["after"] for call in calls] == expected_overflow
    assert all(call["count"] == 100 for call in calls)

    calls.clear()
    rules = list(branch_protection_rules.__wrapped__(repository, ctx))
    assert {rule["id"] for rule in rules} == (
        {"RULE_initial"} if overflow == 0 else {"RULE_initial", "RULE_overflow"}
    )
    assert [call["after"] for call in calls if "after" in call] == expected_overflow
    assert repository.refs.total_count == total


@pytest.mark.parametrize("overflow_before_failure", [False, True])
def test_protection_rules_retain_discovered_ids_after_branch_failure(
    monkeypatch, caplog, overflow_before_failure
):
    repository = RepositoryQL(
        id="R_1", name="repo", org_login="acme",
        refs={
            "nodes": [{"id": "B_1", "name": "main", "target": {"oid": "sha"},
                       "branchProtectionRule": {"id": "RULE_initial"}}],
            "totalCount": 202,
            "pageInfo": {"hasNextPage": True, "endCursor": "cursor"},
        },
    )
    client = RESTClient("https://api.github.com")
    ctx = SourceContext(
        client=client, organizations=[OrgContext(client=client, org_name="acme")]
    )

    def failing_pages(*args, **kwargs):
        if overflow_before_failure:
            yield [{"repository": {"id": repository.id, "refs": {"nodes": [
                {"id": "B_2", "name": "release",
                 "branchProtectionRule": {"id": "RULE_overflow"}},
            ]}}}]
        raise RuntimeError("overflow unavailable")

    expected_ids = {"RULE_initial"}
    if overflow_before_failure:
        expected_ids.add("RULE_overflow")
    post = Mock(return_value=Mock(
        json=lambda: {"data": {"nodes": [{"id": rule_id} for rule_id in expected_ids]}}
    ))
    monkeypatch.setattr(client, "paginate", failing_pages)
    monkeypatch.setattr(client, "post", post)

    rules = list(branch_protection_rules.__wrapped__(repository, ctx))

    assert {rule["id"] for rule in rules} == expected_ids
    post.assert_called_once()
    assert set(post.call_args.kwargs["json"]["variables"]["ids"]) == expected_ids
    assert "collection gap for 'acme/repo'" in caplog.text
    assert "overflow unavailable" in caplog.text


def test_branch_overflow_rejects_a_different_repository(monkeypatch, caplog):
    repository = RepositoryQL(
        id="R_original", name="repo", org_login="acme",
        refs={
            "nodes": [{"id": "B_main", "name": "main", "target": {"oid": "sha"}}],
            "pageInfo": {"hasNextPage": True, "endCursor": "cursor"},
        },
    )
    client = RESTClient("https://api.github.com")
    ctx = SourceContext(client=client, organizations=[])
    paginate = Mock(return_value=iter([[{"repository": {
        "id": "R_successor",
        "refs": {"nodes": [{"id": "B_successor", "name": "release"}]},
    }}]]))
    monkeypatch.setattr(client, "paginate", paginate)

    rows = list(branches.__wrapped__(repository, ctx))

    assert [row["id"] for row in rows] == ["B_main"]
    assert paginate.call_args.kwargs["json"]["variables"]["id"] == "R_original"
    assert "unexpected repository ID" in caplog.text


@pytest.mark.parametrize("fail_last_page", [False, True])
def test_classic_rule_listing_collects_rules_without_matching_branches(
    monkeypatch, caplog, fail_last_page
):
    repository = RepositoryQL(
        id="R_1", name="repo", org_login="acme", branch_protection_rule_count=2,
        refs={
            "nodes": [{
                "id": "B_main", "name": "main", "target": {"oid": "sha"},
                "branchProtectionRule": {"id": "RULE_main"},
            }],
            "pageInfo": {"hasNextPage": False, "endCursor": None},
        },
    )
    rules_by_id = {
        "RULE_main": {"id": "RULE_main", "pattern": "main"},
        "RULE_future": {
            "id": "RULE_future", "pattern": "release/*",
            "blocksCreations": True, "restrictsPushes": True,
        },
    }
    session = Session()
    listing_cursors = []

    def send(request, **kwargs):
        body = json.loads(request.body)
        variables = body["variables"]
        response = Response()
        response.request = request
        response.status_code = 200
        response.headers["Content-Type"] = "application/json"
        if "ids" in variables:
            payload = {"data": {"nodes": [rules_by_id[key] for key in variables["ids"]]}}
        else:
            assert "repository: node(id: $id)" in body["query"]
            assert variables["id"] == repository.id
            cursor = variables["after"]
            listing_cursors.append(cursor)
            if cursor and fail_last_page:
                payload = {"errors": [{"message": "page unavailable"}]}
            else:
                rule_id = "RULE_main" if cursor else "RULE_future"
                payload = {"data": {"repository": {
                    "id": repository.id,
                    "branchProtectionRules": {
                        "nodes": [{"id": rule_id}],
                        "totalCount": 2,
                        "pageInfo": {"hasNextPage": cursor is None, "endCursor": "next"},
                    },
                }}}
        response._content = json.dumps(payload).encode()
        return response

    monkeypatch.setattr(session, "send", send)
    client = RESTClient("https://api.github.com", session=session)
    ctx = SourceContext(client=client, organizations=[])

    rows = list(branch_protection_rules.__wrapped__(repository, ctx))

    assert listing_cursors == [None, "next"]
    if fail_last_page:
        assert [row["id"] for row in rows] == ["RULE_main"]
        assert "classic rule listing failed" in caplog.text
    else:
        assert {row["id"]: row["pattern"] for row in rows} == {
            "RULE_future": "release/*", "RULE_main": "main",
        }
