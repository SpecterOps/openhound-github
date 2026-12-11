import json
import logging
from dataclasses import dataclass
from functools import cached_property
from typing import Any, cast

from openhound.core.asset import BaseAsset, EdgeDef, NodeDef
from openhound.core.models.entries_dataclass import Edge, EdgePath, EdgeProperties

from openhound_github.graph import GHNode, GHNodeProperties
from openhound_github.kinds import edges as ek
from openhound_github.kinds import nodes as nk
from openhound_github.main import app
from openhound_github.ruleset_refs import RulesetRefCondition

logger = logging.getLogger(__name__)


@dataclass
class RulesetBypassProperties(EdgeProperties):
    bypass_mode: str | None = None


@dataclass
class GHRulesetProperties(GHNodeProperties):
    github_id: int
    github_node_id: str
    source: str | None
    source_type: str | None
    target: str | None
    enforcement: str | None
    repository_ids: list[str]
    details_available: bool
    conditions: str | None
    rules: str | None
    bypass_actors: str | None
    bypass_actor_count: int | None
    created_at: str | None
    updated_at: str | None


@app.asset(
    node=NodeDef(
        kind=nk.RULESET,
        description="GitHub branch ruleset",
        icon="shield",
        properties=GHRulesetProperties,
    ),
    edges=[
        EdgeDef(
            start=owner_kind,
            end=nk.RULESET,
            kind=ek.CONTAINS,
            description="Contains a ruleset defined at this level",
            traversable=False,
        )
        for owner_kind in (nk.REPOSITORY, nk.ORGANIZATION)
    ]
    + [
        EdgeDef(
            start=nk.RULESET,
            end=nk.REPOSITORY,
            kind=ek.APPLIES_TO,
            description="GitHub lists the ruleset as applicable to the repository",
            traversable=False,
        ),
        EdgeDef(
            start=nk.RULESET,
            end=nk.BRANCH,
            kind=ek.PROTECTED_BY,
            description="Active ruleset targets the branch",
            traversable=False,
        ),
        *[
            EdgeDef(
                start=kind,
                end=nk.RULESET,
                kind=ek.BYPASS_RULESET,
                description="Actor is listed as a bypass actor on the ruleset",
                traversable=False,
            )
            for kind in (nk.USER, nk.TEAM, nk.APP)
        ],
    ],
)
class Ruleset(BaseAsset):
    """One applicability record from a repository's branch ruleset list."""

    ruleset_id: str
    github_id: int
    repository_node_id: str
    summary: dict[str, Any]
    details: dict[str, Any] | None = None
    bypass_actor_count: int | None = None

    @cached_property
    def as_node(self) -> GHNode | None:
        inventory = self._lookup.take_ruleset_inventory(self.ruleset_id)
        if inventory is None:
            return None

        repository_ids, summary_json, details, bypass_actor_count = inventory
        summary = json.loads(summary_json)
        policy = json.loads(details) if details is not None else summary
        github_node_id = policy.get("node_id") or summary.get("node_id")
        if not isinstance(github_node_id, str) or not github_node_id.strip():
            logger.warning("Skipping ruleset %s: missing GitHub node ID", self.ruleset_id)
            return None
        name = policy["name"]
        source = policy.get("source")
        source_type = policy.get("source_type")
        owner_kind = {
            "Repository": nk.REPO_RULESET,
            "Organization": nk.ORG_RULESET,
        }.get(source_type)
        bypass_actors = policy.get("bypass_actors")
        if isinstance(bypass_actors, list):
            bypass_actor_count = len(bypass_actors)
        environment_id = None
        if source and source_type == "Repository":
            environment_id = self._lookup.org_id_for_login(source.split("/", 1)[0])
        elif source and source_type == "Organization":
            environment_id = self._lookup.org_id_for_login(source)

        def json_property(key: str) -> str | None:
            value = policy.get(key)
            return json.dumps(value) if value is not None else None

        return GHNode(
            kinds=[owner_kind, nk.RULESET] if owner_kind else [nk.RULESET],
            properties=GHRulesetProperties(
                name=name,
                displayname=name,
                node_id=github_node_id,
                environmentid=environment_id,
                github_id=self.github_id,
                github_node_id=github_node_id,
                source=source,
                source_type=source_type,
                target=policy.get("target"),
                enforcement=policy.get("enforcement"),
                repository_ids=repository_ids,
                details_available=details is not None,
                conditions=json_property("conditions"),
                rules=json_property("rules"),
                bypass_actors=json_property("bypass_actors"),
                bypass_actor_count=bypass_actor_count,
                created_at=policy.get("created_at"),
                updated_at=policy.get("updated_at"),
            ),
        )

    @property
    def edges(self):
        node = self.as_node
        if node is None:
            return

        properties = cast(GHRulesetProperties, node.properties)
        ruleset = EdgePath(value=node.id, match_by="id")
        owner_id = None
        if properties.source_type == "Repository" and properties.source:
            candidate = self._lookup.repository_node_id_for_full_name(properties.source)
            if candidate in properties.repository_ids:
                owner_id = candidate
        elif properties.source_type == "Organization":
            owner_id = properties.environmentid

        if owner_id:
            yield Edge(
                kind=ek.CONTAINS,
                start=EdgePath(value=owner_id, match_by="id"),
                end=ruleset,
                properties=EdgeProperties(traversable=False),
            )
        for repository_id in properties.repository_ids:
            yield Edge(
                kind=ek.APPLIES_TO,
                start=ruleset,
                end=EdgePath(value=repository_id, match_by="id"),
                properties=EdgeProperties(traversable=False),
            )
        yield from self._bypass_edges(ruleset, properties.bypass_actors)
        if properties.enforcement == "active" and properties.conditions is not None:
            condition = RulesetRefCondition.from_conditions(
                json.loads(properties.conditions)
            )
            if condition is not None:
                yield from self._branch_edges(
                    ruleset, condition, properties.repository_ids
                )

    def _branch_edges(
        self,
        ruleset: EdgePath,
        condition: RulesetRefCondition,
        repository_ids: list[str],
    ):
        for (
            branch_id,
            branch_name,
            default_branch,
        ) in self._lookup.ruleset_branch_candidates(repository_ids):
            if condition.matches(branch_name, default_branch):
                yield Edge(
                    kind=ek.PROTECTED_BY,
                    start=ruleset,
                    end=EdgePath(value=branch_id, match_by="id"),
                    properties=EdgeProperties(traversable=False),
                )

    def _bypass_edges(self, ruleset: EdgePath, actors_json: str | None):
        if actors_json is None:
            return
        actors = json.loads(actors_json)
        if not isinstance(actors, list):
            return

        modes_by_actor: dict[str, set[str | None]] = {}
        for actor in actors:
            if not isinstance(actor, dict):
                continue
            actor_id = actor.get("actor_id")
            actor_type = actor.get("actor_type")
            if type(actor_id) is not int or not isinstance(actor_type, str):
                continue
            if node_id := self._lookup.ruleset_bypass_actor_node_id(
                actor_type, actor_id
            ):
                mode = actor.get("bypass_mode")
                modes_by_actor.setdefault(node_id, set()).add(
                    mode if isinstance(mode, str) else None
                )

        for actor_id, modes in modes_by_actor.items():
            yield Edge(
                kind=ek.BYPASS_RULESET,
                start=EdgePath(value=actor_id, match_by="id"),
                end=ruleset,
                properties=RulesetBypassProperties(
                    bypass_mode=next(iter(modes)) if len(modes) == 1 else None,
                    traversable=False,
                ),
            )
