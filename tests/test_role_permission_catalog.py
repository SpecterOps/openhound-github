from datetime import datetime
import gzip
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import duckdb
from openhound.core.progress import Progress
import pytest

from openhound_github.lookup import GithubLookup
from openhound_github.main import preproc
from openhound_github.models.org_role import OrgRole
from openhound_github.models.repository_role import RepoRole
from openhound_github.models.role_permission_catalog import RolePermissionCatalog
from openhound_github.resources.organization import (
    OrgContext,
    SourceContext,
    _client_for_org,
    _graphql_client_for_org,
    organization_fine_grained_permissions,
    repository_fine_grained_permissions,
)
from openhound_github.transforms import ensure_app_installation_input_tables


@pytest.mark.parametrize(
    "transformer,endpoint",
    [
        (
            organization_fine_grained_permissions,
            "organization-fine-grained-permissions",
        ),
        (repository_fine_grained_permissions, "repository-fine-grained-permissions"),
    ],
)
def test_catalog_collects_all_pages_and_retains_descriptions(transformer, endpoint):
    client = MagicMock()
    client.paginate.return_value = [
        [{"name": "new_action", "description": "New action"}],
        [{"name": "other_action"}],
    ]
    fallback_client = MagicMock()
    ctx = SourceContext(
        client=fallback_client,
        organizations=[OrgContext(org_name="acme", client=client)],
    )
    (row,) = transformer.__wrapped__(SimpleNamespace(login="Acme"), ctx)
    assert RolePermissionCatalog(**row).model_dump() == {
        "org_login": "Acme",
        "collection_complete": True,
        "permissions": [
            {"name": "new_action", "description": "New action"},
            {"name": "other_action", "description": None},
        ],
    }
    client.paginate.assert_called_once_with(
        f"/orgs/Acme/{endpoint}", params={"per_page": 100}
    )
    fallback_client.paginate.assert_not_called()


@pytest.mark.parametrize("partial", [False, True])
def test_catalog_failure_is_org_scoped_and_not_treated_as_complete(caplog, partial):
    def pages():
        if partial:
            yield [{"name": "partial"}]
        raise RuntimeError("endpoint unavailable")

    client = MagicMock()
    client.paginate.return_value = pages()
    ctx = SourceContext(
        client=client, organizations=[OrgContext(org_name="acme", client=client)]
    )
    (row,) = organization_fine_grained_permissions.__wrapped__(
        SimpleNamespace(login="acme"), ctx
    )
    assert row["collection_complete"] is False
    assert len(row["permissions"]) == int(partial)
    log = next(
        r
        for r in caplog.records
        if getattr(r, "resource", None) == "organization_fine_grained_permissions"
    )
    assert log.phase == "resource_iteration" and log.org_login == "acme"
    client.paginate.return_value = []
    (row,) = organization_fine_grained_permissions.__wrapped__(
        SimpleNamespace(login="acme"), ctx
    )
    assert row == {"org_login": "acme", "permissions": [], "collection_complete": True}


@pytest.fixture
def lookup():
    con = duckdb.connect(":memory:")
    con.execute("CREATE SCHEMA inventory")
    ensure_app_installation_input_tables(con, "inventory")
    con.execute(
        "CREATE TABLE inventory.organizations (node_id VARCHAR, database_id BIGINT)"
    )
    con.execute("INSERT INTO inventory.organizations VALUES ('O_1',1)")
    con.execute(
        "INSERT INTO inventory.repositories (node_id,database_id) VALUES ('R_1',2)"
    )
    yield GithubLookup(con, "inventory")
    con.close()


def insert(lookup, target, org, permissions, complete=True):
    table = {
        "Organization": "organization_fine_grained_permissions",
        "Repository": "repository_fine_grained_permissions",
    }[target]
    lookup.client.execute(
        f"INSERT INTO inventory.{table} VALUES (?,?,?)",
        [
            org,
            json.dumps([{"name": p, "description": p} for p in permissions]),
            complete,
        ],
    )


def org_role(lookup, name="custom", role_type="custom", permissions=None):
    role = OrgRole(
        id=1,
        name=name,
        type=role_type,
        created_at=datetime(2026, 1, 1),
        org_node_id="O_1",
        org_login="AcMe",
        permissions=permissions or [],
    )
    role._lookup = lookup
    return role


def test_live_catalogs_classify_both_role_kinds_and_supplement_base_permissions(lookup):
    insert(lookup, "Organization", "acme", ["new_org_action"])
    insert(lookup, "Repository", "acme", ["new_repo_action"])
    role = org_role(
        lookup,
        permissions=[
            "new_org_action",
            "new_repo_action",
            "read_repo_contents",
            "unknown",
        ],
    )
    p = role.as_node.properties
    assert p.permissions_organization == ["new_org_action"]
    assert p.permissions_repository == ["new_repo_action", "read_repo_contents"]
    assert p.permissions_unclassified == ["unknown"]
    assert len(list(role._repository_scope_edges)) == 1
    assert role.permissions == [
        "new_org_action",
        "new_repo_action",
        "read_repo_contents",
        "unknown",
    ]
    repo = RepoRole(
        id=4,
        name="custom",
        type="custom",
        org_login="acme",
        repository_node_id="R_1",
        repository_name="repo",
        repository_full_name="acme/repo",
        permissions=["new_repo_action"],
    )
    repo._lookup = lookup
    assert repo.as_node.properties.permissions_repository == ["new_repo_action"]
    repo.type = "default"
    repo.name = "read"
    assert "read_repo_contents" in repo.as_node.properties.permissions_repository


def test_owners_receive_org_catalog_and_security_baseline_without_repo_grants(
    lookup,
):
    insert(lookup, "Organization", "acme", ["new_org_action", "read_audit_logs"])
    insert(lookup, "Organization", "other", ["different_org_action"])
    insert(lookup, "Repository", "acme", ["new_repo_action"])
    owner = org_role(lookup, "owners", "default")
    p = owner.as_node.properties
    assert p.permissions_organization == ["manage_security_products", "new_org_action", "read_audit_logs"]
    assert p.permissions_repository == [] and p.permissions_unclassified == []
    assert owner.permissions == []
    assert list(owner._repository_scope_edges) == []
    assert (
        org_role(
            lookup, "members", "default"
        ).as_node.properties.permissions_organization
        == []
    )
    assert (
        org_role(lookup, "owners", "custom").as_node.properties.permissions_organization
        == []
    )


def test_incomplete_catalogs_retain_only_verified_owner_baseline(lookup):
    insert(lookup, "Organization", "acme", ["partial_org_action"], False)
    assert lookup.role_permission_catalog("acme") == ({}, None)
    assert (
        org_role(
            lookup, "owners", "default"
        ).as_node.properties.permissions_organization
        == ["manage_security_products"]
    )
    p = org_role(
        lookup, permissions=["read_audit_logs", "partial_org_action"]
    ).as_node.properties
    assert p.permissions_organization == ["read_audit_logs"]
    assert p.permissions_unclassified == ["partial_org_action"]


def test_catalog_precedence_and_ambiguity_do_not_mutate_static_definitions(lookup):
    from openhound_github.models.role_permissions import permission_target_type

    insert(lookup, "Organization", "acme", ["read_repo_contents", "ambiguous"])
    insert(lookup, "Repository", "acme", ["ambiguous"])
    p = org_role(
        lookup, permissions=["read_repo_contents", "ambiguous"]
    ).as_node.properties
    assert p.permissions_organization == ["read_repo_contents"]
    assert p.permissions_repository == [] and p.permissions_unclassified == [
        "ambiguous"
    ]
    assert permission_target_type("read_repo_contents") == "Repository"
    assert lookup.role_permission_catalog("other") == ({}, None)


def test_successful_empty_catalog_is_distinct_from_missing_catalog(lookup):
    insert(lookup, "Organization", "acme", [])
    assert lookup.role_permission_catalog("acme") == ({}, ())
    assert lookup.role_permission_catalog("missing") == ({}, None)


def test_older_lookup_without_catalog_tables_keeps_static_classification():
    con = duckdb.connect(":memory:")
    con.execute("CREATE SCHEMA old_inventory")
    lookup = GithubLookup(con, "old_inventory")
    assert lookup.role_permission_catalog("acme") == ({}, None)
    con.close()


def test_preprocess_loads_both_catalog_resources(tmp_path):
    for name, row in [
        (
            "organizations",
            {"node_id": "O_1", "login": "acme", "id": 1, "database_id": 1},
        ),
        (
            "organization_fine_grained_permissions",
            {
                "org_login": "acme",
                "permissions": [{"name": "future_org", "description": "Org action"}],
                "collection_complete": True,
            },
        ),
        (
            "repository_fine_grained_permissions",
            {
                "org_login": "acme",
                "permissions": [{"name": "future_repo", "description": "Repo action"}],
                "collection_complete": True,
            },
        ),
    ]:
        directory = tmp_path / name
        directory.mkdir()
        with gzip.open(directory / "data.jsonl.gz", "wt") as f:
            f.write(json.dumps(row) + "\n")
    db = tmp_path / "lookup.duckdb"
    preproc(tmp_path, db, progress=Progress.log)
    con = duckdb.connect(str(db))
    lookup = GithubLookup(con)
    assert lookup.role_permission_catalog("ACME") == (
        {"future_org": "Organization", "future_repo": "Repository"},
        ("future_org",),
    )
    con.close()


def test_catalog_collection_pipeline_preserves_complete_definition_lists(tmp_path):
    import dlt
    from dlt.destinations import filesystem
    from openhound_github.models.org import Organization

    client = MagicMock()
    client.paginate.side_effect = lambda path, **kwargs: [
        [
            {
                "name": "future_org" if "organization-fine" in path else "future_repo",
                "description": "Description retained",
            }
        ]
    ]
    ctx = SourceContext(
        client=client, organizations=[OrgContext(org_name="acme", client=client)]
    )

    @dlt.resource(name="organizations", columns=Organization)
    def orgs():
        yield {"node_id": "O_1", "login": "acme"}

    @dlt.source(name="catalog_test", max_table_nesting=0)
    def catalogs():
        parent = orgs()
        return (
            parent | organization_fine_grained_permissions(ctx),
            parent | repository_fine_grained_permissions(ctx),
        )

    pipeline = dlt.pipeline(
        pipeline_name="permission_catalog_test",
        pipelines_dir=str(tmp_path / "pipelines"),
        destination=filesystem(bucket_url=str(tmp_path / "output")),
        dataset_name="github",
    )
    pipeline.run(catalogs())
    for table, action in [
        ("organization_fine_grained_permissions", "future_org"),
        ("repository_fine_grained_permissions", "future_repo"),
    ]:
        records = []
        for path in (tmp_path / "output/github" / table).glob("*.gz"):
            with gzip.open(path, "rt") as f:
                records.extend(json.loads(line) for line in f)
        assert len(records) == 1
        assert records[0]["collection_complete"] is True
        assert records[0]["permissions"] == [
            {"name": action, "description": "Description retained"}
        ]


@pytest.mark.parametrize("matched", [True, False])
@pytest.mark.parametrize("dedicated_graphql", [True, False])
def test_org_client_selection_matches_case_insensitively_and_preserves_fallback(
    matched, dedicated_graphql
):
    org_client = MagicMock()
    fallback_client = MagicMock()
    org_graphql = MagicMock() if dedicated_graphql else None
    fallback_graphql = MagicMock() if dedicated_graphql else None
    ctx = SourceContext(
        client=fallback_client,
        graphql_client=fallback_graphql,
        organizations=[
            OrgContext(org_name="AcMe", client=org_client, graphql_client=org_graphql)
        ],
    )
    login = "aCmE" if matched else "other"
    assert _client_for_org(ctx, login) is (org_client if matched else fallback_client)
    selected, path = _graphql_client_for_org(ctx, login)
    expected = (
        (org_graphql if matched else fallback_graphql)
        if dedicated_graphql
        else (org_client if matched else fallback_client)
    )
    assert selected is expected
    assert path == ("" if dedicated_graphql else "/graphql")
