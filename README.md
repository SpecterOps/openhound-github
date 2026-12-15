<p align="center">
  <a href="https://specterops.io" target="_blank">
    <img alt="A project powered by SpecterOps - Creators of BloodHound" src="https://raw.githubusercontent.com/SpecterOps/OpenHound/refs/heads/main/.github/GitHub-Header.png" width="100%" style="max-width: 100%;">
  </a>
</p>

<h4 align="center">
  Github collector for OpenHound
</h4>

<!-- Standard shields, please do not remove -->
<p align="center">
  <a href="https://slack.specterops.io"><img src="https://custom-icon-badges.demolab.com/badge/Slack-BloodHound%20Gang-4A154B?logo=slack&logoColor=fff" alt="Slack"/></a>
  <a href="https://reddit.com/r/SpecterOpsCommunity"><img src="https://img.shields.io/badge/Reddit-r/SpecterOpsCommunity-FF4500?logo=reddit&logoColor=white" alt="SpecterOps on Reddit"/></a>
  <a href="https://github.com/specterops"><img src="https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fspecterops%2F.github%2Fmain%2Fconfig%2Fshield.json&style=flat" alt="Sponsored by SpecterOps"/></a>
</p>


<p align="center">
  <a href="https://x.com/SpecterOps"><img src="https://img.shields.io/twitter/follow/SpecterOps?style=social" alt="@SpecterOps on Twitter"/></a>
  <a href="https://www.linkedin.com/company/specterops/"><img src="https://custom-icon-badges.demolab.com/badge/LinkedIn-0A66C2?logo=linkedin-white&logoColor=fff" alt="Connect on LinkedIn"/></a>
  <a href="https://infosec.exchange/@specterops"><img src="https://img.shields.io/mastodon/follow/109314317500800201?domain=https%3A%2F%2Finfosec.exchange&style=social" alt="Connect on Mastodon"/></a>
</p>

---

## About

OpenHound is a standardized framework for building and running OpenGraph collectors and converters. It is built in
Python and powered by the [Data Load Tool (DLT)](https://dlthub.com/docs/intro) library, giving you a consistent
workflow to collect, process, and convert data from any source into BloodHound-compatible graphs.

The openhound-github extension collects resources from Github organizations and transforms these into useable nodes and
edges for
BloodHound.

### Version 0.23.0

This release adds enterprise OIDC providers and external identities, collects the
authenticating GitHub App's enterprise installation metadata, and corrects Tier
Zero role matching and expired-token filtering.

### GitHub App JWT issuer

Enterprise GitHub App credentials accept either `client_id` or `app_id` as the
JWT issuer. When both are configured, `client_id` is preferred. At least one
identifier must be supplied together with `key_path` and `enterprise_name`.

### GitHub Enterprise Server endpoints

GitHub.com is the default deployment and does not require endpoint configuration.
To collect from GitHub Enterprise Server, set both API endpoints in `config.toml`:

```toml
[sources.github]
rest_api_url = "https://ghe.example/api/v3"
graphql_url = "https://ghe.example/api/graphql"
```

Both values must be provided together when overriding the GitHub.com defaults.
Endpoint URLs must use HTTPS and share the same origin. GitHub App
`credentials.api_uri` may override only the path on that same origin.

### GraphQL repository batch size

Repository metadata is queried in batches of 50 repositories by default. Override
this in `.dlt/config.toml`:

```toml
[sources.github]
graphql_repository_batch_size = 50
```

Or set `SOURCES__GITHUB__GRAPHQL_REPOSITORY_BATCH_SIZE`. The setting accepts integers
from 1 to 100 and controls repositories per request. Gateway failures split batches larger than 25.
At 25 or fewer repositories, two retries wait 1–2 seconds and 15 seconds before
further splitting isolates failures. Unresolved repositories are logged and
collection continues with the remaining batches.

### Initial branches per repository

The initial GraphQL query fetches up to 50 branches per repository by default.
Set `graphql_initial_branch_count` in `.dlt/config.toml`, or use
`SOURCES__GITHUB__GRAPHQL_INITIAL_BRANCH_COUNT`, to choose a value from 1 to 100:

```toml
[sources.github]
graphql_repository_batch_size = 50
graphql_initial_branch_count = 10
```

This setting changes the initial query size, not the total branches collected.
Remaining branches are fetched in pages of 100. GitHub-reported branch totals
and branch protection rule discovery are preserved.

Start with 50. Try 25 or 10 if initial repository queries repeatedly time out or
need splitting, particularly when many repositories have numerous branches.
Smaller initial limits reduce query payloads but add overflow requests; branch
collection and protection-rule discovery currently fetch overflow separately.
A larger limit can help when overflow requests dominate and initial queries
already succeed reliably. Compare elapsed time, gateway failures, and per-repository
completeness on the same inventory, changing one setting at a time. Total branch
count alone does not determine the best value.

### Repository batch diagnostics

At INFO level, repository GraphQL collection logs a summary for each organization:
requested, emitted, and unresolved repository counts; initial batches that succeeded
on the first attempt, recovered, or remained incomplete; batch attempts, failed
attempts, splits, and cumulative request time. A batch with any unresolved repository
is counted as incomplete even if some of its repositories recovered.

For request membership and timings, temporarily enable DEBUG logging in
`.dlt/config.toml`:

```toml
[runtime]
log_level = "DEBUG"
log_cli_level = "DEBUG"
```

DEBUG records include organization, original batch number, attempt number,
repository IDs/names, configured initial branch count, HTTP status, request duration,
and returned/unresolved counts. The new diagnostics omit credentials, query text,
and response bodies. DEBUG also enables verbose output from other components.

Batch attempts count calls to the HTTP client; internal HTTP retries may make
additional network requests. Request duration includes those internal retries and
waits but excludes delays between batch retries, overflow requests, normalization,
and output writing. The organization summary is emitted when its batch iterator
finishes; an interrupted collection may have no summary.

### Request timeouts and retries

REST and GraphQL collection requests use a 10-second connection timeout and a
30-second read timeout. Transient HTTP 5xx errors, connection failures, and
timeouts share a limit of three attempts (the initial attempt plus two retries).
Adaptive GraphQL pagination shares that limit across page sizes: HTTP 502/504
responses trigger smaller-page attempts instead of a new retry budget. Gateway
failures at the smallest page size receive up to two additional attempts with
1–2-second and 15-second delays.

Organization team pagination uses team page sizes of 100, 50, and 25 for this
recovery, retaining the failed cursor until a page succeeds. Already emitted
teams are retained, and member pagination beyond the first 100 members continues
independently. An unrecovered team page logs a collection gap with the
organization, cursor, final page size, and emitted team count before collection
continues with the next organization.

After retries are exhausted, existing resource handlers log the failure and
continue with unaffected scopes. Already emitted records are retained, but the
affected scope may be incomplete. Resources that require all pages before
emitting records retain that behavior.

Workflow collection skips `dynamic/` paths. Missing workflow files are logged
and skipped without passing failed items to job or step parsing.

Rate-limit responses and GitHub App token refresh retain their existing retry
handling and do not consume the transient-failure budget. These timeouts are
not an overall request deadline. App authentication requests and credential
inventory CSV downloads retain their separate timeout settings.

### Branch protection allowance recovery

Branch protection actors are collected through GraphQL. If GitHub returns a
partial error for push or pull-request bypass allowances, the collector retrieves
REST protection details for a representative branch of the affected rule. It
merges users, teams, and apps with successfully collected GraphQL actors,
deduplicating identities and retaining the rest of the rule. Successful GraphQL
responses do not trigger this additional request. Failed or incomplete recovery
logs an explicit allowance collection gap while preserving known actors.

### Branch creation eligibility

Branch creation preprocessing separates shared repository eligibility from
actor-specific bypasses. Restrictions on exact branch names or literal namespaces
such as `release/*`, and substring patterns such as `*protections_test*`, leave
other names available. Broad creation restrictions and
unrecognized patterns exclude shared eligibility; role bypasses are evaluated
separately. A collected default branch is required, and unresolved protection-rule
references exclude shared eligibility. This conservative check uses collected
classic branch protections, does not resolve overlapping-rule precedence, and
does not evaluate rulesets or prove that the protection inventory is complete.

Active organization App installations with granted `contents:write` receive
traversable `GH_CanCreateBranch` paths. All-repository installations use a shared
`GH_Scope` (`scope_type=repository_branch_creation`, `scope=unrestricted`) with
`GH_ScopedTo` membership; selected grants and qualifying App push allowances use
direct repository edges. Empty scopes receive no capability edge. Older
collections without the scope record use direct repository edges instead.
Archived or disabled repositories are excluded. Repository access scopes retain
their existing meaning, and no branch-write or deployment capability is implied.

### Branch ruleset inventory

Branch ruleset inventory is collected for repositories with a positive
`branch_ruleset_count`, including rulesets inherited from a parent organization or
enterprise. A ruleset carries `GH_Ruleset` and, when the source is a repository
or organization, also carries `GH_RepoRuleset` or `GH_OrgRuleset` respectively.
Ruleset nodes record the applicable repository IDs and preserve
conditions, rules, and bypass actors as JSON properties when available. GitHub
may omit bypass actors depending on the caller's permissions. In that case,
the collector uses repository-scoped GraphQL to request `bypass_actor_count`.
The count can be available while actor identities are hidden. `GH_Contains`
identifies the collected repository or organization that defines the policy.
`GH_AppliesTo` links the ruleset to each repository returned by GitHub after that
repository's ruleset listing completes. Conversion omits a ruleset when its
collected summaries or details disagree on its update timestamp. Recollect
and update the extension schema to see rulesets in BloodHound. Conversion matches
active ruleset ref conditions against collected branches and exports
`GH_ProtectedBy` edges. `GH_BypassRuleset`
records configured bypasses for resolved users, teams, and GitHub Apps and
preserves the bypass mode. Category-level and unresolved actors remain in the
ruleset's `bypass_actors` property when GitHub provides it.

### Fine-grained PAT identities

PATs, PAT requests, and their repository-access edges are skipped with a warning
when the collected organization has no usable numeric database ID. No substitute
identity is generated. Correct the organization inventory and rerun
preprocess/convert to recover these objects.

Selected-request repository listings are buffered per request. If pagination
fails, the collector logs the organization and request ID and retains the fetched
rows with `repository_listing_complete: false`. Successful listings use `true`;
older records have unknown completeness. This flag is also retained on the
request's repository-access edges. A failed listing does not abort other requests.

Active fine-grained PATs with `contents:write` can receive `GH_CanCreateBranch`
edges capped by their owner's existing effective repository-role capabilities.
Token repository selection is intersected with direct, team, and organization
role authority. Shared branch-creation scopes require owner authority over every
member; partial access uses direct repository edges. Pending requests and expired
tokens receive no active capabilities. Re-run preprocessing before conversion
to load selected PAT repository grants into the lookup.

PAT nodes use `PAT_<payload>` and PAT requests use `PATR_<payload>`, where the
payload is unpadded URL-safe Base64 of MessagePack `[1, organization_database_id,
grant_id]` or `[1, organization_database_id, request_id]`, respectively. These
are collector-owned identifiers. Both use their respective API record's `id`,
not `token_id`. Organization IDs come from collected numeric `database_id` values.

Existing collections can be reused when their organization database IDs are present;
missing numeric identity data requires recollection. Conversion fails rather
than inventing an ID from missing data. Generate a fresh graph output and remove
the old `GH_PAT_*` / `GH_PATRequest_*` nodes and their relationships from the
imported graph before importing the replacement identities to avoid duplicates.

### App registration management

Organization owners and predefined App manager roles receive traversable
`GH_CanManageApp` edges to Apps registered to their exact owning account.
Enterprise owners and enterprise App managers similarly control enterprise-owned
registrations. Composition queries show the role, its account, and App ownership;
existing user/team assignments and `GH_InstalledAs` carry the resulting paths.
Older collections' `source=Predefined` roles are recognized even with empty
permission arrays and a legacy `type=custom` label. Per-App manager assignments
are not yet enumerated. Re-run preprocessing and conversion, then reimport the
extension schema to display these capabilities and their entity panels.

### Enterprise owner organization affiliation

The built-in enterprise owners role receives traversable `GH_CanAssignSelf`
edges to collected built-in owners and members roles of organizations within
that enterprise. Holders can change their own organization affiliation to either
role; switching to unaffiliated status removes access and emits no capability
edge. These edges represent potential role assignment, not existing membership
or a temporary authentication session. Custom roles are excluded, including
custom roles named `owners` or `members`. Organization stubs without collected
role definitions are omitted to avoid dangling edges. Re-run preprocessing and
conversion and reimport the extension schema; no recollection is required when
the enterprise hierarchy and organization roles are already available.

### Role permission catalog

Secret-scanning read capabilities use normalized permission properties and
collected repository scopes. `manage_security_products` grants organization-wide
alert access; `view_secret_scanning_alerts` grants repository-scoped access.
Predefined owners and Security Manager roles expose the verified security
baseline in their properties, even when raw API grants are empty. App
installations and fine-grained PATs require `secret_scanning_alerts:read` or
`:write` in `permissions_repository` and repository access; PATs also require the
owner's underlying authority. Classic tokens use their scopes and owner authority,
with public-only and enterprise-list restrictions evaluated separately. Re-run
preprocessing/conversion and update the extension schema. Existing alert
collections can be reused; missing permissions, assignments, repository grants,
or enterprise evidence require collection of those resources. No alert-update
capability is added. Every alert-reading edge is traversable and composed, with
a composition query showing grants, scope, and applicable owner or enterprise
authority without relying on the computed alert-reading edge.

App installation IDs use `AI_` plus unpadded URL-safe Base64 of MessagePack
`[1, target_type, target_database_id, installation_id]`. The target is the
installation’s organization or enterprise. The numeric GitHub installation ID
remains in `id`. Missing target identity skips the installation. These IDs do
not establish uniqueness across independent GitHub hosts.
Conversion accepts both legacy `GH_AppInstallation_<id>` repository grants and
the new IDs, so existing collections can be reused. All installation references
and composition queries use the new graph identity.

Secret-scanning alert IDs use `SSA_` plus unpadded URL-safe Base64 of MessagePack
`[1, repository_database_id, alert_id]`. The exported `alert_id` is GitHub's
repository-local alert number. Alert nodes, containment, token-impact edges,
reader edges, and composition queries share the same identity factory. Missing
identity components cause the record to be skipped. Existing collections already
contain these numbers, so preprocessing/conversion is sufficient.

Both installation and alert IDs change on upgrade. Legacy grant compatibility
resolves collected references; it does not remove previously imported nodes or
their incident edges. Existing identities are left to age out under the downstream
retention policy. Until retention removes them, additive imports can retain old identities
and capability paths alongside the new ones.

The lookup stores only alert identity, repository visibility/ownership, and
organization context. Alert records are projected before database writes, so
raw secret values and other alert details remain in the original collection.
Rebuild existing lookup databases with preprocessing to apply this projection;
previously created copies are not modified.

Custom organization role management is unified across roles and credentials.
`GH_WriteOrganizationCustomOrgRole` is derived from normalized
`permissions_organization` properties for organization roles, App installations,
and fine-grained PATs; classic PATs use their existing `admin:org` scope. PATs
also require owner authority resolved from collected assignments and normalized
role permissions, independently of emitted edges. Suspended installations,
expired tokens, inactive classic PATs, pending requests, and unresolved owner
authority do not receive this capability. Classic PATs are restricted to their
recorded authorized organizations. Re-run preprocessing/conversion and import
the updated schema; recollection is needed only if required grant or assignment
evidence is absent.

The collector reads `/orgs/{org}/organization-fine-grained-permissions` and
`/orgs/{org}/repository-fine-grained-permissions` with each organization's
configured client. The `organization_fine_grained_permissions` and
`repository_fine_grained_permissions` resources retain permission names,
descriptions, and a per-organization completion flag. They emit no graph nodes.
Complete catalogs take precedence when classifying organization and repository
role actions. An action listed in both catalogs remains unclassified; missing
or incomplete catalogs use the packaged mappings below.

Synthesized organization owners receive the known organization permissions from
their complete organization catalog. This does not assert that the catalog
covers every owner-only action. Members and API-provided roles do not acquire
these grants. Repository inheritance and existing evaluator inputs are unchanged.

To add the catalogs to an existing collection, collect these resources and then
rerun preprocessing and conversion:

```bash
uv run openhound collect github ./output organization_fine_grained_permissions repository_fine_grained_permissions
```


The preparatory catalog in `src/openhound_github/data/role_permissions.json`
preserves the supplied role definitions, native permission names, target types,
and source checksum. Supplemental target mappings record explicit user
classifications separately from the original definitions. It is a partial snapshot, not a complete definition of
current GitHub permissions. Missing built-in baselines and unresolved role
targets are tracked explicitly; collected API declarations are not automatically
overwritten or supplemented by the snapshot. The verified owner/Security Manager
security-product baseline described above is an explicit exception, independent
of the general catalog and without changing the raw API permission list.

Catalog helpers classify native actions into `permissions_repository`,
`permissions_organization`, and `permissions_enterprise` using declared resource
targets (`Business` maps to enterprise). Unknown actions and unsupported targets
are retained in `permissions_unclassified`, without guessing from their names. Role nodes
export only applicable scopes: repository roles have `permissions_repository`,
organization roles have `permissions_repository` and `permissions_organization`,
and enterprise roles have only `permissions_enterprise`. All retain `permissions_unclassified`,
including unexpected actions targeting a scope outside the role kind.
Direct built-in lists exclude permissions supplied by their explicit base chain;
cross-resource inheritance remains a role relationship. Roles are identified by
both name and target type, so equal names at different scopes remain distinct.

Repository, organization, and enterprise role nodes export these scoped arrays
and a nullable `base_role`. API permission lists (including empty lists) are
preserved as direct grants. Collector-synthesized built-ins use verified catalog
baselines; organization owners additionally use their complete collected
organization catalog. Other missing synthesized baselines export empty
placeholder arrays until their definitions are added. These placeholders do not imply the roles lack
permissions. Enterprise role nodes export scoped
arrays in place of the former unscoped `permissions` property. Raw collected
permission lists are retained for existing evaluators.

Existing role inheritance and capability edges continue to use their current
logic; the new properties do not drive permission evaluation. Organization
roles with explicit repository permissions also receive a non-traversable
`GH_CanAccess` edge to their organization's all-repositories `GH_Scope`.
Roles with only inherited repository permissions keep their `GH_HasBaseRole`
edges without an additional repository scope edge. Organization-only roles do
not receive this edge.
Each repository, organization, and enterprise role also has an unconditional,
non-traversable `GH_CanAccess` edge to its exact parent resource, including roles
whose direct permission arrays are empty or pending baseline definitions.

Repository, organization, and enterprise role nodes do not export `query_*`
properties.
Organization role schema panels
provide direct inbound assignments, Effective Members, Inherited Role Paths,
and organization access through `GH_CanAccess`.

Role graph IDs use `GH_RR_` (repository), `GH_OR_` (organization), and `GH_ER_`
(enterprise), followed by unpadded Base64url-encoded MessagePack:
`[1, parent_database_id, "builtin" | "api", role_key_or_id]`. These are collector
IDs, not native GitHub node IDs. The graph `id` and `node_id` property match.
Collector-synthesized roles use a stable name key; API roles, including predefined
ones, use their numeric role ID so renaming them preserves identity. Parent IDs
come from collected numeric database IDs. `database_id` retains the numeric GitHub role ID for API-provided roles;
collector-synthesized roles leave it unset. Assignments, inheritance, capability edges, and composition queries
use the same encoded role identities. Refresh the lookup and graph with
preprocess/convert; no recollection is needed when parent database IDs and role
records are already present.

### Enterprise SCIM and hybrid correlations

A token with enterprise SCIM access is used to collect both `/scim/v2/enterprises/{enterprise}/Users` and `/scim/v2/enterprises/{enterprise}/Groups`. The collector emits normalized `SCIM_Organization`, `SCIM_User`, and `SCIM_Group` nodes plus `SCIM_Contains`, `SCIM_MemberOf`, and `SCIM_Provisioned` relationships. Install the BloodHound SCIM extension alongside this extension to register the shared SCIM kinds.

For both organization and enterprise SCIM collection, `SCIM_Organization.objectid`
is the scope's `scim_base_url`, and SCIM users and groups use that URL as their
`environmentid`. Existing `SCIM_Contains` edges reference this organization ID.
The SCIM organization's own `environmentid` remains its hosting GitHub scope ID.
This replaces the previous `SCIM_Organization_<GitHub scope ID>` identifier;
previously ingested organization nodes are not renamed automatically. SCIM input
records now require `scim_base_url`, so recollect older SCIM data before conversion.

SCIM users expose `groups` as an array of group ID strings from membership `value`
fields. Membership objects remain in collected input, and `SCIM_MemberOf` edges
are preserved. The `roles` graph property remains a JSON-encoded string.

Explicitly active SCIM users receive a direct `SCIM_Provisioned` edge to their
mapped `GH_User` when the SCIM GUID resolves to one external identity in the same
GitHub scope and that identity has an unambiguous GitHub user ID. Missing or
ambiguous mappings emit no provisioning edge. `GH_ExternalIdentity` nodes and
their `GH_MapsToUser` edges remain; SCIM users no longer provision the external
identity node.

`SOURCES__GITHUB__EMIT_LEGACY_SCIM_CORRELATIONS=true` temporarily reproduces GitHound-style Okta-to-SCIM correlation relationships. It defaults to false because a dedicated hybrid correlator should own IdP-to-SCIM matching; GitHub remains authoritative for GitHub's SCIM resources and target-system provisioning relationships.

In enterprise app authentication mode, the collector separately retrieves its own enterprise installation for configuration troubleshooting, including granted permissions, timestamps, and suspension status. It also retrieves the parent app's requested permissions and owner metadata using the enterprise installation token. This does not enumerate other enterprise-target app installations or imply organization/repository access. App and installation records use `environment_slug` for the organization login or enterprise slug. Installations also retain `target_type` to distinguish targets; older collected records remain compatible. Existing DLT app schemas are migrated to allow empty legacy `org_login` fields and absent `repository_selection`. A load already stuck in normalization retains its saved schema and needs recovery or restart; do not delete the pipeline or collected output to apply this change.

Enterprise roles, including the built-in `members` role, are emitted through `GH_HasRole` and granular enterprise capability relationships. Only capability relationships with a confirmed privilege path are traversable; descriptive permissions such as `GH_WriteEnterpriseSso` remain non-traversable.

### Enterprise OIDC collection

A supplemental classic PAT owned by an enterprise owner with `read:enterprise`
enables discovery of `enterprise.ownerInfo.oidcProvider`. The collector stores
provider metadata in `oidc_provider` and emits `GH_OidcIdentityProvider` with
`provider_type` and `tenant_id`, linked to the enterprise through the
non-traversable `GH_HasOidcIdentityProvider` relationship.

SAML and OIDC providers both carry the secondary kind `GH_IdentityProvider`.
Provider queries run independently, so an unavailable OIDC field or denied
request does not prevent existing SAML collection. An absent OIDC provider is
logged separately from query failures.

External identities from both enterprise provider types are paginated into the
existing `external_identities` table. Conversion resolves their provider through
the SAML and OIDC metadata tables and emits `GH_HasExternalIdentity` and, when a
linked user exists, `GH_MapsToUser`. These edges remain non-traversable. Nullable
identity attributes and unlinked identities are retained. OIDC identities do not
produce SAML account relationships. If provider lookup is missing or ambiguous,
conversion omits the provider edge while preserving the identity and user mapping;
ambiguous matches are logged.

### Optional privileged collection

The collector runs successfully with the documented read-only permission set. Some higher-fidelity relationships require optional non-read-only permissions because GitHub exposes the supporting read APIs behind privileged permission names:

- Organization `Members: write` enables external group mapping collection for IdP-synced teams, which allows the converter to emit `SCIM_Provisioned` edges from `SCIM_Group` to `GH_Team`. This is useful when the organization uses team synchronization with an external identity provider; if no GitHub teams are linked to external groups, this permission does not add graph data.
- Classic PAT scope `manage_runners:enterprise` enables enterprise self-hosted runner group and runner collection. This is useful when the enterprise has enterprise-scoped runner groups or runners, especially runner groups shared into organizations; if all runners are organization- or repository-scoped, this scope does not add graph data.
- Repository `Administration: read` enables deploy key collection. GitHub exposes repository deploy keys through an administration-scoped read endpoint, and the collector emits `GH_DeployKey` nodes only when that endpoint is accessible.

If these optional permissions are not granted, OpenHound skips the affected resources and continues collecting the rest of the GitHub environment.

Deploy key object IDs are derived from the repository database ID and deploy key
ID. Re-conversion changes previously exported deploy key object IDs. Older
collections can be re-converted when their repository node IDs use the
recognized `R_` encoding. Recollect repositories whose keys are skipped because
the repository database ID cannot be resolved.
Recollect to generate branch capability edges from deploy keys. Collections
made before repository-ID-based key collection can still provide inventory.

#### Replace legacy deploy keys in BloodHound

Additive imports can leave legacy `GH_DeployKey` nodes alongside their replacements.
The collector does not create aliases. Update saved queries and external references
that use a legacy object ID to the corresponding `GH_DK_` ID.

1. Pause scheduled GitHub jobs and wait for active imports and analysis to finish.
   Keep the previous complete GitHub export for rollback, and prepare a complete
   export with the updated collector or plan to recollect every affected GitHub
   environment. The cleanup applies to the entire `GitHub` source, across all its
   environments in the tenant.
2. In BloodHound Database Management, delete collected graph data for the `GitHub`
   source only. Wait for deletion to finish, then import the complete replacement
   export or run the planned collections. Wait for ingest and analysis to finish.
   See [BloodHound source-scoped data deletion](https://github.com/SpecterOps/BloodHound/blob/main/packages/go/openapi/src/paths/data-quality.clear-database.yaml).
3. In Cypher Search, find `GH_DeployKey` nodes by `repository_id` and `github_id`
   for sampled keys from the export. Confirm that each key has exactly one node
   with the expected new `objectid` and that its old `objectid` is absent. Check
   the import and analysis status for every affected environment before resuming
   scheduled jobs.

After an interrupted import, wait for the failed or canceled job to settle,
then repeat the source cleanup and import the full replacement. To roll back,
use the same cleanup and import the saved previous export. Verify that sampled
keys have their previous IDs and that the replacement IDs are absent before
resuming jobs with the previous collector version.

### Selected GitHub App installation repositories

For organization installations limited to selected repositories, the collector
uses the enterprise installation's read-only organization-installation
repositories API to create exact `GH_CanAccess` edges. Grant the enterprise
installation **Enterprise organization installations: read** or **Enterprise
organization installation repositories: read**. Without either permission,
selected-repository edges are skipped; installations set to `all` continue to
use the collected organization repository inventory.

Installation discovery still uses each organization's API and requires
**Organization administration: read** on that organization's credential. The
enterprise permission alone does not discover installations.
The selected-repository lookup runs one installation at a time and stops for
the rest of a collection if GitHub rate-limits it after retries.

### Classic personal access token inventory

With GitHub Enterprise Cloud credentials, the collector uses the enterprise
credential inventory export to collect classic personal access tokens. It
requests the full inventory, stores every CSV row and its original field values
in the `enterprise_credential_inventory` resource, and currently models only
classic PAT rows. The export contains credential metadata, including owners,
scopes, authorization details, and token hashes used for audit correlation. It
does not contain plaintext PAT values. Limit access to the raw output to people
who need the credential inventory.

The enterprise GitHub App needs **Enterprise credentials: read** permission.
When collecting with a classic PAT instead of an app installation, that token
needs the `read:enterprise` scope. If an enterprise app also has
`credentials.pat_token` configured, the app remains the primary export
credential. The collector retries once with the PAT only when GitHub rejects
the app's export creation for authorization. It does not switch credentials
after an export starts or when GitHub reports a rate limit.

Rate-limit retry warnings identify the affected method and API path.

The CSV download is streamed, but the parsed export is held in memory as one
raw record; very large enterprises may need a chunked raw-resource design.

GitHub limits the number of exports an enterprise can start per day. When the
last successful export was downloaded within the past 24 hours, the collector
downloads it again before trying to start a new export. If GitHub reports that
the saved export is gone, the collector starts a new one and polls until its
CSV is ready. GitHub may still reject a new export when its limit is reached.
The raw record's `as_of` value and each PAT node's `inventory_as_of` value
show when that snapshot was taken. An unavailable or denied export is logged
and does not stop other resources from collecting.

Classic PAT nodes include the owner, scopes, lifecycle dates, credential
state, direct enterprise authorization, and total authorization count.
Organization edges record authorizations reported in the export. The
export does not enumerate repositories accessible to a classic PAT, so this
collection does not emit classic PAT-to-repository access edges. Potential
repository access can be derived from the token owner's repository roles and
the token's scopes, subject to organization policy and SSO authorization; it
is not a direct grant reported by the export. GitHub Enterprise Server and
organization-only configurations skip this resource.

[![Python Version](https://img.shields.io/badge/Python-3.13-brightgreen.svg)](#about)

## Getting Started

Follow the OpenHound GitHub collector docs to get started:

- [GitHub collector overview](https://bloodhound.specterops.io/openhound/collectors/github/overview)
- [Configure the collector](https://bloodhound.specterops.io/openhound/collectors/github/collect-data)
- [Configure an organization GitHub App](https://bloodhound.specterops.io/openhound/collectors/github/configure-app)
- [Configure an enterprise GitHub App](https://bloodhound.specterops.io/openhound/collectors/github/configure-enterprise-app)
- [Configure a personal access token](https://bloodhound.specterops.io/openhound/collectors/github/configure-pat)

## Container images

Publishing a GitHub Release runs tests against its tag, builds and publishes the
PyPI package, then builds images for `linux/amd64` and `linux/arm64` in GitHub
Container Registry. Merging PRs and pushing tags do not publish artifacts.
Both images use the same release version:

- `ghcr.io/specterops/openhound-github:<version>` starts the BloodHound Enterprise scheduler.
- `ghcr.io/specterops/openhound-github:<version>-cli` runs the OpenHound CLI.

For example, release tag `v0.20.0` produces image tags `0.20.0` and `0.20.0-cli`.
Use a version containing the container files; releases predating this workflow
cannot be built without backporting those files.

The newest published stable version updates `latest` for the scheduler and
`latest-cli` for the CLI. Prereleases and older stable versions do not move these
aliases. These aliases point to the same images as the selected release's versioned tags.
Use versioned tags to pin a deployment. To update a Compose deployment using
`latest`, run `docker compose pull` followed by `docker compose up -d`.

### Run the scheduler

For a complete Compose setup with configuration templates, persistent storage,
and a preflight check, see [docker-compose/README.md](docker-compose/README.md).

Prepare your `.dlt/config.toml`, `.dlt/secrets.toml`, and GitHub App private key
following the collector configuration documentation above. Mount the directory
read-only and use the container path for the key (for example,
`/app/.dlt/github-app.pem`). The container runs as UID/GID `65532`; mounted
files must be readable by that user.

```sh
docker run --rm --init \
  --mount type=bind,src="$(pwd)/.dlt",dst=/app/.dlt,readonly \
  ghcr.io/specterops/openhound-github:<version>
```

Set the BloodHound Enterprise destination URL, token ID, and token key in
`.dlt/secrets.toml`:

```toml
[destination.bloodhoundenterprise]
url = "https://<tenant>.bloodhoundenterprise.io"
token_id = "<token-id>"
token_key = "<token-key>"
```

The image defaults the collector name to `github`. OpenHound manages the
scheduler polling interval internally. Collection state and output are stored
inside the container unless you mount persistent storage for them.

To inspect the CLI:

```sh
docker run --rm ghcr.io/specterops/openhound-github:<version>-cli --help
```

### Build and publish

Maintainers can merge several PRs before releasing. In GitHub, create a draft
release, choose a version tag (for example `v0.25.0`), and target the intended
commit on `main`. Review the included changes, then publish the release to start
the workflow. Draft releases do not publish packages or images. For a prerelease,
use a tag such as `v0.25.0rc1` and mark the GitHub Release as a prerelease; only
versioned image tags are published. Branch name prefixes no longer select or
increment release versions.

To build locally without publishing:

```sh
docker build --target cli --build-arg COLLECTOR_VERSION=0.20.0 \
  -t openhound-github:0.20.0-cli .
docker build --target enterprise --build-arg COLLECTOR_VERSION=0.20.0 \
  -t openhound-github:0.20.0 .
```

`COLLECTOR_VERSION` sets the GitHub collector package version; the OpenHound
framework version is resolved separately from `uv.lock`. The container-only
dependency group installs the framework without development tools.

To retry a failed container publication, re-run the failed jobs in the original
release workflow run. The container workflow authenticates using `GITHUB_TOKEN`
with `packages: write`; AWS credentials and personal access tokens are not
needed. Runtime checks run before each image is pushed, and both architectures
include an SBOM.

After the first publication, a package administrator should verify the GHCR
package's visibility and repository access. New packages default to private;
make the package public if anonymous pulls are intended. If the package
already exists, grant this repository's Actions workflows write access to it.

### Enterprise team identities and repository access

Breaking graph-model change, accompanied by OpenGraph schema `v1.5.0`
(previously `v1.4.3`). Deploy the updated schema, saved searches, and collector
together. Select an appropriate collector release version when publishing;
the collector package version is generated from the release tag.

Enterprise teams use one native `ET_` node ID across all assigned organizations.
Organization REST team observations are retained in `projected_enterprise_teams`
for identity lookup but no longer emit synthetic `GH_Team` nodes. The collector
prefers returned native IDs; otherwise it derives the observed MessagePack ID
from the enterprise and team database IDs. Unrecognized enterprise encodings or
conflicting observations fail rather than inventing a replacement identity.

Repository grants are collected for each assigned organization using
`GET /organizations/{org_id}/team/{team_id}/repos` with that organization's client.
`GH_AssignedTo` links the enterprise team to organizations; `GH_HasRole` links it
directly to repository roles. Organization client access is required for grants.

Recollect, preprocess, and convert to include these grants. Existing BloodHound
imports may retain old `GH_EnterpriseTeam_<enterprise>_<id>` and projected
`GH_Team_<organization>_<ET_id>` nodes and their edges. Remove those old imports
or rebuild the affected graph using your deployment's supported cleanup process
before evaluating the new identity model; a new import alone does not guarantee
removal. Ordinary organization team IDs are unchanged.
