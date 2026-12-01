"""Versioned, target-qualified installation identities and legacy references."""

from base64 import b64decode, urlsafe_b64encode
import binascii

import msgpack


def _positive_id(value):
    return type(value) is int and 0 < value < 2**64


def app_installation_node_id(
    installation_id: int, target_type: str, target_database_id: int
) -> str:
    if not _positive_id(installation_id) or not _positive_id(target_database_id):
        raise ValueError(
            "Positive numeric installation and target database IDs are required"
        )
    if target_type not in {"Organization", "Enterprise"}:
        raise ValueError(
            "An Organization or Enterprise installation target is required"
        )
    encoded = (
        urlsafe_b64encode(
            msgpack.packb([1, target_type, target_database_id, installation_id])
        )
        .decode("ascii")
        .rstrip("=")
    )
    return "AI_" + encoded


def _reference_payload(reference):
    if not isinstance(reference, str) or not reference.startswith("AI_"):
        return None
    encoded = reference.removeprefix("AI_")
    try:
        payload = msgpack.unpackb(
            b64decode(
                encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True
            )
        )
    except (ValueError, binascii.Error, msgpack.exceptions.UnpackException):
        return None
    if (
        not isinstance(payload, list)
        or not payload
        or type(payload[0]) is not int
        or payload[0] != 1
    ):
        return None
    if len(payload) == 2 and _positive_id(payload[1]):
        return payload
    if (
        len(payload) == 4
        and payload[1] in ("Organization", "Enterprise")
        and _positive_id(payload[2])
        and _positive_id(payload[3])
    ):
        return payload
    return None


def installation_id_from_reference(reference: str | int | None) -> int | None:
    """Read numeric, legacy graph, or MessagePack references."""
    value = reference
    if isinstance(value, str):
        if value.startswith("AI_"):
            payload = _reference_payload(value)
            return payload[-1] if payload else None
        value = value.removeprefix("GH_AppInstallation_")
        if len(value) > 20 or not value.isascii() or not value.isdecimal():
            return None
        value = int(value)
    return value if _positive_id(value) else None


def canonical_installation_node_id(
    reference, target_type, target_database_id
) -> str | None:
    installation_id = installation_id_from_reference(reference)
    if installation_id is None:
        return None
    payload = _reference_payload(reference)
    if (
        payload
        and len(payload) == 4
        and payload[1:3] != [target_type, target_database_id]
    ):
        return None
    try:
        return app_installation_node_id(
            installation_id, target_type, target_database_id
        )
    except ValueError:
        return None


def legacy_compact_installation_node_id(installation_id: int) -> str:
    """Recognize the earlier unqualified MessagePack collection format."""
    if not _positive_id(installation_id):
        raise ValueError("A positive numeric installation ID is required")
    return "AI_" + urlsafe_b64encode(msgpack.packb([1, installation_id])).decode(
        "ascii"
    ).rstrip("=")
