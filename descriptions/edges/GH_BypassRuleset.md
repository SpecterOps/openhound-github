# GH_BypassRuleset

## General Information

Records a configured bypass for a collected GitHub user, team, or App
registration. `bypass_mode` preserves GitHub's configured mode when available.
The actor still needs permission to perform the operation and remains subject to
other applicable rulesets and branch protection. Category-level and unresolved
actors are preserved in the ruleset's `bypass_actors` property when available.

## Edge Schema

| Source | Destination | Traversable |
| --- | --- | --- |
| `GH_App` | `GH_Ruleset` | `false` |
| `GH_Team` | `GH_Ruleset` | `false` |
| `GH_User` | `GH_Ruleset` | `false` |

## Diagram

```mermaid
graph LR
    app["GH_App"] -.->|GH_BypassRuleset| ruleset["GH_Ruleset"]
    team["GH_Team"] -.->|GH_BypassRuleset| ruleset
    user["GH_User"] -.->|GH_BypassRuleset| ruleset
```
