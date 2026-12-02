# GH_HasBaseRole

## General Information

The traversable GH_HasBaseRole edge represents role inheritance within the GitHub permission hierarchy. Organization roles can inherit through an organization-wide base role such as `all_repo_admin`, which links to the base role on each repository. When the organization-wide role is unavailable, the organization role links directly to the collected repository base roles in that organization. A custom repository role can also inherit from another role on the same repository.

## Edge Schema

| Source | Destination | Traversable |
| --- | --- | --- |
| `GH_OrgRole` | `GH_OrgRole` | `true` |
| `GH_OrgRole` | `GH_RepoRole` | `true` |
| `GH_RepoRole` | `GH_RepoRole` | `true` |

## Diagram

```mermaid
graph LR
    n0["GH_OrgRole"]
    n1["GH_RepoRole"]
    n0 -->|GH_HasBaseRole| n0
    n0 -->|GH_HasBaseRole| n1
    n1 -->|GH_HasBaseRole| n1
```
