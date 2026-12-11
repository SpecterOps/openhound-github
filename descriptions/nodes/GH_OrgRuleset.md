# GH_OrgRuleset

## General Information

Identifies a branch ruleset defined on a GitHub organization. The same node
also carries `GH_Ruleset`, including when it applies to multiple repositories.

## Properties

See [GH_Ruleset](GH_Ruleset.md#properties) for the shared ruleset properties.
GitHub reports `Organization` in `source_type`.

## Diagram

```mermaid
graph LR
    org["GH_Organization"] -.->|GH_Contains| rule["GH_OrgRuleset"]
    rule -.->|GH_AppliesTo| repo["GH_Repository"]
```
