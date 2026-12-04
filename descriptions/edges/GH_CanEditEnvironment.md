# GH_CanEditEnvironment

## General Information

The traversable `GH_CanEditEnvironment` edge indicates that a role or
credential can modify the configuration of a collected GitHub environment.
The collector emits a role edge when the role explicitly holds `admin_repo`
in `permissions_repository` and its grant covers the environment's repository.
Users and teams can reach the edge through `GH_HasRole`, and inheriting roles
can reach it through `GH_HasBaseRole`.

An active, unexpired classic PAT can edit a collected environment when it has
recorded authorization for the repository's organization and its owner has
effective `admin_repo` on that repository. The token must have `repo` scope
or `public_repo` scope for a confirmed public repository.

A fine-grained PAT can edit a collected environment when the token is
unexpired, its all-repository or selected-repository grant covers the
environment's repository, and it holds `administration:write` there. Its owner
must have effective `admin_repo` on that repository.

An unsuspended organization App installation can edit collected environments
in the repositories covered by its own all-repository or selected-repository
grant when that grant includes `administration:write`.

Open **Composition** on the edge to see the environment's repository and the
grant that covers it. For organization-wide grants, the query includes the
repository scope when collected. PAT queries also show the owner's role
authority and check token expiration at query time.

Environment editing is independent of contents-write access, branch collection,
and deployment policy. `GH_CanCreateEnvironment` covers workflow-driven
environment creation. `GH_CanDeployToEnvironment` covers deployment eligibility
under the modeled environment policy.

Editing an environment is security-relevant because environment configuration controls deployment protections such as required reviewers, self-review restrictions, wait timers, deployment branch policies, and the "allow administrators to bypass configured protection rules" setting. An attacker who can edit an environment may be able to weaken or remove those controls, making later deployment and secret access paths possible.

## Edge Schema

| Source | Destination | Traversable |
| --- | --- | --- |
| `GH_OrgRole` | `GH_Environment` | `true` |
| `GH_RepoRole` | `GH_Environment` | `true` |
| `GH_ClassicPersonalAccessToken` | `GH_Environment` | `true` |
| `GH_PersonalAccessToken` | `GH_Environment` | `true` |
| `GH_AppInstallation` | `GH_Environment` | `true` |

## Diagram

```mermaid
graph LR
    n0["GH_RepoRole"]
    n1["GH_Environment"]
    n2["GH_OrgRole"]
    n3["GH_ClassicPersonalAccessToken"]
    n4["GH_PersonalAccessToken"]
    n5["GH_AppInstallation"]
    n0 -->|GH_CanEditEnvironment| n1
    n2 -->|GH_CanEditEnvironment| n1
    n3 -->|GH_CanEditEnvironment| n1
    n4 -->|GH_CanEditEnvironment| n1
    n5 -->|GH_CanEditEnvironment| n1
```
