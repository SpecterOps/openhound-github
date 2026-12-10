"""Repository-scoped deploy key identities."""

from base64 import b64decode, urlsafe_b64encode

import msgpack


def _valid_database_id(value: object) -> bool:
    return type(value) is int and 0 < value < 2**64


def _repository_database_id(node_id: str) -> int | None:
    """Decode the observed R_ MessagePack encoding for older collections."""
    if not node_id.startswith("R_"):
        return None

    encoded = node_id[2:]
    if not 4 <= len(encoded) <= 15:
        return None

    try:
        raw = b64decode(
            encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True
        )
        if urlsafe_b64encode(raw).decode("ascii").rstrip("=") != encoded:
            return None
        payload = msgpack.unpackb(raw)
    except (ValueError, msgpack.UnpackException):
        return None

    if (
        isinstance(payload, list)
        and len(payload) == 2
        and type(payload[0]) is int
        and payload[0] == 0
        and _valid_database_id(payload[1])
    ):
        return payload[1]
    return None


def deploy_key_node_id(
    repository_node_id: str, repository_database_id: int | None, deploy_key_id: int
) -> str | None:
    """Encode the version, repository database ID, and GitHub deploy key ID."""
    if repository_database_id is None:
        repository_database_id = _repository_database_id(repository_node_id)
    if not _valid_database_id(repository_database_id) or not _valid_database_id(
        deploy_key_id
    ):
        return None

    payload = msgpack.packb([1, repository_database_id, deploy_key_id])
    return "GH_DK_" + urlsafe_b64encode(payload).decode("ascii").rstrip("=")
