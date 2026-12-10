import json
from pathlib import Path

from openhound.core.models.entries_dataclass import Edge


_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "extension" / "schema.json"
_TRAVERSABILITY = {
    relationship["name"]: relationship["is_traversable"]
    for relationship in json.loads(_SCHEMA_PATH.read_text())["relationship_kinds"]
}


def edge_is_traversable(edge: Edge | dict) -> bool:
    """Use the extension schema as the source of traversal by relationship kind."""
    kind = edge["kind"] if isinstance(edge, dict) else edge.kind
    return _TRAVERSABILITY[kind]
