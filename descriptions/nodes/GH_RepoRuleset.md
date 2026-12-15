# GH_RepoRuleset

## General Information

Identifies a branch ruleset defined on a GitHub repository. The same node also
carries `GH_Ruleset`.

## Properties

See [GH_Ruleset](GH_Ruleset.md#properties) for the shared ruleset properties.
GitHub reports `Repository` in `source_type`.

## Diagram

```mermaid
graph LR
    repo["GH_Repository"] -.->|GH_Contains| rule["GH_RepoRuleset"]
    rule -.->|GH_AppliesTo| repo
```
