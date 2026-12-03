# GH_RepoRole

## General Information

Represents a repository-level permission role. Each repository has five default roles (Read, Write, Admin, Triage, Maintain) plus any custom repository roles defined at the organization level. Repo roles define what actions a user or team can perform on a specific repository. Default roles form an inheritance hierarchy (Triage -> Read, Maintain -> Write, Admin includes all), and custom roles inherit from one of the base roles.

`view_secret_scanning_alerts` in `permissions_repository` yields
GH_CanReadSecretScanningAlert only for alerts in this role’s repository.
Inherited authority continues through role inheritance; credential evaluation
resolves it from collected role definitions and assignments.

A direct `edit_repo_protections` grant is recorded in `permissions_repository`.
Follow `GH_CanEditProtection` to the repository or a qualifying protected branch.

## Properties

| Property | Type | Description |
| --- | --- | --- |
| `name` | `string` | The node name used for matching and display. |
| `displayname` | `string` | The human-readable display name. |
| `environmentid` | `string` | The identifier of the GitHub environment where this node was collected. |
| `last_seen` | `datetime` | The timestamp when this node was last observed during collection. |
| `node_id` | `string` | The stable identifier used as the OpenGraph node ID; this is the native GitHub node ID where available. |
| `short_name` | `string` | The short role name (e.g., `read`, `write`, `admin`, `triage`, `maintain`, or custom role name). |
| `repository_name` | `string` | The name of the repository this role belongs to. |
| `repository_id` | `string` | The node_id of the repository this role belongs to. |
| `environment_name` | `string` | The name of the environment (GitHub organization). |
| `type` | `string` | `default` for built-in roles or `custom` for custom repository roles. |
| `query_explicit_users` | `string` | Query for explicit users. |
| `query_explicit_teams` | `string` | Query for explicit teams. |
| `query_unrolled_members` | `string` | Query for unrolled members. |
| `query_repository_permissions` | `string` | Query for repository permissions. |

## Diagram

```mermaid
graph LR
    n0["GH_RepoRole"]
    n1["GH_Branch"]
    n2["GH_Environment"]
    n3["GH_Repository"]
    n4["GH_SecretScanningAlert"]
    n5["GH_Team"]
    n6["GH_User"]
    n0 -->|GH_CanEditProtection| n1
    n0 -->|GH_CanPwnRequest| n1
    n0 -.->|GH_CanWriteBranch| n1
    n0 -->|GH_CanDeployToEnvironment| n2
    n0 -->|GH_CanEditEnvironment| n2
    n0 -->|GH_HasBaseRole| n0
    n0 -->|GH_AdminTo| n3
    n0 -.->|GH_BypassBranchProtection| n3
    n0 -.->|GH_CanCreateBranch| n3
    n0 -->|GH_CanCreateEnvironment| n3
    n0 -->|GH_CanPwnRequest| n3
    n0 -.->|GH_DeleteAlertsCodeScanning| n3
    n0 -->|GH_CanEditProtection| n3
    n0 -.->|GH_ManageDeployKeys| n3
    n0 -.->|GH_ManageWebhooks| n3
    n0 -.->|GH_PushProtectedBranch| n3
    n0 -.->|GH_ReadRepoContents| n3
    n0 -.->|GH_RunOrgMigration| n3
    n0 -.->|GH_WriteRepoContents| n3
    n0 -.->|GH_WriteRepoPullRequests| n3
    n0 -->|GH_CanReadSecretScanningAlert| n4
    n5 -->|GH_HasRole| n0
    n6 -->|GH_HasRole| n0
```
