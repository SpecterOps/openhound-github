"""Load only authorization metadata from collected secret-scanning alerts."""

import gzip
import json
from pathlib import Path

import duckdb


def load_alert_lookup(input_path: Path, output_file: Path) -> None:
    """Project in memory before any alert fields are written to DuckDB or DLT."""
    output_file.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(output_file)) as con:
        con.execute("CREATE SCHEMA IF NOT EXISTS github")
        con.execute(
            "CREATE TABLE github.secret_scanning_alerts (number JSON, repository JSON, org_login VARCHAR)"
        )
        batch = []
        for path in sorted((input_path / "secret_scanning_alerts").rglob("*.jsonl.gz")):
            with gzip.open(path, "rt", encoding="utf-8") as stream:
                for line in stream:
                    if not line.strip():
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        raise ValueError(f"Invalid alert JSON in {path.name}") from None
                    if not isinstance(row, dict):
                        raise ValueError(f"Expected an alert object in {path.name}")
                    repository = row.get("repository")
                    if isinstance(repository, dict):
                        owner = repository.get("owner")
                        repository = {
                            key: repository.get(key)
                            for key in ("id", "node_id", "private")
                        }
                        repository["owner"] = (
                            {key: owner.get(key) for key in ("type", "node_id")}
                            if isinstance(owner, dict)
                            else None
                        )
                    else:
                        repository = None
                    batch.append(
                        (
                            json.dumps(row.get("number")),
                            json.dumps(repository),
                            row.get("org_login"),
                        )
                    )
                    if len(batch) >= 1000:
                        con.executemany(
                            "INSERT INTO github.secret_scanning_alerts VALUES (?, ?, ?)",
                            batch,
                        )
                        batch.clear()
        if batch:
            con.executemany(
                "INSERT INTO github.secret_scanning_alerts VALUES (?, ?, ?)", batch
            )
