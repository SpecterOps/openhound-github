# GH_AppInstallation

## General Information

Represents a GitHub App installed on an organization or enterprise. Organization app installations have specific permissions and can be scoped to all repositories or a selection of repositories. Granted permissions are stored as `permission:access` arrays in `permissions_repository`, `permissions_organization`, `permissions_enterprise`, and `permissions_account`. For example, `contents:write` appears in `permissions_repository`.

GitHub supplies a flat permission dictionary. OpenHound classifies each key using an explicit GitHub permission-scope mapping, preserving unfamiliar keys in `permissions_unclassified`. Scope is determined by the permission key, not the installation target. Raw collected records retain their original `permissions` dictionary; the flat graph property is replaced by the scoped arrays. Previously collected data can be converted again without recollection. Existing imported flat properties may remain until the affected graph data is replaced or cleaned up.

Each installation is linked to its parent GH_App via a GH_InstalledAs edge. A non-traversable GH_CanAccess edge links the installation to its resolved organization or enterprise target. An organization installation does not gain access to the parent enterprise, and an enterprise installation does not gain access to child organizations or repositories through this edge. Organization installations with `repository_selection` set to `all` use one GH_CanAccess edge to the organization's repository/all GH_Scope; GH_ScopedTo edges enumerate the repositories in that reusable scope. For installations with `repository_selection` set to `selected`, the collector uses the enterprise organization-installation repositories API to enumerate the granted repositories when the enterprise installation has `Enterprise organization installations: read` or `Enterprise organization installation repositories: read`. If that permission is unavailable, selected repository edges are skipped.

Enterprise collection includes the authenticating collector app's installation, fetched independently of authentication discovery with `GET /enterprises/{enterprise}/installation`. It records granted enterprise permissions, timestamps, and suspension status, and is contained by `GH_Enterprise`. This is not a complete inventory of apps installed on the enterprise. Enterprise installations do not produce repository access edges. Parent app enrichment failures do not discard the installation.

`environment_slug` identifies the target account for both installation types. `target_type` distinguishes organization and enterprise targets. Older records using `org_login` or `enterprise_name` remain readable; these fields are no longer used for new installation context. Organization repository access is evaluated only for organization targets.

Active organization installations with granted `contents:write` receive traversable GH_CanCreateBranch paths to eligible repositories. All-repository access uses the organization's branch-creation scope; selected access and App-specific allowances use direct edges. These computed capabilities remain separate from non-traversable GH_CanAccess relationships.

Active installations with `administration:write` can edit repository protections. All-repository grants use a traversable `GH_CanEditProtection` edge to the organization's collected `repository/all` scope. A protected-branch edge is direct and also requires `contents:write` and a resolved protection rule.

Unsuspended organization installations granted
`organization_custom_org_roles:write` in `permissions_organization` receive
GH_WriteOrganizationCustomOrgRole to their target organization.

GH_CanReadSecretScanningAlert requires granted `secret_scanning_alerts:read`
or `:write` in `permissions_repository` and is limited to the unsuspended
organization installation’s repository selection. Human owner authority is not
required; enterprise installation targets do not gain organization alert access.

## Properties

| Property | Type | Description |
| --- | --- | --- |
| `name` | `string` | The node name used for matching and display. |
| `displayname` | `string` | The human-readable display name. |
| `environment_slug` | `string` | The organization login or enterprise slug of the installation target. |
| `environmentid` | `string` | The identifier of the GitHub environment where this node was collected. |
| `last_seen` | `datetime` | The timestamp when this node was last observed during collection. |
| `node_id` | `string` | Collector-derived `AI_` plus unpadded Base64url of MessagePack `[1, target_type, target_database_id, installation_id]`; also used as the graph node ID. |
| `id` | `integer` | The GitHub installation ID. |
| `app_id` | `integer` | The GitHub App's numeric ID (shared across all installations of the same app). |
| `app_slug` | `string` | The app's URL-friendly slug identifier. |
| `description` | `string` | The app's description. |
| `html_url` | `string` | URL to the app's GitHub page. |
| `access_tokens_url` | `string` | API URL to create installation access tokens. |
| `repositories_url` | `string` | API URL to list repositories accessible to this installation. |
| `repository_selection` | `string` | Whether the app has access to `all` repositories or `selected` repositories. |
| `target_type` | `string` | The target type of the installation (e.g., `Organization` or `Enterprise`). |
| `permissions_repository` | `list[string]` | Granted repository permissions as `permission:access` values. |
| `permissions_organization` | `list[string]` | Granted organization permissions as `permission:access` values. |
| `permissions_enterprise` | `list[string]` | Granted enterprise permissions as `permission:access` values. |
| `permissions_account` | `list[string]` | Granted account permissions as `permission:access` values. |
| `permissions_unclassified` | `list[string]` | Granted permissions whose keys are absent from the scope mapping; preserved without guessing a scope. |
| `events` | `list[string]` | Webhook events the app subscribes to. |
| `created_at` | `datetime` | When the app was installed. |
| `updated_at` | `datetime` | When the installation was last updated. |
| `suspended_at` | `datetime` | When the installation was suspended, if applicable. |
| `environment_name` | `string` | The name of the environment (GitHub organization or enterprise) where the app is installed. |

## Diagram

```mermaid
graph LR
    n0["GH_App"]
    n1["GH_AppInstallation"]
    n2["GH_Repository"]
    n3["GH_Scope"]
    n4["GH_Organization"]
    n0 -->|GH_InstalledAs| n1
    n1 -.->|GH_CanAccess| n2
    n1 -.->|GH_CanAccess| n3
    n1 -->|GH_CanCreateBranch| n2
    n1 -->|GH_CanCreateBranch| n3
    n1 -->|GH_CanEditProtection| n3
    n4 -.->|GH_Contains| n1
    n5["GH_Enterprise"]
    n5 -.->|GH_Contains| n1
```
