# GH_AppliesTo

## General Information

Links a ruleset to a collected GitHub repository that lists it as applicable.
The relationship records repository-level scope. The ruleset's ref conditions
determine which branches it targets within the repository.

## Edge Schema

| Source | Destination | Traversable |
| --- | --- | --- |
| `GH_Ruleset` | `GH_Repository` | `false` |

## Diagram

```mermaid
graph LR
    ruleset["GH_Ruleset"] -.->|GH_AppliesTo| repository["GH_Repository"]
```
