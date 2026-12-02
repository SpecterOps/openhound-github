from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING, Any

from openhound.core.models.entries_dataclass import PropertyMatch  # type: ignore[import-untyped]
from pydantic import BaseModel

from openhound_github.kinds import nodes as nk
from openhound_github.workflow_reference_scope import WorkflowReferenceKind

if TYPE_CHECKING:
    from openhound_github.lookup import GithubLookup

ENVIRONMENT_NAME_CONTEXT = "environment:name"


class WorkflowReference(BaseModel):
    name: str
    context: str | None = None


def resolved_reference_node_ids(
    lookup: "GithubLookup",
    references: Iterable[WorkflowReference],
    *,
    kind: WorkflowReferenceKind,
    repository_node_id: str,
    environment: str | None,
) -> Iterator[str]:
    """Resolve each usage reference against the scopes available at evaluation."""
    requests = dict.fromkeys(
        (
            ref.name.upper(),
            None
            if kind == "variable" and ref.context == ENVIRONMENT_NAME_CONTEXT
            else environment,
        )
        for ref in references
    )
    seen_node_ids: set[str] = set()
    for name, available_environment in requests:
        dynamic_environment = (
            available_environment is not None and "${{" in available_environment
        )
        candidates = lookup.workflow_reference_candidates(
            kind,
            name,
            repository_node_id,
            available_environment if not dynamic_environment else None,
            include_all_environments=dynamic_environment,
        )
        for scope in ("environment", "repository", "organization"):
            node_ids = {
                candidate.node_id
                for candidate in candidates
                if candidate.scope == scope
            }
            if node_ids:
                # A dynamic environment can change which same-name target wins.
                if len(node_ids) == 1 and not (
                    scope == "environment" and dynamic_environment
                ):
                    node_id = next(iter(node_ids))
                    if node_id not in seen_node_ids:
                        seen_node_ids.add(node_id)
                        yield node_id
                break


def resolved_secret_targets(
    lookup: Any,
    references: Iterable[WorkflowReference],
    *,
    repository_node_id: str,
    org_login: str,
    org_node_id: str | None,
    environment: str | None,
) -> Iterator[tuple[str, list[PropertyMatch]]]:
    """Resolve statically referenced secret names to graph targets by scope."""
    for ref in references:
        if lookup.repo_secret(ref.name, repository_node_id):
            yield (
                nk.REPO_SECRET,
                [
                    PropertyMatch(key="name", value=ref.name.upper()),
                    PropertyMatch(key="repository_id", value=repository_node_id),
                ],
            )

        if lookup.org_secret(ref.name, org_login):
            yield (
                nk.ORG_SECRET,
                [
                    PropertyMatch(key="name", value=ref.name.upper()),
                    PropertyMatch(key="environmentid", value=org_node_id),
                ],
            )

        if environment and "${{" not in environment:
            if lookup.environment_secret_for_environment(
                ref.name, repository_node_id, environment
            ):
                yield (
                    nk.ENVIRONMENT_SECRET,
                    [
                        PropertyMatch(key="name", value=ref.name.upper()),
                        PropertyMatch(
                            key="deployment_environment_name",
                            value=environment,
                        ),
                        PropertyMatch(key="repository_id", value=repository_node_id),
                    ],
                )
