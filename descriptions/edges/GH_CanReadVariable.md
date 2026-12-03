# GH_CanReadVariable

## General Information

This edge represents authority to retrieve a GitHub Actions configuration
variable. Repository and deployment environment variables use the owning
repository as the authorization boundary. Organization variables can be read
through an organization grant or through a repository that receives them.
`GH_HasVariable` describes which repositories receive organization variables.

A role with `write_repo_contents` can read repository variables, deployment
environment variables, and organization variables shared with the repositories
covered by the grant. An organization role can also read variables directly
in its organization with `write_organization_actions_variables`. Role edges
originate at the role holding the permission. `GH_HasRole` and
`GH_HasBaseRole` carry access to assignees and inheriting roles.

### Classic personal access tokens

An active, unexpired classic PAT can read through a recorded authorized
organization. The `repo` scope requires the owner's effective
`write_repo_contents` permission on the repository and covers variables
defined there, its deployment environment variables, and organization
variables shared with it. Direct organization reads use `admin:org` and the
owner's effective `write_organization_actions_variables` permission. Both
routes can reach the same variable and produce one edge for that token.

The direct route uses the organization and variable name in the request.
GitHub documents an additional `repo` requirement for private repositories
without specifying how it applies to that organization-level route.
[GitHub Actions variables REST API](https://docs.github.com/en/rest/actions/variables#get-an-organization-variable)

### Fine-grained personal access tokens

An unexpired token can read repository variables and organization variables
shared with a covered repository when it has `actions_variables:read` or
`actions_variables:write`. Deployment environment variables use the
repository's `environments:read` or `environments:write` grant. Both routes
require the owner's effective `write_repo_contents` permission on the
repository. All-repository and selected-repository grants apply within the
token's organization.

Direct organization reads require `organization_actions_variables:read` or
`organization_actions_variables:write` and the owner's effective
`write_organization_actions_variables` permission. This route uses the
organization grant independently of repository selection.
[GitHub Actions variables REST API](https://docs.github.com/en/rest/actions/variables)

PAT expiration is checked at conversion and again when running the Composition
query. An imported edge can remain in pathfinding until the graph refresh
retires it.

### GitHub App installations

An unsuspended organization installation uses its own repository Variables,
Environments, or organization Variables grants. Repository-mediated reads
follow its all-repository or selected-repository coverage. Direct organization
reads use the installation's organization Variables grant.

An all-repositories installation with repository Variables access and either
`administration:write` or `repository_creation:write` can also reach a nonempty
organization-variable scope when the collected organization-wide creation
policy permits a repository of the required visibility. The new repository
receives variables according to the scope's visibility.
[Create an organization repository](https://docs.github.com/en/enterprise-cloud@latest/rest/repos/repos#create-an-organization-repository),
[Restricting repository creation in an organization](https://docs.github.com/en/organizations/managing-organization-settings/restricting-repository-creation-in-your-organization)

An individual read targets the variable's existing node ID. Variables with the
same name at different scopes have distinct IDs.

For the repository-creation route, the organization owners role reaches each
nonempty all-repositories or private/internal variable scope. The organization
members role reaches the all-repositories scope if policy permits it to create
a repository of any visibility. It reaches the private/internal scope if policy
permits it to create a private or internal repository. `GH_ScopedTo` connects
each scope to its variables. Selected variables require an explicit grant to
the new repository.

Open **Composition** on the edge to inspect the supporting access in Explore.
The query shows the repository or organization grant, the token owner's roles
where applicable, or the repository-creation path to a variable scope.

## Edge Schema

| Source | Destination | Traversable |
| --- | --- | --- |
| `GH_OrgRole`, `GH_RepoRole`, `GH_ClassicPersonalAccessToken`, `GH_PersonalAccessToken`, or `GH_AppInstallation` | `GH_RepoVariable`, `GH_EnvironmentVariable`, or `GH_OrgVariable` | `true` |
| `GH_OrgRole` or `GH_AppInstallation` | `GH_Scope` | `true` |

## Diagram

```mermaid
graph LR
    actor["GitHub role or credential"] -->|GH_CanReadVariable| variable["GH_Variable"]
    creator["Qualifying repository creator"] -->|GH_CanReadVariable| scope["GH_Scope"]
    scope -->|GH_ScopedTo| orgVariable["GH_OrgVariable"]
```
