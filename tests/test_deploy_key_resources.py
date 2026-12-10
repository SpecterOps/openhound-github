from types import SimpleNamespace

from openhound_github.resources.organization import (
    OrgContext,
    SourceContext,
    repository_deploy_keys,
)


class _FakeClient:
    def __init__(self, error: Exception | None = None, keys: list[dict] | None = None):
        self.error = error
        self.keys = keys or []
        self.paginate_calls: list[tuple[str, dict]] = []

    def paginate(self, path: str, **kwargs):
        self.paginate_calls.append((path, kwargs))
        if self.error:
            raise self.error
        return iter([self.keys])


def _ctx(client: _FakeClient) -> SourceContext:
    return SourceContext(
        client=client,
        organizations=[OrgContext(client=client, org_name="acme")],
    )


def _repository(deploy_key_count: int | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id="REPO_1",
        database_id=42,
        name="repo",
        org_login="acme",
        deploy_key_count=deploy_key_count,
    )


def test_repository_deploy_keys_queries_repository_keys_endpoint() -> None:
    client = _FakeClient(keys=[{"id": 7, "title": "deploy", "read_only": True}])

    rows = list(repository_deploy_keys.__wrapped__(_repository(1), _ctx(client)))

    assert rows == [
        {
            "id": 7,
            "title": "deploy",
            "read_only": True,
            "org_login": "acme",
            "repository_name": "acme/repo",
            "repository_node_id": "REPO_1",
            "repository_database_id": 42,
        }
    ]
    assert client.paginate_calls == [
        ("/repos/acme/repo/keys", {"params": {"per_page": 100}})
    ]


def test_repository_deploy_keys_skips_repository_when_request_fails() -> None:
    client = _FakeClient(error=PermissionError("403 Forbidden"))

    rows = list(repository_deploy_keys.__wrapped__(_repository(None), _ctx(client)))

    assert rows == []
    assert client.paginate_calls == [
        ("/repos/acme/repo/keys", {"params": {"per_page": 100}})
    ]


def test_repository_deploy_keys_skips_query_when_repository_has_no_keys() -> None:
    client = _FakeClient()

    rows = list(repository_deploy_keys.__wrapped__(_repository(0), _ctx(client)))

    assert rows == []
    assert client.paginate_calls == []
