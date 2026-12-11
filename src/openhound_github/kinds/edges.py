# Generic
CONTAINS = "GH_Contains"
APPLIES_TO = "GH_AppliesTo"
BYPASS_RULESET = "GH_BypassRuleset"
SCOPED_TO = "GH_ScopedTo"
REQUESTS_ACCESS_TO = "GH_RequestsAccessTo"
ASSIGNED_TO = "GH_AssignedTo"
INHERITED_FROM = "GH_InheritedFrom"

# Administrative edges
ADMIN_TO = "GH_AdminTo"
OWNS = "GH_Owns"
CAN_MANAGE_APP = "GH_CanManageApp"

# Role and permission edges
HAS_MEMBER = "GH_HasMember"
HAS_ROLE = "GH_HasRole"
HAS_BASE_ROLE = "GH_HasBaseRole"
WRITE_ORGANIZATION_CUSTOM_ORG_ROLE = "GH_WriteOrganizationCustomOrgRole"

CAN_ASSIGN_SELF = "GH_CanAssignSelf"
HAS_RUNNER = "GH_HasRunner"
ADD_MEMBER = "GH_AddMember"
MEMBER_OF = "GH_MemberOf"

# Access and capability edges
CAN_ACCESS = "GH_CanAccess"
AUTHORIZED_FOR_ORGANIZATION = "GH_AuthorizedForOrganization"
CAN_USE_RUNNER = "GH_CanUseRunner"
RUNS_ON = "GH_RunsOn"
CAN_INTERCEPT_JOB = "GH_CanInterceptJob"
CAN_ACCESS_SECRET = "GH_CanAccessSecret"  # noqa: S105 - OpenGraph edge kind
CAN_REQUEST_OIDC_TOKEN_FOR = "GH_CanRequestOIDCTokenFor"  # noqa: S105 - OpenGraph edge kind
IS_ELIGIBLE_FOR = "GH_IsEligibleFor"
CAN_CREATE_REPOSITORY_WITH_RUNNER_ACCESS = "GH_CanCreateRepositoryWithRunnerAccess"
CAN_CREATE_BRANCH = "GH_CanCreateBranch"
CAN_CREATE_ENVIRONMENT = "GH_CanCreateEnvironment"
CAN_EDIT_ENVIRONMENT = "GH_CanEditEnvironment"
CAN_EDIT_PROTECTION = "GH_CanEditProtection"
CAN_WRITE_BRANCH = "GH_CanWriteBranch"
READ_REPO_CONTENTS = "GH_ReadRepoContents"
WRITE_REPO_CONTENTS = "GH_WriteRepoContents"
WRITE_REPO_PULL_REQUESTS = "GH_WriteRepoPullRequests"

# Branch and protection edges
HAS_BRANCH = "GH_HasBranch"
PROTECTED_BY = "GH_ProtectedBy"
BYPASS_PULL_REQUEST_ALLOWANCES = "GH_BypassPullRequestAllowances"
RESTRICTIONS_CAN_PUSH = "GH_RestrictionsCanPush"

# Identity and authentication edges
HAS_OIDC_IDENTITY_PROVIDER = "GH_HasOidcIdentityProvider"
HAS_EXTERNAL_IDENTITY = "GH_HasExternalIdentity"
HAS_SAML_IDENTITY_PROVIDER = "GH_HasSamlIdentityProvider"
MAPS_TO_USER = "GH_MapsToUser"

# Normalized OpenGraph-SCIM edges
SCIM_CONTAINS = "SCIM_Contains"
SCIM_MEMBER_OF = "SCIM_MemberOf"
SCIM_HAS_ROLE = "SCIM_HasRole"
SCIM_MANAGER_OF = "SCIM_ManagerOf"
SCIM_PROVISIONED = "SCIM_Provisioned"

# Enterprise role capability edges
CREATE_ENTERPRISE_ORGANIZATIONS = "GH_CreateEnterpriseOrganizations"
EDIT_ENTERPRISE_CUSTOM_PROPERTIES_FOR_ORGANIZATIONS = (
    "GH_EditEnterpriseCustomPropertiesForOrganizations"
)
MANAGE_ENTERPRISE_ADMINS = "GH_ManageEnterpriseAdmins"
MANAGE_ENTERPRISE_IDENTITY_PROVIDER = "GH_ManageEnterpriseIdentityProvider"
MANAGE_ENTERPRISE_MEMBERS = "GH_ManageEnterpriseMembers"
MANAGE_ENTERPRISE_ORGANIZATION_ADMINS = "GH_ManageEnterpriseOrganizationAdmins"
MANAGE_ENTERPRISE_ORGANIZATIONS = "GH_ManageEnterpriseOrganizations"
MANAGE_ENTERPRISE_REFERRALS = "GH_ManageEnterpriseReferrals"
MANAGE_ENTERPRISE_TEAMS = "GH_ManageEnterpriseTeams"
READ_ENTERPRISE_AUDIT_LOG = "GH_ReadEnterpriseAuditLog"
READ_ENTERPRISE_DOMAIN_VERIFICATION = "GH_ReadEnterpriseDomainVerification"
READ_ENTERPRISE_MEMBERS = "GH_ReadEnterpriseMembers"
READ_ENTERPRISE_ORG_PROJECTS = "GH_ReadEnterpriseOrgProjects"
READ_ENTERPRISE_ORGANIZATION_ADMIN = "GH_ReadEnterpriseOrganizationAdmin"
SET_ENTERPRISE_INTERACTION_LIMITS = "GH_SetEnterpriseInteractionLimits"
VIEW_ENTERPRISE_ACTIONS_USAGE_METRICS = "GH_ViewEnterpriseActionsUsageMetrics"
VIEW_ENTERPRISE_BILLING = "GH_ViewEnterpriseBilling"
VIEW_ENTERPRISE_SECRET_SCANNING_ALERTS = "GH_ViewEnterpriseSecretScanningAlerts"
WRITE_ENTERPRISE_ACTIONS_POLICIES = "GH_WriteEnterpriseActionsPolicies"
WRITE_ENTERPRISE_BILLING = "GH_WriteEnterpriseBilling"
WRITE_ENTERPRISE_PERSONAL_ACCESS_TOKEN_POLICIES = (
    "GH_WriteEnterprisePersonalAccessTokenPolicies"
)
WRITE_ENTERPRISE_SSO = "GH_WriteEnterpriseSso"
WRITE_ENTERPRISE_TEAM_MEMBERS = "GH_WriteEnterpriseTeamMembers"

# Personal access token edges
HAS_PERSONAL_ACCESS_TOKEN = "GH_HasPersonalAccessToken"
HAS_PERSONAL_ACCESS_TOKEN_REQUEST = "GH_HasPersonalAccessTokenRequest"

# Secret and variable edges
HAS_SECRET = "GH_HasSecret"
HAS_VARIABLE = "GH_HasVariable"
ADDED_DEPLOY_KEY = "GH_AddedDeployKey"

# App installation edges
INSTALLED_AS = "GH_InstalledAs"

# Other
HAS_SECRET_SCANNING_ALERT = "GH_HasSecretScanningAlert"
VALID_TOKEN = "GH_ValidToken"
DEPENDS_ON = "GH_DependsOn"
DEPLOYS_TO = "GH_DeploysTo"
APPROVES_DEPLOYMENT_TO = "GH_ApprovesDeploymentTo"
CALLS_WORKFLOW = "GH_CallsWorkflow"
USES_SECRET = "GH_UsesSecret"
USES_VARIABLE = "GH_UsesVariable"
HAS_ENVIRONMENT = "GH_HasEnvironment"
CAN_DEPLOY_TO_ENVIRONMENT = "GH_CanDeployToEnvironment"
MATCHES_ENVIRONMENT_POLICY = "GH_MatchesEnvironmentPolicy"


INVITE_MEMBER = "GH_InviteMember"
ADD_COLLABORATOR = "GH_AddCollaborator"
CREATE_REPOSITORY = "GH_CreateRepository"
CREATE_TEAM = "GH_CreateTeam"
TRANSFER_REPOSITORY = "GH_TransferRepository"


MANAGE_WEBHOOKS = "GH_ManageWebhooks"
MANAGE_DEPLOY_KEYS = "GH_ManageDeployKeys"
BYPASS_BRANCH_PROTECTION = "GH_BypassBranchProtection"
PUSH_PROTECTED_BRANCH = "GH_PushProtectedBranch"
DELETE_ALERTS_CODE_SCANNING = "GH_DeleteAlertsCodeScanning"
RUN_ORG_MIGRATION = "GH_RunOrgMigration"

READ_REPO_PULL_REQUEST = "GH_ReadRepoPullRequests"
MANAGE_DISCUSSION_SPOTLIGHTS = "GH_ManageDiscussionSpotlights"


# Added
CAN_CREATE_REPOSITORIES = "GH_CanCreateRepositories"
CAN_CREATE_PUBLIC_REPOSITORIES = "GH_CanCreatePublicRepositories"
CAN_CREATE_INTERNAL_REPOSITORIES = "GH_CanCreateInternalRepositories"
CAN_CREATE_PRIVATE_REPOSITORIES = "GH_CanCreatePrivateRepositories"
CAN_PWN_REQUEST = "GH_CanPwnRequest"
CAN_READ_SECRET = "GH_CanReadSecret"
CAN_READ_SECRET_SCANNING_ALERT = "GH_CanReadSecretScanningAlert"
CAN_READ_VARIABLE = "GH_CanReadVariable"

# SAML edges
SAML_IMPLEMENTS = "SAML_Implements"
SAML_ISSUES_AS = "SAML_IssuesAs"
SAML_TRUSTS_ISSUER = "SAML_TrustsIssuer"
SAML_ISSUES_ASSERTIONS_TO = "SAML_IssuesAssertionsTo"
SAML_HAS_ASSERTION_CONSUMER_SERVICE = "SAML_HasAssertionConsumerService"
SAML_HAS_CLAIM_MAPPING = "SAML_HasClaimMapping"
SAML_HAS_ACCOUNT = "SAML_HasAccount"
SAML_ELIGIBLE_FOR = "SAML_EligibleFor"
SAML_ISSUES_ASSERTIONS_FOR = "SAML_IssuesAssertionsFor"
SAML_CAN_SIGN_IN_AS = "SAML_CanSignInAs"
