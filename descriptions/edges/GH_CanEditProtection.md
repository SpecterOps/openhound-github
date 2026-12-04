# GH_CanEditProtection

## General Information

This traversable edge represents the ability to edit repository-level branch or tag protections. A role emits the edge for repositories in scope when its own `permissions_repository` contains `edit_repo_protections`. Users and teams reach the grant through `GH_HasRole`, and roles that inherit the grant reach it through `GH_HasBaseRole`.

The branch-targeted edge requires effective `edit_repo_protections` and `write_repo_contents` on the same repository. A role can combine its own grants with inherited grants. When a base role already has both permissions, its descendants reach the edge through inheritance. The target branch's protection rule must resolve to a collected rule in the same repository.

The schema's **Composition** accordion chooses an Explore query based on the selected edge's source and target. It shows the underlying repository grant, role inheritance where applicable, and the owner's authority for PATs. For a branch target it also shows the protection rule.

### GitHub App installations

For an active all-repository installation, the collector emits one edge to the organization's collected `repository/all` scope. Traversable `GH_ScopedTo` edges carry that grant to each covered repository. Selected grants and older collections without the scope use direct repository edges. Protected-branch edges target the qualifying branches directly.

| Target | Installation grants | Branch evidence |
| --- | --- | --- |
| Repository | `administration:write` | — |
| Protected branch | `administration:write` and `contents:write` | The rule resolves to a collected rule in the same repository. |

The installation's own grants determine access. The repository's default branch does not need to be collected.

### Fine-grained PATs

The collector evaluates each repository covered by the token's all-repository or selected-repository grant. The token must be unexpired for either target.

| Target | Token grants | Effective owner permissions | Branch evidence |
| --- | --- | --- | --- |
| Repository | `administration:write` | `edit_repo_protections` | — |
| Protected branch | `administration:write` and `contents:write` | `edit_repo_protections` and `write_repo_contents` | The rule resolves to a collected rule in the same repository. |

The owner's permissions can come from direct role assignments, team assignments, or base-role inheritance. An unprotected branch or an unresolved protection rule yields no branch edge. The repository's default branch does not need to be collected.

### Classic PATs

For either target, the token must be active and unexpired, its recorded organization authorization must cover the repository, and it must have `repo` scope or `public_repo` scope for a confirmed public repository.

| Target | Effective owner permissions | Branch evidence |
| --- | --- | --- |
| Repository | `edit_repo_protections` | — |
| Protected branch | `edit_repo_protections` and `write_repo_contents` | The rule resolves to a collected rule in the same repository. |

The same role assignment and inheritance rules apply to classic PAT owners. The branch edge can target any branch with a resolved rule, including when the default branch was not collected.

## Edge Schema

| Source | Destination | Traversable |
| --- | --- | --- |
| `GH_AppInstallation` | `GH_Branch` | `true` |
| `GH_AppInstallation` | `GH_Repository` | `true` |
| `GH_AppInstallation` | `GH_Scope` | `true` |
| `GH_ClassicPersonalAccessToken` | `GH_Branch` | `true` |
| `GH_ClassicPersonalAccessToken` | `GH_Repository` | `true` |
| `GH_OrgRole` | `GH_Repository` | `true` |
| `GH_PersonalAccessToken` | `GH_Branch` | `true` |
| `GH_PersonalAccessToken` | `GH_Repository` | `true` |
| `GH_RepoRole` | `GH_Branch` | `true` |
| `GH_RepoRole` | `GH_Repository` | `true` |

## Diagram

```mermaid
graph LR
    n0["GH_OrgRole"]
    n1["GH_RepoRole"]
    n2["GH_Branch"]
    n3["GH_Repository"]
    n4["GH_AppInstallation"]
    n5["GH_PersonalAccessToken"]
    n6["GH_ClassicPersonalAccessToken"]
    n7["GH_Scope"]
    n0 -->|GH_CanEditProtection| n3
    n1 -->|GH_CanEditProtection| n2
    n1 -->|GH_CanEditProtection| n3
    n4 -->|GH_CanEditProtection| n2
    n4 -->|GH_CanEditProtection| n3
    n4 -->|GH_CanEditProtection| n7
    n7 -->|GH_ScopedTo| n3
    n5 -->|GH_CanEditProtection| n2
    n5 -->|GH_CanEditProtection| n3
    n6 -->|GH_CanEditProtection| n2
    n6 -->|GH_CanEditProtection| n3
```
