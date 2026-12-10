from types import SimpleNamespace

from openhound_github.resources.organization import (
    OrgContext,
    SourceContext,
    repository_deploy_keys,
)


class _FakeClient:
    def __init__(
        self,
        error: Exception | None = None,
        pages: list[list[dict]] | None = None,
        redirect: bool = False,
    ):
        self.error = error
        self.pages = pages or [[]]
        self.redirect = redirect
        self.get_calls: list[tuple[str, dict]] = []

    def get(self, path: str, **kwargs):
        self.get_calls.append((path, kwargs))
        if self.error:
            raise self.error
        page = kwargs["params"]["page"]
        links = {"next": {"url": "https://api.github.com/repos/acme/repo/keys?page=2"}}
        return SimpleNamespace(
            json=lambda: self.pages[page - 1],
            is_redirect=self.redirect,
            links=links if page < len(self.pages) else {},
        )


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
    client = _FakeClient(pages=[[{"id": 7, "title": "deploy", "read_only": True}], []])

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
            "repository_identity_verified": True,
        }
    ]
    assert client.get_calls == [
        (
            "/repositories/42/keys",
            {"params": {"per_page": 100, "page": page}, "allow_redirects": False},
        )
        for page in (1, 2)
    ]


def test_repository_deploy_keys_skips_repository_when_request_fails() -> None:
    client = _FakeClient(error=PermissionError("403 Forbidden"))

    rows = list(repository_deploy_keys.__wrapped__(_repository(None), _ctx(client)))

    assert rows == []
    assert client.get_calls == [
        (
            "/repositories/42/keys",
            {"params": {"per_page": 100, "page": 1}, "allow_redirects": False},
        )
    ]


def test_repository_deploy_keys_skips_query_when_repository_has_no_keys() -> None:
    client = _FakeClient()

    rows = list(repository_deploy_keys.__wrapped__(_repository(0), _ctx(client)))

    assert rows == []
    assert client.get_calls == []


def test_repository_deploy_keys_does_not_fall_back_to_name_without_id() -> None:
    client = _FakeClient()
    repository = _repository(1)
    repository.database_id = None

    assert list(repository_deploy_keys.__wrapped__(repository, _ctx(client))) == []
    assert client.get_calls == []


def test_repository_deploy_keys_skips_redirected_response() -> None:
    client = _FakeClient(pages=[[{"id": 7, "title": "other key"}]], redirect=True)

    assert list(repository_deploy_keys.__wrapped__(_repository(1), _ctx(client))) == []
