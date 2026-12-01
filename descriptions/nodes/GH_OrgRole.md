# GH_OrgRole

## General Information

Represents an organization-level role such as Owner, Member, or a custom organization role. Org roles define what permissions a user or team has at the organization level. The Owner and Member roles are default (built-in), while custom roles inherit from a base role and can have additional permissions.

The `owners` role and predefined `app_manager` role receive composed GH_CanManageApp edges to registrations owned by their organization. The raw `source` field identifies predefined API roles even when older collections label their `type` as `custom`. Matching names on custom roles do not establish App management.

Custom organization role management is derived from normalized
`permissions_organization` and emits GH_WriteOrganizationCustomOrgRole to the
organization, including when the permission comes from a collected owner baseline.

Built-in owners and members roles can receive incoming GH_CanAssignSelf edges
from their enterprise's built-in owners role. Those edges represent the ability
to change one's own organization affiliation, and do not add existing or
effective members to this role.

Secret-scanning access uses `manage_security_products` in
`permissions_organization` for organization-wide alerts, or scoped
`view_secret_scanning_alerts` in `permissions_repository`. Verified predefined
owners and Security Manager roles expose their security baseline even when raw
API grants are empty. Custom roles with matching names receive no baseline.

## Properties

| Property | Type | Description |
| --- | --- | --- |
| `name` | `string` | The node name used for matching and display. |
| `displayname` | `string` | The human-readable display name. |
| `environmentid` | `string` | The identifier of the GitHub environment where this node was collected. |
| `last_seen` | `datetime` | The timestamp when this node was last observed during collection. |
| `node_id` | `string` | The stable identifier used as the OpenGraph node ID; this is the native GitHub node ID where available. |
| `short_name` | `string` | The short display name of the role (e.g., `Owners`, `Members`, or the custom role name). |
| `type` | `string` | `default` for built-in roles (Owner, Member) or `custom` for custom organization roles. |
| `source` | `string` | Raw GitHub role source; `Predefined` identifies built-in API roles. |
| `environment_name` | `string` | The name of the environment (GitHub organization). |
| `query_explicit_members` | `string` | Query for explicit members. |
| `query_unrolled_members` | `string` | Query for unrolled members. |
| `query_org_permissions` | `string` | Query for org permissions. |
| `query_repo_permissions` | `string` | Query for repo permissions. |

## Diagram

```mermaid
graph LR
    n0["GH_OrgRole"]
    n1["GH_OrgRunnerGroup"]
    n2["GH_OrgSecret"]
    n3["GH_Organization"]
    n4["GH_Scope"]
    n5["GH_SecretScanningAlert"]
    n6["GH_Team"]
    n7["GH_User"]
    n0 -->|GH_HasBaseRole| n0
    n0 -->|GH_CanCreateRepositoryWithRunnerAccess| n1
    n0 -.->|GH_AddCollaborator| n3
    n0 -.->|GH_CanCreateInternalRepositories| n3
    n0 -.->|GH_CanCreatePrivateRepositories| n3
    n0 -.->|GH_CanCreatePublicRepositories| n3
    n0 -.->|GH_CanCreateRepositories| n3
    n0 -.->|GH_CreateTeam| n3
    n0 -.->|GH_InviteMember| n3
    n0 -.->|GH_ResolveSecretScanningAlerts| n3
    n0 -.->|GH_TransferRepository| n3
    n0 -.->|GH_ViewSecretScanningAlerts| n3
    n0 -->|GH_CanReadSecret| n4
    n4 -->|GH_ScopedTo| n2
    n0 -->|GH_CanReadSecretScanningAlert| n5
    n3 -.->|GH_Contains| n0
    n6 -->|GH_HasRole| n0
    n7 -->|GH_HasRole| n0
```
