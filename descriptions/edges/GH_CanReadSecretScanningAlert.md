# GH_CanReadSecretScanningAlert

## General Information

This traversable edge indicates that a role or credential can read a specific
secret-scanning alert, including its exposed secret. The existing GH_ValidToken
relationship can continue the path to a user when applicable.

Evaluation uses normalized permission properties and collected resource scope,
not GH_ViewSecretScanningAlerts or other permission/capability edges. Organization
roles with `manage_security_products` in `permissions_organization` can read all
collected alerts in their organization. Roles with `view_secret_scanning_alerts`
in `permissions_repository` can read alerts only in the repository set represented
by their GH_CanAccess / GH_Scope relationships. Repository roles target one
repository; organization repository permissions apply across that organization.
Scope resolution reads the corresponding collected metadata, independently of
graph generation order. Alert IDs with conflicting ownership that repository
inventory cannot resolve are omitted from inference and graph export.

Predefined owners and Security Manager roles export the verified organization
security baseline even when an API permission list is empty. Security Manager
also exports repository alert read and resolution permissions. Custom roles with
matching names receive no baseline. `manage_security_products` remains a
repository action on repository roles; its organization-role check has organization
scope. Repository base-role inheritance remains represented by role relationships.

## Credential access

- App installations require `secret_scanning_alerts:read` or `:write` in
  `permissions_repository`. Alerts must belong to their granted repository
  selection. Suspended and enterprise-targeted installations receive no path.
- Fine-grained PATs require the same permission and repository selection, further
  intersected with their owner's effective alert authority. Owner authority uses
  collected user/team assignments, including native enterprise-team memberships,
  and role inheritance; organization-wide
  security authority and scoped repository alert authority are alternative paths.
- Classic PATs require `repo` or `security_events`, or `public_repo` for public
  repositories only, and owner authority in recorded authorized organizations.
  Public-only explanations use the alert’s reconciled `repository_private`
  property, so a separately imported repository node is not required.
  The GHES 3.14 enterprise-list path additionally requires recorded enterprise
  authorization and membership, with organization results limited to predefined
  owner/Security Manager authority. Confirmed personally owned collected alerts
  can also qualify through that path. Unknown personal-repository eligibility
  does not grant access.

Expired tokens, inactive classic tokens, pending PAT requests, and unresolved
owner authority receive no credential path. Enterprise membership or the API
reference payload's `permissionless_access_declared` flag alone does not grant
access. The enterprise route is not used for App or fine-grained tokens.
Composition queries compare the current time with the earliest collected token
expiration, including both fine-grained expiration fields, in addition to recorded
state. They explain the collected grant rather than re-querying GitHub.

Every edge is marked `composed: true` and `traversable: true` and includes a
`reason` and `query_composition`. Role queries show permission properties and
resource scope using `organization_security_products` or
`scoped_repository_alert_permission`. Installation queries show the granted
repository permission and installation scope. PAT queries additionally show
ownership, unrolled role assignments/inheritance, and the owner's permission
properties and resource scope. Enterprise classic queries show enterprise
membership and authorization plus the eligible organization role or personal
ownership evidence. Composition queries explain the collected graph evidence;
expiration is evaluated during conversion. No query relies on the computed read
edge or legacy permission edges.
Duplicate raw alert records are collapsed for credential capabilities. No alert
update capability is implied by the read edge, and no alert secret value is loaded
by the authorization evaluator.

These rules reflect collected authority, not a live API check or evaluation of
every network, licensing, and organization policy restriction. Product/version
differences should be validated before extending endpoint mappings.

## Edge Schema

| Source | Destination | Traversable |
| --- | --- | --- |
| `GH_OrgRole` | `GH_SecretScanningAlert` | `true` |
| `GH_RepoRole` | `GH_SecretScanningAlert` | `true` |
| `GH_AppInstallation` | `GH_SecretScanningAlert` | `true` |
| `GH_PersonalAccessToken` | `GH_SecretScanningAlert` | `true` |
| `GH_ClassicPersonalAccessToken` | `GH_SecretScanningAlert` | `true` |

## Diagram

```mermaid
graph LR
    n0["GH_OrgRole"]
    n1["GH_SecretScanningAlert"]
    n2["GH_RepoRole"]
    n0 -->|GH_CanReadSecretScanningAlert| n1
    n2 -->|GH_CanReadSecretScanningAlert| n1
    app["GH_AppInstallation"] -->|GH_CanReadSecretScanningAlert| n1
    pat["GH_PersonalAccessToken"] -->|GH_CanReadSecretScanningAlert| n1
    classic["GH_ClassicPersonalAccessToken"] -->|GH_CanReadSecretScanningAlert| n1
```
