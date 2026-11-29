# GH_CanAssignSelf

## General Information

The traversable GH_CanAssignSelf edge represents the ability of holders of a
source role to assign themselves the target role. Currently, only the built-in
enterprise owners role receives this edge, targeting built-in organization
owners and members roles within that same enterprise.

This capability changes the acting enterprise owner's organization affiliation.
It does not grant the ability to assume custom organization roles, assign other
users, or create a temporary authentication session. Switching to unaffiliated
status removes organization access and is not represented by an edge.

These are potential access paths. Existing role assignments remain GH_HasRole
edges, and Effective Members queries do not include GH_CanAssignSelf. Targets
require collected organization role definitions and a known parent database ID;
enterprise-discovered organization stubs alone do not produce target roles.

## Edge Schema

| Source | Destination | Traversable |
| --- | --- | --- |
| `GH_EnterpriseRole` (built-in owners) | `GH_OrgRole` (built-in owners or members) | `true` |

## Diagram

```mermaid
graph LR
    user["GH_User"] -->|GH_HasRole| enterprise["GH_EnterpriseRole: owners"]
    enterprise -->|GH_CanAssignSelf| owners["GH_OrgRole: owners"]
    enterprise -->|GH_CanAssignSelf| members["GH_OrgRole: members"]
```
