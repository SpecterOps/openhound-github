MEMBERS_WITH_ROLE_QUERY = """
query MembersWithRole($login: String!, $count: Int!, $after: String) {
    organization(login: $login) {
        membersWithRole(first: $count, after: $after) {
            edges {
                role
                node {
                    id
                    databaseId
                    login
                    name
                    email
                    company
                }
            }
            pageInfo {
                endCursor
                hasNextPage
            }
        }
    }
}
"""

ENTERPRISE_QUERY = """
query Enterprise($slug: String!, $after: String) {
    enterprise(slug: $slug) {
        id
        databaseId
        name
        slug
        description
        location
        url
        websiteUrl
        createdAt
        updatedAt
        billingEmail
        viewerIsAdmin
        organizations(first: 100, after: $after) {
            nodes {
                id
                login
            }
            pageInfo {
                hasNextPage
                endCursor
            }
        }
    }
}
"""

ENTERPRISE_MEMBERS_QUERY = """
query EnterpriseMembers($slug: String!, $count: Int = 100, $after: String = null) {
    enterprise(slug: $slug) {
        members(first: $count, after: $after) {
            edges {
                node {
                    __typename
                    ... on User {
                        id
                        databaseId
                        login
                        name
                        email
                        company
                    }
                    ... on EnterpriseUserAccount {
                        id
                        login
                        name
                        url
                        createdAt
                        updatedAt
                        user {
                            id
                            databaseId
                            login
                            name
                            email
                            company
                        }
                    }
                }
            }
            pageInfo {
                endCursor
                hasNextPage
            }
        }
    }
}
"""

ENTERPRISE_ADMINS_QUERY = """
query EnterpriseAdmins($slug: String!, $count: Int = 100, $after: String = null) {
    enterprise(slug: $slug) {
        ownerInfo {
            admins(first: $count, after: $after, role: OWNER) {
                edges {
                    node {
                        id
                        login
                    }
                }
                pageInfo {
                    endCursor
                    hasNextPage
                }
            }
        }
    }
}
"""

ORGANIZATION_ENTERPRISE_OWNERS_QUERY = """
query OrganizationEnterpriseOwners($login: String!, $count: Int = 100, $after: String = null) {
    organization(login: $login) {
        enterpriseOwners(first: $count, after: $after) {
            nodes {
                id
                login
            }
            pageInfo {
                endCursor
                hasNextPage
            }
        }
    }
}
"""


def enterprise_external_identity_query(provider_field: str) -> str:
    """Build the common paginated identity query for an enterprise provider."""
    if provider_field not in {"samlIdentityProvider", "oidcProvider"}:
        raise ValueError(f"Unsupported identity provider: {provider_field}")
    return _ENTERPRISE_EXTERNAL_IDENTITY_QUERY.replace("PROVIDER_FIELD", provider_field)


_ENTERPRISE_EXTERNAL_IDENTITY_QUERY = """
query EnterpriseExternalIdentities($slug: String!, $count: Int = 100, $after: String = null) {
    enterprise(slug: $slug) {
        slug
        ownerInfo {
            PROVIDER_FIELD {
                externalIdentities(first: $count, after: $after) {
                    totalCount
                    nodes {
                        guid
                        id
                        samlIdentity {
                            attributes {
                                metadata
                                name
                                value
                            }
                            familyName
                            givenName
                            nameId
                            username
                        }
                        scimIdentity {
                            emails {
                                primary
                                type
                                value
                            }
                            familyName
                            givenName
                            username
                        }
                        user {
                            id
                            login
                        }
                    }
                    pageInfo {
                        endCursor
                        hasNextPage
                    }
                }
            }
        }
    }
}
"""

ENTERPRISE_SAML_QUERY = enterprise_external_identity_query("samlIdentityProvider")
ENTERPRISE_OIDC_QUERY = enterprise_external_identity_query("oidcProvider")

ENTERPRISE_SAML_PROVIDER_QUERY = """
query EnterpriseSAMLProvider($slug: String!) {
    enterprise(slug: $slug) {
        id
        name
        slug
        ownerInfo {
            samlIdentityProvider {
                id
                issuer
                ssoUrl
                digestMethod
                signatureMethod
                idpCertificate
            }
        }
    }
}
"""

ENTERPRISE_OIDC_PROVIDER_QUERY = """
query EnterpriseOIDCProvider($slug: String!) {
    enterprise(slug: $slug) {
        ownerInfo {
            oidcProvider {
                id
                providerType
                tenantId
            }
        }
    }
}
"""

TEAMS_QUERY = """
query Teams($login: String!, $count: Int!, $after: String) {
    organization(login: $login) {
        id
        login
        teams(first: $count, after: $after) {
            nodes {
                id
                databaseId
                name
                slug
                description
                privacy
                parentTeam {
                    id
                }
                members(first: 100, membership: IMMEDIATE) {
                    edges {
                        role
                        node {
                            id
                            login
                        }
                    }
                    pageInfo {
                        endCursor
                        hasNextPage
                    }
                }
            }
            pageInfo {
                endCursor
                hasNextPage
            }
        }
    }
}
"""

TEAM_MEMBERS_OVERFLOW_QUERY = """
query TeamMembersOverflow($login: String!, $slug: String!, $count: Int!, $after: String!) {
    organization(login: $login) {
        team(slug: $slug) {
            members(first: $count, after: $after, membership: IMMEDIATE) {
                edges {
                    role
                    node {
                        id
                        login
                    }
                }
                pageInfo {
                    endCursor
                    hasNextPage
                }
            }
        }
    }
}
"""

RULESET_BYPASS_COUNT_QUERY = """
query RulesetBypassCount($repositoryId: ID!, $rulesetId: Int!) {
    node(id: $repositoryId) {
        ... on Repository {
            ruleset(databaseId: $rulesetId, includeParents: true) {
                bypassActors(first: 1) { totalCount }
            }
        }
    }
}
"""

REPO_REFS_QUERY = """
query RepoRefs($ids: [ID!]!, $branch_count: Int!) {
    nodes(ids: $ids) {
        ... on Repository {
            id
            name
            branchRulesets: rulesets(first: 1, includeParents: true, targets: [BRANCH]) {
                totalCount
            }
            branchProtectionRules(first: 1) {
                totalCount
            }
            refs(first: $branch_count, refPrefix: "refs/heads/") {
                totalCount
                nodes {
                    id
                    name
                    target { oid }
                    branchProtectionRule { id }
                }
                pageInfo { endCursor hasNextPage }
            }
            environments(first: 1) {
                totalCount
            }
            deployKeys(first: 1) {
                totalCount
            }
        }
    }
}
"""

REF_OVERFLOW_QUERY = """
query RefOverflow($id: ID!, $count: Int!, $after: String!) {
    repository: node(id: $id) {
        ... on Repository {
            id
            refs(first: $count, refPrefix: "refs/heads/", after: $after) {
                nodes {
                    id
                    name
                    target { oid }
                    branchProtectionRule { id }
                }
                pageInfo { endCursor hasNextPage }
            }
        }
    }
}
"""

REPOSITORY_PROTECTION_RULE_IDS_QUERY = """
query RepositoryProtectionRuleIds($id: ID!, $after: String) {
    repository: node(id: $id) {
        ... on Repository {
            id
            branchProtectionRules(first: 100, after: $after) {
                totalCount
                nodes { id }
                pageInfo { endCursor hasNextPage }
            }
        }
    }
}
"""

PROTECTION_RULES_QUERY = """
query ProtectionRulesByIds($ids: [ID!]!) {
    nodes(ids: $ids) {
        ... on BranchProtectionRule {
            id
            pattern
            isAdminEnforced
            lockBranch
            blocksCreations
            requiresApprovingReviews
            requiredApprovingReviewCount
            requiresCodeOwnerReviews
            requireLastPushApproval
            restrictsPushes
            requiresStatusChecks
            requiresStrictStatusChecks
            dismissesStaleReviews
            allowsForcePushes
            allowsDeletions
            bypassPullRequestAllowances(first: 100) {
                nodes {
                    actor {
                        __typename
                        ... on App { id slug }
                        ... on User { id login }
                        ... on Team { id slug }
                    }
                }
            }
            pushAllowances(first: 100) {
                nodes {
                    actor {
                        __typename
                        ... on App { id slug }
                        ... on User { id login }
                        ... on Team { id slug }
                    }
                }
            }
        }
    }
}
"""

SAML_QUERY = """
query SAMLProvider($login: String!) {
    organization(login: $login) {
        id
        name
        login
        samlIdentityProvider {
            id
            issuer
            ssoUrl
            digestMethod
            signatureMethod
            idpCertificate
        }
    }
}
"""

SAML_IDENTITIES_QUERY = """
query SAML($login: String!, $count: Int = 100, $after: String = null) {
    organization(login: $login) {
        id
        name
        login
        samlIdentityProvider {
            externalIdentities(first: $count, after: $after) {
                nodes {
                    guid
                    id
                    samlIdentity {
                        attributes {
                            metadata
                            name
                            value
                        }
                        familyName
                        givenName
                        nameId
                        username
                    }
                    scimIdentity {
                        emails {
                            primary
                            type
                            value
                        }
                        familyName
                        givenName
                        username
                    }
                    user {
                        id
                        login
                    }
                }
                pageInfo {
                    endCursor
                    hasNextPage
                }
                totalCount
            }
        }
    }
}
"""
