from openhound_github.app_installation_ids import app_installation_node_id
import gzip
import json
from pathlib import Path

import duckdb
from openhound.core.progress import Progress

from openhound_github.main import preproc
from openhound_github.lookup import GithubLookup


def _write_resource_rows(
    input_path: Path, resource_name: str, rows: list[dict[str, object]]
) -> None:
    resource_dir = input_path / resource_name
    resource_dir.mkdir(exist_ok=True)
    with gzip.open(resource_dir / "rows.jsonl.gz", "wt", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row))
            f.write("\n")


def test_preproc_rebuilds_lookup_before_optional_table_becomes_populated(
    tmp_path: Path,
) -> None:
    _write_resource_rows(tmp_path, "organizations", [{"id": "ORG_1", "login": "acme"}])
    lookup_file = tmp_path / "lookup.duckdb"

    preproc(tmp_path, lookup_file, progress=Progress.log)

    with duckdb.connect(str(lookup_file)) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM github.team_external_groups"
        ).fetchone() == (0,)

    _write_resource_rows(
        tmp_path,
        "team_external_groups",
        [
            {
                "org_login": "acme",
                "team_database_id": 7,
                "external_group_id": 100,
                "external_group_name": "Engineering",
                "external_group_updated_at": "2026-09-10T00:00:00Z",
            }
        ],
    )

    preproc(tmp_path, lookup_file, progress=Progress.log)

    with duckdb.connect(str(lookup_file)) as connection:
        assert connection.execute(
            "SELECT org_login, team_database_id, external_group_name "
            "FROM github.team_external_groups"
        ).fetchall() == [("acme", 7, "Engineering")]


def test_preproc_loads_installations_and_selected_repository_grants(
    tmp_path: Path,
) -> None:
    _write_resource_rows(
        tmp_path,
        "repositories",
        [
            {"node_id": "REPO_1", "database_id": 101, "org_login": "acme"},
        ],
    )
    _write_resource_rows(
        tmp_path,
        "app_installations",
        [
            {
                "id": 42,
                "app_slug": "release-app",
                "account": {"id": 101},
                "permissions": {"contents": "write"},
                "target_type": "Organization",
                "repository_selection": "selected",
                "environment_slug": "acme",
            },
        ],
    )
    _write_resource_rows(
        tmp_path,
        "app_installation_repo_access",
        [
            {
                "installation_node_id": "GH_AppInstallation_42",
                "repository_database_id": 101,
                "org_login": "acme",
            },
        ],
    )
    lookup_file = tmp_path / "lookup.duckdb"

    preproc(tmp_path, lookup_file, progress=Progress.log)

    with duckdb.connect(str(lookup_file)) as connection:
        lookup = GithubLookup(connection)
        assert lookup.app_installation_node_id_for_repository(
            "release-app", "REPO_1"
        ) == app_installation_node_id(42, "Organization", 101)
        assert connection.execute(
            "SELECT json_extract_string(permissions, '$.contents') "
            "FROM github.app_installations WHERE id = 42"
        ).fetchone() == ("write",)


def test_preproc_loads_branch_creation_scope_and_repository_membership(tmp_path):
    _write_resource_rows(
        tmp_path,
        "repositories",
        [
            {
                "node_id": "R_1",
                "org_login": "acme",
                "default_branch": "main",
            }
        ],
    )
    _write_resource_rows(
        tmp_path,
        "branches",
        [
            {
                "id": "B_1",
                "repository_node_id": "R_1",
                "name": "main",
            }
        ],
    )
    _write_resource_rows(
        tmp_path,
        "scopes",
        [
            {
                "org_login": "acme",
                "org_node_id": "O_1",
                "scope_type": "repository_branch_creation",
                "scope": "unrestricted",
            }
        ],
    )
    lookup_file = tmp_path / "lookup.duckdb"

    preproc(tmp_path, lookup_file, progress=Progress.log)

    with duckdb.connect(str(lookup_file)) as con:
        lookup = GithubLookup(con)
        assert lookup.branch_creation_scope_available("acme", "O_1")
        assert lookup.branch_creation_repositories_for_org("acme") == [("R_1",)]
        assert (
            lookup.canonical_scope_target_count(
                "acme", "repository_branch_creation", "unrestricted"
            )
            == 1
        )


def test_preproc_loads_native_enterprise_team_members(tmp_path: Path) -> None:
    _write_resource_rows(
        tmp_path,
        "enterprise_teams",
        [{"id": 7, "enterprise_node_id": "E_1", "native_node_id": "ET_NATIVE"}],
    )
    _write_resource_rows(
        tmp_path,
        "enterprise_team_members",
        [
            {
                "node_id": "U_1",
                "team_id": 7,
                "enterprise_node_id": "E_1",
                "enterprise_slug": "enterprise",
            }
        ],
    )
    lookup_file = tmp_path / "lookup.duckdb"
    preproc(tmp_path, lookup_file, progress=Progress.log)
    with duckdb.connect(str(lookup_file)) as connection:
        assert connection.execute(
            "SELECT node_id, team_id, enterprise_node_id FROM github.enterprise_team_members"
        ).fetchall() == [("U_1", 7, "E_1")]
        lookup = GithubLookup(connection)
        assert lookup.secret_scanning_access().teams_for_user("U_1") == frozenset(
            {"ET_NATIVE"}
        )


def test_alert_lookup_projects_secrets_before_framework_load(tmp_path, monkeypatch):
    from openhound.core.preproc import PreProcessor

    secret_marker = "TEST_ONLY_RAW_SECRET_MUST_NOT_REACH_LOOKUP"
    row = {
        "number": 1,
        "org_login": "acme",
        "secret": secret_marker,
        "resolution_comment": secret_marker,
        "future_nested_detail": {"secret": secret_marker},
        "repository": {
            "id": 101,
            "node_id": "R_1",
            "private": False,
            "unexpected_secret": secret_marker,
            "owner": {
                "type": "Organization",
                "node_id": "O_1",
                "unexpected_secret": secret_marker,
            },
        },
    }
    _write_resource_rows(tmp_path, "secret_scanning_alerts", [row])
    lookup_file = tmp_path / "lookup.duckdb"
    original_run = PreProcessor._run
    checked = []

    def verify_before_load(self, source, **kwargs):
        assert "secret_scanning_alerts" not in source.resources
        with duckdb.connect(str(lookup_file), read_only=True) as connection:
            assert [
                r[0]
                for r in connection.execute(
                    "DESCRIBE github.secret_scanning_alerts"
                ).fetchall()
            ] == ["number", "repository", "org_login"]
            raw = connection.execute(
                "SELECT to_json(t) FROM github.secret_scanning_alerts t"
            ).fetchone()[0]
            assert secret_marker not in raw
            assert json.loads(raw) == {
                "number": 1,
                "org_login": "acme",
                "repository": {
                    "id": 101,
                    "node_id": "R_1",
                    "private": False,
                    "owner": {"type": "Organization", "node_id": "O_1"},
                },
            }
        checked.append(True)
        return original_run(self, source, **kwargs)

    monkeypatch.setattr(PreProcessor, "_run", verify_before_load)
    preproc(tmp_path, lookup_file, progress=Progress.log)
    assert checked == [True]
    with duckdb.connect(str(lookup_file), read_only=True) as connection:
        raw = connection.execute(
            "SELECT to_json(t) FROM github.secret_scanning_alerts t"
        ).fetchone()[0]
        assert secret_marker not in raw
        (target,) = GithubLookup(connection).secret_scanning_access().alerts
        assert (
            target.repo_database_id == 101
            and target.private is False
            and target.org_id == "O_1"
        )
    with gzip.open(
        tmp_path / "secret_scanning_alerts" / "rows.jsonl.gz", "rt"
    ) as stream:
        assert json.loads(stream.readline())["secret"] == secret_marker


def test_alert_lookup_projection_preserves_rows_and_missing_metadata(tmp_path):
    from openhound_github.alert_lookup import load_alert_lookup

    rows = [
        {
            "number": n,
            "org_login": "acme",
            "repository": None,
            "secret": "TEST_ONLY_SECRET",
        }
        for n in range(1002)
    ]
    _write_resource_rows(tmp_path, "secret_scanning_alerts", rows)
    lookup_file = tmp_path / "lookup.duckdb"
    load_alert_lookup(tmp_path, lookup_file)
    with duckdb.connect(str(lookup_file), read_only=True) as connection:
        assert connection.execute(
            "SELECT count(*) FROM github.secret_scanning_alerts"
        ).fetchone() == (1002,)
        assert connection.execute(
            "SELECT repository FROM github.secret_scanning_alerts LIMIT 1"
        ).fetchone() == ("null",)
