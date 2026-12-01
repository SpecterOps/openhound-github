"""Collector-owned secret-scanning identities scoped to numeric repositories."""

from base64 import urlsafe_b64encode
import logging

import msgpack


def secret_scanning_alert_node_id(repository_id: int, alert_id: int) -> str:
    """Encode version, repository database ID, and repository-local alert number."""
    for label, value in (("repository", repository_id), ("alert", alert_id)):
        if type(value) is not int or not 0 < value < 2**64:
            raise ValueError(f"Missing or invalid {label} ID")
    payload = msgpack.packb([1, repository_id, alert_id])
    return "SSA_" + urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def collected_secret_scanning_alert_node_id(
    repository_id: int | None, alert_id: int
) -> str | None:
    """Skip unidentifiable records rather than emitting placeholder identities."""
    try:
        if repository_id is None:
            raise ValueError("Missing repository ID")
        return secret_scanning_alert_node_id(repository_id, alert_id)
    except ValueError:
        logging.getLogger(__name__).warning(
            "Skipping secret-scanning alert with missing or invalid repository/alert ID",
            extra={"resource": "secret_scanning_alerts", "phase": "conversion"},
        )
        return None
