"""Custom organization role management derived from normalized grant properties."""

from datetime import datetime, timezone
from typing import Literal

from openhound.core.models.entries_dataclass import Edge, EdgePath, EdgeProperties

from openhound_github.kinds import edges as ek
from openhound_github.models.role_permissions import role_permission_properties
from openhound_github.models.role_permissions import split_role_permissions


ROLE_PERMISSION = "write_organization_custom_org_role"
FINE_GRAINED_PERMISSION = "organization_custom_org_roles:write"
PermissionModel = Literal["role", "fine_grained", "classic"]


def organization_role_permission_properties(
    lookup, *, name, org_login, permissions, synthesized, predefined=False
):
    """Use one projection for exported roles and PAT owner authorization."""
    targets, owner_permissions = lookup.role_permission_catalog(org_login)
    # This action is also checked against repository actors. Its organization
    # role meaning must not be inferred from the repository catalog entry.
    targets = {**targets, "manage_security_products": "Organization"}
    result = role_permission_properties(
        name,
        "Organization",
        permissions,
        synthesized=synthesized,
        permission_targets=targets,
        organization_owner_permissions=owner_permissions,
    )
    baseline = set()
    if predefined and name in {"owners", "security_manager"}:
        baseline.add("manage_security_products")
        if name == "security_manager":
            baseline.update({"view_secret_scanning_alerts", "resolve_secret_scanning_alerts"})
    for key, values in split_role_permissions(baseline, permission_targets=targets).items():
        if key in result and values:
            result[key] = sorted(set(result[key] or ()) | set(values))
    return result


def has_custom_org_role_write(grants, permission_model: PermissionModel) -> bool:
    required = {
        "role": ROLE_PERMISSION,
        "fine_grained": FINE_GRAINED_PERMISSION,
        "classic": "admin:org",
    }[permission_model]
    return required in (grants or ())


def unexpired(*expirations: datetime | None) -> bool:
    now = datetime.now(timezone.utc)
    return all(
        expiration is None
        or (
            expiration
            if expiration.tzinfo is not None
            else expiration.replace(tzinfo=timezone.utc)
        )
        > now
        for expiration in expirations
    )


def owner_can_write_custom_org_roles(lookup, owner_node_id, org_node_id) -> bool:
    if not owner_node_id or not org_node_id:
        return False
    return any(
        has_custom_org_role_write(properties["permissions_organization"], "role")
        for properties in lookup.organization_role_permissions_for_user(
            owner_node_id, org_node_id
        )
    )


def custom_org_role_write_edges(
    *,
    principal_node_id,
    org_node_id,
    grants,
    permission_model: PermissionModel,
    active: bool,
    authorized: bool,
):
    """Emit one capability from grant properties, never from supporting edges."""
    if (
        principal_node_id
        and org_node_id
        and active
        and authorized
        and has_custom_org_role_write(grants, permission_model)
    ):
        yield Edge(
            kind=ek.WRITE_ORGANIZATION_CUSTOM_ORG_ROLE,
            start=EdgePath(value=principal_node_id, match_by="id"),
            end=EdgePath(value=org_node_id, match_by="id"),
            properties=EdgeProperties(traversable=True),
        )
