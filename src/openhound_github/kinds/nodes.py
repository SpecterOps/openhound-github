# Application nodes
APP = "GH_App"
APP_INSTALLATION = "GH_AppInstallation"

# Branch and protection nodes
BRANCH = "GH_Branch"
BRANCH_PROTECTION_RULE = "GH_BranchProtectionRule"
RULESET = "GH_Ruleset"
ORG_RULESET = "GH_OrgRuleset"
REPO_RULESET = "GH_RepoRuleset"

# Environment nodes
ENVIRONMENT = "GH_Environment"
ENVIRONMENT_SECRET = "GH_EnvironmentSecret"
ENVIRONMENT_VARIABLE = "GH_EnvironmentVariable"
ENVIRONMENT_BRANCH_POLICY = "GH_EnvironmentBranchPolicy"

# Identity nodes
IDENTITY_PROVIDER = "GH_IdentityProvider"
OIDC_IDENTITY_PROVIDER = "GH_OidcIdentityProvider"
EXTERNAL_IDENTITY = "GH_ExternalIdentity"
SAML_IDENTITY_PROVIDER = "GH_SamlIdentityProvider"
ENTERPRISE_MANAGED_USER = "GH_EnterpriseManagedUser"

# Organization nodes
ORGANIZATION = "GH_Organization"
ORG_ROLE = "GH_OrgRole"
ORG_SECRET = "GH_OrgSecret"
ORG_VARIABLE = "GH_OrgVariable"

# Personal access token nodes
CLASSIC_PERSONAL_ACCESS_TOKEN = "GH_ClassicPersonalAccessToken"
PERSONAL_ACCESS_TOKEN = "GH_PersonalAccessToken"
PERSONAL_ACCESS_TOKEN_REQUEST = "GH_PersonalAccessTokenRequest"

# Repository nodes
REPOSITORY = "GH_Repository"
SCOPE = "GH_Scope"
REPO_ROLE = "GH_RepoRole"
REPO_SECRET = "GH_RepoSecret"
REPO_VARIABLE = "GH_RepoVariable"
REPO_RUNNER = "GH_RepoRunner"
DEPLOY_KEY = "GH_DeployKey"

DEFAULT_ROLE = "GH_RepoRole"

# Runner nodes
RUNNER = "GH_Runner"
RUNNER_GROUP = "GH_RunnerGroup"
ENTERPRISE_RUNNER = "GH_EnterpriseRunner"
ENTERPRISE_RUNNER_GROUP = "GH_EnterpriseRunnerGroup"
ORG_RUNNER = "GH_OrgRunner"
ORG_RUNNER_GROUP = "GH_OrgRunnerGroup"

# Security nodes
SECRET_SCANNING_ALERT = "GH_SecretScanningAlert"

SECRET = "GH_Secret"
VARIABLE = "GH_Variable"

# Team nodes
TEAM = "GH_Team"
TEAM_ROLE = "GH_TeamRole"

# User nodes
USER = "GH_User"

# Workflow nodes
WORKFLOW = "GH_Workflow"
WORKFLOW_JOB = "GH_WorkflowJob"
WORKFLOW_STEP = "GH_WorkflowStep"

# Enterprise nodes
ENTERPRISE = "GH_Enterprise"
ENTERPRISE_TEAM = "GH_EnterpriseTeam"
ENTERPRISE_ROLE = "GH_EnterpriseRole"

# SAML nodes
SAML_FEDERATION_PROVIDER = "SAML_FederationProvider"
SAML_SERVICE_PROVIDER = "SAML_ServiceProvider"
SAML_ISSUER = "SAML_Issuer"
SAML_ASSERTION_CONSUMER_SERVICE = "SAML_AssertionConsumerService"
SAML_CLAIM_MAPPING = "SAML_ClaimMapping"

# Normalized OpenGraph-SCIM nodes
SCIM_ORGANIZATION = "SCIM_Organization"
SCIM_USER = "SCIM_User"
SCIM_GROUP = "SCIM_Group"
SCIM_ROLE = "SCIM_Role"

# External node kinds used only as correlation endpoints
OKTA_USER = "Okta_User"
