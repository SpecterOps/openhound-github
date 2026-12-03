from collections.abc import Collection, Iterable, Iterator, Mapping
from typing import TYPE_CHECKING, NamedTuple

from openhound.core.models.entries_dataclass import Edge, EdgePath, EdgeProperties

from openhound_github.kinds import edges as ek

if TYPE_CHECKING:
    from openhound_github.lookup import GithubLookup


REPOSITORY_VARIABLE_ROLE_PERMISSION = "write_repo_contents"
ORGANIZATION_VARIABLE_ROLE_PERMISSION = "write_organization_actions_variables"


class VariableCredentialGrants(NamedTuple):
    repository: bool
    environment: bool
    organization: bool


def fine_grained_variable_grants(
    permissions: Mapping[str, Collection[str]],
) -> VariableCredentialGrants:
    repository = set(permissions["permissions_repository"])
    organization = set(permissions["permissions_organization"])
    return VariableCredentialGrants(
        repository=bool(
            repository & {"actions_variables:read", "actions_variables:write"}
        ),
        environment=bool(repository & {"environments:read", "environments:write"}),
        organization=bool(
            organization
            & {
                "organization_actions_variables:read",
                "organization_actions_variables:write",
            }
        ),
    )


def variable_read_edges(
    lookup: "GithubLookup",
    *,
    source_id: str,
    repository_ids: Iterable[str] = (),
    organization_ids: Iterable[str] = (),
    include_repository_scope: bool = True,
    include_environment_scope: bool = True,
) -> Iterator[Edge]:
    """Emit one edge per variable reached through an authorized scope."""
    target_ids: set[str] = set()
    for organization_id in organization_ids:
        target_ids.update(lookup.organization_variable_targets(organization_id))
    for repository_id in repository_ids:
        targets = lookup.repository_variable_targets(repository_id)
        if include_repository_scope:
            target_ids.update(targets.repository, targets.shared_organization)
        if include_environment_scope:
            target_ids.update(targets.environment)

    for target_id in sorted(target_ids):
        yield Edge(
            kind=ek.CAN_READ_VARIABLE,
            start=EdgePath(value=source_id, match_by="id"),
            end=EdgePath(value=target_id, match_by="id"),
            properties=EdgeProperties(traversable=True),
        )
