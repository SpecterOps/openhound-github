# GH_ProtectedBy

## General Information

The non-traversable `GH_ProtectedBy` edge links a classic branch protection rule or an active ruleset to a specific branch it governs. Ruleset edges use the collected repository scope and matching ref conditions. The existing branch capability calculations use classic branch protection data.

## Edge Schema

| Source | Destination | Traversable |
| --- | --- | --- |
| `GH_BranchProtectionRule` | `GH_Branch` | `false` |
| `GH_Ruleset` | `GH_Branch` | `false` |

## Diagram

```mermaid
graph LR
    n0["GH_BranchProtectionRule"]
    n1["GH_Branch"]
    rs["GH_Ruleset"]
    n0 -.->|GH_ProtectedBy| n1
    rs -.->|GH_ProtectedBy| n1
```
