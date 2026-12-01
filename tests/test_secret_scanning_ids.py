"""Secret scanning IDs are stable numeric repository/alert pairs."""

from base64 import urlsafe_b64decode
from datetime import datetime, timezone

import msgpack
import pytest

from openhound_github.models.secret_scanning_alert import SecretScanningAlert
from openhound_github.secret_scanning_ids import (
    collected_secret_scanning_alert_node_id,
    secret_scanning_alert_node_id,
)


def test_secret_scanning_id_has_versioned_messagepack_payload():
    node_id = secret_scanning_alert_node_id(1180186150, 1)
    assert node_id.startswith("SSA_")
    encoded = node_id.removeprefix("SSA_")
    assert "=" not in encoded
    payload = msgpack.unpackb(urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    assert payload == [1, 1180186150, 1]


def test_secret_scanning_ids_are_repository_scoped_and_deterministic():
    assert secret_scanning_alert_node_id(100, 1) == secret_scanning_alert_node_id(
        100, 1
    )
    assert (
        len(
            {
                secret_scanning_alert_node_id(100, 1),
                secret_scanning_alert_node_id(101, 1),
                secret_scanning_alert_node_id(100, 2),
            }
        )
        == 3
    )


@pytest.mark.parametrize("value", [None, 0, -1, True, 1.5, "123", 2**64])
@pytest.mark.parametrize("index", [0, 1])
def test_invalid_identity_components_never_get_placeholder_ids(value, index, caplog):
    values = [100, 1]
    values[index] = value
    with pytest.raises(ValueError):
        secret_scanning_alert_node_id(*values)
    assert collected_secret_scanning_alert_node_id(*values) is None
    assert any(
        getattr(record, "phase", None) == "conversion" for record in caplog.records
    )


def test_alert_graph_identity_and_exposed_number_use_the_shared_factory():
    alert = SecretScanningAlert(
        number=27,
        created_at=datetime.now(timezone.utc),
        url="https://api.example.test/alerts/27",
        html_url="https://example.test/alerts/27",
        state="open",
        secret_type="test",
        org_login="acme",
        repository=dict(
            id=100,
            node_id="NATIVE_REPOSITORY",
            name="before",
            full_name="acme/before",
            private=True,
            owner=dict(id=1, node_id="ORG", type="Organization", login="acme"),
        ),
    )
    node = alert.as_node
    assert node.id == node.properties.node_id == secret_scanning_alert_node_id(100, 27)
    assert node.properties.alert_id == 27
    alert.repository.name = "after"
    alert.repository.full_name = "another-org/after"
    alert.repository.node_id = "NEW_NATIVE_ENCODING"
    assert alert.node_id == node.id
