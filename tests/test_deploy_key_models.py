from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import datetime
from unittest.mock import MagicMock

import duckdb
import msgpack
import pytest

from openhound_github.kinds import edges as ek
from openhound_github.lookup import GithubLookup
from openhound_github.models.deploy_key import DeployKey
from openhound_github.transforms import branch_creation_eligibility


def _deploy_key(read_only: bool | None) -> DeployKey:
    deploy_key = DeployKey(
        id=7,
        title="ci-key",
        key="ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQ",
        verified=True,
        enabled=True,
        created_at=datetime(2026, 1, 1),
        read_only=read_only,
        last_used=datetime(2026, 1, 2),
        added_by={"login": "alice", "node_id": "USER_1"},
        org_login="acme",
        repository_name="acme/repo",
        repository_node_id="REPO_1",
        repository_database_id=42,
        repository_identity_verified=True,
    )
    lookup = MagicMock()
    lookup.org_id_for_login.return_value = "ORG_1"
    lookup.user_node_id_for_login.return_value = "USER_1"
    lookup.deploy_key_branch_targets.return_value = False, ()
    deploy_key._lookup = lookup
    return deploy_key


def test_read_only_deploy_key_surfaces_repository_read_permission() -> None:
    properties = _deploy_key(read_only=True).as_node.properties

    assert properties.name == "acme/repo/ci-key"
    assert properties.permissions_repository == ["contents:read"]
    assert properties.enabled is True
    assert properties.added_by_login == "alice"
    assert properties.added_by_id == "USER_1"


def test_writable_deploy_key_surfaces_repository_write_permission() -> None:
    deploy_key = _deploy_key(read_only=False)

    assert deploy_key.as_node.properties.permissions_repository == ["contents:write"]
    assert [edge.kind for edge in deploy_key.edges] == [
        ek.CONTAINS,
        ek.CAN_ACCESS,
        ek.ADDED_DEPLOY_KEY,
    ]
    assert list(deploy_key.edges)[1].end.value == "REPO_1"


def test_deploy_key_preserves_unknown_repository_permission() -> None:
    properties = _deploy_key(read_only=None).as_node.properties

    assert properties.read_only is None
    assert properties.permissions_repository is None


def test_deploy_key_accepts_string_added_by_login() -> None:
    deploy_key = _deploy_key(read_only=True)
    deploy_key.added_by = "alice"

    properties = deploy_key.as_node.properties

    assert properties.added_by_login == "alice"
    assert properties.added_by_id == "USER_1"
    assert [edge.kind for edge in deploy_key.edges] == [
        ek.CONTAINS,
        ek.CAN_ACCESS,
        ek.ADDED_DEPLOY_KEY,
    ]
    assert list(deploy_key.edges)[2].start.value == "USER_1"
    deploy_key._lookup.user_node_id_for_login.assert_called_with("acme", "alice")


def test_deploy_key_skips_added_by_edge_when_user_was_not_collected() -> None:
    deploy_key = _deploy_key(read_only=True)
    deploy_key._lookup.user_node_id_for_login.return_value = None

    assert deploy_key.as_node.properties.added_by_id is None
    assert [edge.kind for edge in deploy_key.edges] == [ek.CONTAINS, ek.CAN_ACCESS]


def test_deploy_key_exports_the_repository_scoped_id_and_properties() -> None:
    key = _deploy_key(read_only=True)
    node = key.as_node.model_dump()
    object_id = node["id"]
    encoded = object_id.removeprefix("GH_DK_")
    assert object_id.startswith("GH_DK_")
    assert msgpack.unpackb(urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))) == [
        1,
        42,
        7,
    ]
    assert node["properties"]["node_id"] == object_id
    assert node["properties"]["key"] == key.key
    assert node["properties"]["permissions_repository"] == ["contents:read"]
    assert "repository_permissions" not in node["properties"]
    assert not any(name.startswith("query_") for name in node["properties"])
    contains, access, added_by = key.edges
    assert contains.end.value == access.start.value == added_by.end.value == object_id
    other = _deploy_key(read_only=True)
    other.repository_database_id = 43
    assert other.node_id != object_id


@pytest.mark.parametrize(
    ("repository_node_id", "database_id"),
    [
        ("R_kgDOB1vNFQ", 123456789),
        (
            "R_" + urlsafe_b64encode(msgpack.packb([0, 2**40])).decode().rstrip("="),
            2**40,
        ),
    ],
)
def test_legacy_deploy_key_decodes_repository_node_id_without_lookup(
    repository_node_id, database_id
) -> None:
    key = _deploy_key(read_only=True)
    key.repository_node_id = repository_node_id
    key.repository_database_id = None
    current = _deploy_key(read_only=True)
    current.repository_node_id = repository_node_id
    current.repository_database_id = database_id

    assert key.node_id == current.node_id
    assert key.node_id is not None
    assert key._lookup.mock_calls == []


@pytest.mark.parametrize(
    "repository_node_id", ["REPO_1", "R_kgDOB1vNFQQ", "R_kgDOB1vNFR", "R_!!!!"]
)
def test_deploy_key_skips_unsupported_legacy_ids(repository_node_id, caplog) -> None:
    key = _deploy_key(read_only=True)
    key.repository_node_id = repository_node_id
    key.repository_database_id = None

    assert key.as_node is None
    assert list(key.edges) == []
    assert caplog.text.count("Skipping deploy key 7") == 1
    assert repository_node_id in caplog.text


@pytest.mark.parametrize(
    ("enabled", "read_only", "repository_identity_verified"),
    [
        (False, False, True),
        (None, False, True),
        (True, True, True),
        (True, None, True),
        (True, False, None),
    ],
)
def test_deploy_key_keeps_inventory_without_unconfirmed_write_capabilities(
    enabled, read_only, repository_identity_verified
) -> None:
    key = _deploy_key(read_only=read_only)
    key.enabled = enabled
    key.repository_identity_verified = repository_identity_verified
    key._lookup.deploy_key_branch_targets.return_value = True, ("B_1",)

    assert key.as_node is not None
    assert [edge.kind for edge in key.edges] == [
        ek.CONTAINS,
        ek.CAN_ACCESS,
        ek.ADDED_DEPLOY_KEY,
    ]
    key._lookup.deploy_key_branch_targets.assert_not_called()


@pytest.mark.parametrize(
    (
        "ruleset_count",
        "classic_rule_count",
        "archived",
        "pattern",
        "default_branch",
        "expected",
    ),
    [
        (
            0,
            1,
            False,
            "release",
            "main",
            {(ek.CAN_CREATE_BRANCH, "REPO_1"), (ek.CAN_WRITE_BRANCH, "B_main")},
        ),
        (0, 2, False, "release", "main", {(ek.CAN_WRITE_BRANCH, "B_main")}),
        (0, None, False, "release", "main", {(ek.CAN_WRITE_BRANCH, "B_main")}),
        (1, 1, False, "release", "main", set()),
        (None, 1, False, "release", "main", set()),
        (0, 1, True, "release", "main", set()),
        (0, 1, False, "release", "missing", set()),
        (0, 1, False, "*", "main", set()),
    ],
)
def test_writable_key_emits_only_policy_supported_branch_edges(
    ruleset_count, classic_rule_count, archived, pattern, default_branch, expected
) -> None:
    with duckdb.connect() as con:
        con.execute("""
            CREATE SCHEMA github;
            CREATE TABLE github.repositories
                (node_id VARCHAR, default_branch VARCHAR, archived BOOLEAN, disabled BOOLEAN);
            CREATE TABLE github.repositories_graphql
                (id VARCHAR, branch_ruleset_count BIGINT, branch_protection_rule_count BIGINT);
            CREATE TABLE github.branches
                (id VARCHAR, name VARCHAR, repository_node_id VARCHAR, branch_protection_rule JSON);
            CREATE TABLE github.branch_protection_rules
                (id VARCHAR, repository_node_id VARCHAR, pattern VARCHAR, blocks_creations BOOLEAN,
                 restricts_pushes BOOLEAN, is_admin_enforced BOOLEAN);
            INSERT INTO github.branches VALUES
                ('B_main', 'main', 'REPO_1', NULL),
                ('B_release', 'release', 'REPO_1', '{"id":"BPR_1"}'),
                ('B_other', 'main', 'REPO_2', NULL);
        """)
        con.execute(
            "INSERT INTO github.branch_protection_rules VALUES ('BPR_1', 'REPO_1', ?, true, true, true)",
            [pattern],
        )
        if pattern == "*":
            con.execute(
                """UPDATE github.branches SET branch_protection_rule = '{"id":"BPR_1"}' WHERE id = 'B_main'"""
            )
        con.execute(
            "INSERT INTO github.repositories VALUES ('REPO_1', ?, ?, false)",
            [default_branch, archived],
        )
        con.execute(
            "INSERT INTO github.repositories_graphql VALUES ('REPO_1', ?, ?)",
            [ruleset_count, classic_rule_count],
        )
        branch_creation_eligibility(con)
        key = _deploy_key(read_only=False)
        key.added_by = None
        key._lookup = GithubLookup(con)

        capabilities = [
            edge
            for edge in key.edges
            if edge.kind in {ek.CAN_CREATE_BRANCH, ek.CAN_WRITE_BRANCH}
        ]
        assert {(edge.kind, edge.end.value) for edge in capabilities} == expected
        assert all(edge.start.value == key.node_id for edge in capabilities)
