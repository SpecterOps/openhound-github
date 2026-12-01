"""Installation identity includes target type and numeric account identity."""

from base64 import urlsafe_b64decode, urlsafe_b64encode
import msgpack
import pytest
from openhound_github.app_installation_ids import (
    app_installation_node_id,
    canonical_installation_node_id,
    installation_id_from_reference,
)


def test_installation_identity_payload():
    node_id = app_installation_node_id(42, "Organization", 101)
    encoded = node_id.removeprefix("AI_")
    assert "=" not in node_id
    assert msgpack.unpackb(urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))) == [
        1,
        "Organization",
        101,
        42,
    ]
    assert node_id != app_installation_node_id(42, "Enterprise", 101)
    assert node_id != app_installation_node_id(42, "Organization", 102)


@pytest.mark.parametrize(
    "reference",
    [
        42,
        "42",
        "GH_AppInstallation_42",
        "AI_kgEq",
        app_installation_node_id(42, "Organization", 101),
    ],
)
def test_legacy_and_current_references_resolve_to_same_node(reference):
    assert installation_id_from_reference(reference) == 42
    assert canonical_installation_node_id(
        reference, "Organization", 101
    ) == app_installation_node_id(42, "Organization", 101)


@pytest.mark.parametrize(
    "value",
    [None, True, 0, -1, 2**64, "", "AI_invalid", "GH_AppInstallation_x", "4" * 5000],
)
def test_invalid_references_do_not_resolve(value):
    assert canonical_installation_node_id(value, "Organization", 101) is None


@pytest.mark.parametrize(
    "payload",
    [
        [2, 42],
        [1, "42"],
        [True, 42],
        [1, True],
        [1, 0],
        [1, 42, 3],
        [1, "User", 101, 42],
        [1, "Organization", None, 42],
    ],
)
def test_invalid_messagepack_payload_does_not_resolve(payload):
    encoded = urlsafe_b64encode(msgpack.packb(payload)).decode().rstrip("=")
    assert installation_id_from_reference("AI_" + encoded) is None


@pytest.mark.parametrize("value", [True, 0, -1, 2**64, "42", None])
def test_identity_requires_positive_numeric_ids(value):
    with pytest.raises(ValueError):
        app_installation_node_id(value, "Organization", 101)
    with pytest.raises(ValueError):
        app_installation_node_id(42, "Organization", value)


def test_scoped_reference_cannot_be_rebound_to_another_target():
    reference = app_installation_node_id(42, "Organization", 101)
    assert canonical_installation_node_id(reference, "Organization", 102) is None
    assert canonical_installation_node_id(reference, "Enterprise", 101) is None
