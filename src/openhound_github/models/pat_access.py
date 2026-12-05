"""Repository scope and administration capabilities shared by PAT models."""

from collections.abc import Iterable

from openhound.core.models.entries_dataclass import Edge, EdgePath, EdgeProperties

from openhound_github.kinds import edges as ek
from openhound_github.kinds import nodes as nk
from openhound_github.lookup import GithubLookup
from openhound_github.models.repository_role_access import ADMIN_REPO, EDIT_REPO_PROTECTIONS
from openhound_github.models.scope import (
    ALL_REPOSITORIES_SCOPE,
    REPOSITORY_SCOPE_TYPE,
    scope_node_id,
)


def pat_access_edges(
    lookup: GithubLookup,
    *,
    node_id: str,
    org_node_id: str | None,
    repository_selection: str | None,
    permissions: dict[str, list[str]],
):
    """Declared scope is metadata; a pending request does not confer authority."""
    if not org_node_id:
        return
    targets = []
    if permissions["permissions_organization"]:
        targets.append(org_node_id)
    if permissions["permissions_enterprise"]:
        enterprise_id = lookup.enterprise_id_for_organization(org_node_id)
        if enterprise_id:
            targets.append(enterprise_id)
    if repository_selection == "all":
        targets.append(
            scope_node_id(org_node_id, REPOSITORY_SCOPE_TYPE, ALL_REPOSITORIES_SCOPE)
        )
    for target in targets:
        yield Edge(
            kind=ek.CAN_ACCESS,
            start=EdgePath(value=node_id, match_by="id"),
            end=EdgePath(value=target, match_by="id"),
            properties=EdgeProperties(traversable=False),
        )


def pat_protection_edit_edges(
    lookup: GithubLookup,
    *,
    token_id: str,
    owner_id: str,
    repositories: Iterable[str],
    contents_write: bool,
):
    """Intersect credential grants with effective owner authority on each repository."""
    access = lookup.repository_role_access()
    owner = (nk.USER, owner_id)
    for repository_id in sorted(repositories):
        if not access.has_repository_permission(
            owner, EDIT_REPO_PROTECTIONS, repository_id
        ):
            continue

        targets = [repository_id]
        if contents_write and access.has_repository_permission(
            owner, "write_repo_contents", repository_id
        ):
            targets.extend(
                branch_id
                for (branch_id,) in lookup.branches_with_resolved_protection_rule(
                    repository_id
                )
            )
        for target_id in targets:
            yield Edge(
                kind=ek.CAN_EDIT_PROTECTION,
                start=EdgePath(value=token_id, match_by="id"),
                end=EdgePath(value=target_id, match_by="id"),
                properties=EdgeProperties(traversable=True),
            )


def pat_environment_edit_edges(
    lookup: GithubLookup,
    *,
    token_id: str,
    owner_id: str,
    repositories: Iterable[str],
):
    """Require the PAT owner's effective admin grant on each covered repository."""
    access = lookup.repository_role_access()
    environments = lookup.environment_node_ids_by_repository()
    owner = (nk.USER, owner_id)
    for repository_id in sorted(repositories):
        if (targets := environments.get(repository_id)) and access.has_repository_permission(
            owner, ADMIN_REPO, repository_id
        ):
            for environment_id in targets:
                yield Edge(
                    kind=ek.CAN_EDIT_ENVIRONMENT,
                    start=EdgePath(value=token_id, match_by="id"),
                    end=EdgePath(value=environment_id, match_by="id"),
                    properties=EdgeProperties(traversable=True),
                )
