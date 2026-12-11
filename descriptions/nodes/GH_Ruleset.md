# GH_Ruleset

## General Information

Represents a GitHub branch ruleset and the collected repositories it applies to.
GitHub may define the ruleset on the repository or inherit it from its organization
or enterprise. The collector exports each ruleset once per collection.
Repository-defined and organization-defined rulesets also carry `GH_RepoRuleset`
and `GH_OrgRuleset` respectively. Query `GH_Ruleset` across all owner types.
`GH_Contains` identifies the repository or organization that defines the ruleset.
`GH_AppliesTo` identifies every collected repository where GitHub listed it.
`GH_ProtectedBy` links an active ruleset to each collected branch matching its ref conditions.
`GH_BypassRuleset` identifies collected actors that GitHub explicitly lists for bypass.

## Properties

| Property | Type | Description |
| --- | --- | --- |
| `node_id` | `string` | Native GitHub node ID. Conversion skips rulesets without one. |
| `github_id` | `integer` | Numeric ruleset ID from GitHub. |
| `github_node_id` | `string` | Native GitHub node ID. |
| `source`, `source_type` | `string` | Owner and level where GitHub defines the ruleset. |
| `target`, `enforcement` | `string` | Ruleset target and enforcement mode. |
| `repository_ids` | `list[string]` | Node IDs of the collected repositories where GitHub listed the ruleset. |
| `details_available` | `boolean` | Whether the detail request succeeded. |
| `conditions`, `rules` | `JSON string` | Matching conditions and rule definitions with their parameters. |
| `bypass_actors` | `JSON string` | Bypass definitions when GitHub returns them. An omitted field means visibility is unknown. |
| `bypass_actor_count` | `integer` | Number of configured bypass entries, from the visible REST list or GitHub GraphQL. Omitted when unavailable. |
| `created_at`, `updated_at` | `string` | GitHub timestamps when available. |

## Diagram

```mermaid
graph LR
    org["GH_Organization"]
    owner["GH_Repository"]
    rs["GH_Ruleset"]
    target["GH_Repository"]
    branch["GH_Branch"]
    app["GH_App"]
    team["GH_Team"]
    user["GH_User"]
    org -.->|GH_Contains| rs
    owner -.->|GH_Contains| rs
    rs -.->|GH_AppliesTo| target
    rs -.->|GH_ProtectedBy| branch
    app -.->|GH_BypassRuleset| rs
    team -.->|GH_BypassRuleset| rs
    user -.->|GH_BypassRuleset| rs
```
