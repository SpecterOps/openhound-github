# GH_WriteOrganizationCustomOrgRole

## General Information

This traversable edge represents the ability to create, update, or delete custom
organization role definitions in the target organization. It does not imply
assignment of the actor to any role, modification of built-in roles, or a
guaranteed self-escalation path.

Evaluation uses the same normalized permission properties exported on nodes:

- Organization roles require `write_organization_custom_org_role` in
  `permissions_organization`, including known collected owner baselines.
- Unsuspended organization App installations require
  `organization_custom_org_roles:write` in `permissions_organization`.
- Unexpired fine-grained PATs require that same fine-grained permission and
  their owner's underlying organization-role authority.
- Active, unexpired classic PATs require `admin:org` in their existing `scopes`
  and owner authority in each recorded authorized organization.

The shared `has_organization_permission` resolver checks PAT owner authority
through collected user membership, direct organization role assignments, and team
assignments including parent-team membership. Role
permissions use the same per-organization catalogs and fallback definitions as
exported role properties. Missing owner authority does not grant access.
Organization role `base_role` values refer to repository roles and do not add
organization permissions. No capability or scope edge is read to make this
decision. Pending PAT requests and App registration permission declarations do
not grant this capability.

The organization target also describes creation of role definitions that do not
yet have graph nodes. The edge reflects collected grants and authorization
evidence, not a live API test or evaluation of every GitHub policy or network
restriction.

## Edge Schema

| Source | Destination | Traversable |
| --- | --- | --- |
| `GH_OrgRole` | `GH_Organization` | `true` |
| `GH_AppInstallation` | `GH_Organization` | `true` |
| `GH_PersonalAccessToken` | `GH_Organization` | `true` |
| `GH_ClassicPersonalAccessToken` | `GH_Organization` | `true` |

## Diagram

```mermaid
graph LR
    n0["GH_OrgRole"]
    n1["GH_Organization"]
    n0 -->|GH_WriteOrganizationCustomOrgRole| n1
    app["GH_AppInstallation"] -->|GH_WriteOrganizationCustomOrgRole| n1
    pat["GH_PersonalAccessToken"] -->|GH_WriteOrganizationCustomOrgRole| n1
    classic["GH_ClassicPersonalAccessToken"] -->|GH_WriteOrganizationCustomOrgRole| n1
```
