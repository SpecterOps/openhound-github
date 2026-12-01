from dataclasses import dataclass
from datetime import datetime

from openhound.core.asset import BaseAsset, EdgeDef, NodeDef
from openhound.core.models.entries_dataclass import Edge, EdgePath, EdgeProperties
from pydantic import BaseModel

from openhound_github.graph import GHNode, GHNodeProperties
from openhound_github.kinds import edges as ek
from openhound_github.kinds import nodes as nk
from openhound_github.main import app
from openhound_github.secret_scanning_ids import collected_secret_scanning_alert_node_id


class Owner(BaseModel):
    login: str
    id: int
    node_id: str
    type: str


class ResolvedBy(BaseModel):
    login: str
    id: int
    node_id: str
    type: str


class Repository(BaseModel):
    id: int
    node_id: str
    name: str
    full_name: str
    private: bool
    owner: Owner | None = None


@dataclass
class GHSecretScanningAlertProperties(GHNodeProperties):
    """Secret scanning alert properties; Explore queries live in the schema.

    Attributes:
        alert_id: Repository-local GitHub alert number from the REST API.
        repository_name: The name of the repository where the secret was detected.
        secret_type: The type of secret detected (e.g., `github_personal_access_token`, `aws_access_key_id`).
        secret_type_display_name: A human-readable name for the secret type.
        validity: The validity status of the detected secret (e.g., `active`, `inactive`, `unknown`).
        state: The alert state (e.g., `open`, `resolved`).
        url: The HTML URL to view the alert on GitHub.
    """

    # TODO: Check the following fields
    # repository_id, repository_url, created_at, updated_at

    alert_id: int | None = None
    repository_name: str | None = None
    repository_private: bool | None = None
    secret_type: str | None = None
    secret_type_display_name: str | None = None
    validity: str | None = None
    state: str | None = None
    url: str | None = None


@app.asset(
    node=NodeDef(
        kind=nk.SECRET_SCANNING_ALERT,
        description="GitHub Secret Scanning Alert",
        icon="key",
        properties=GHSecretScanningAlertProperties,
    ),
    edges=[
        *[
            EdgeDef(
                start=kind,
                end=nk.SECRET_SCANNING_ALERT,
                kind=ek.CAN_READ_SECRET_SCANNING_ALERT,
                description="Credential grants and applicable owner authority permit reading this alert",
                traversable=True,
            )
            for kind in (
                nk.APP_INSTALLATION,
                nk.PERSONAL_ACCESS_TOKEN,
                nk.CLASSIC_PERSONAL_ACCESS_TOKEN,
            )
        ],
        EdgeDef(
            start=nk.ORGANIZATION,
            end=nk.SECRET_SCANNING_ALERT,
            kind=ek.CONTAINS,
            description="Org contains secret scanning alert",
            traversable=False,
        ),
        EdgeDef(
            start=nk.REPOSITORY,
            end=nk.SECRET_SCANNING_ALERT,
            kind=ek.CONTAINS,
            description="Repository contains secret scanning alert",
            traversable=False,
        ),
        EdgeDef(
            start=nk.REPO_ROLE,
            end=nk.SECRET_SCANNING_ALERT,
            kind=ek.CAN_READ_SECRET_SCANNING_ALERT,
            description="Repository role can read secret scanning alert",
            traversable=True,
        ),
        EdgeDef(
            start=nk.ORG_ROLE,
            end=nk.SECRET_SCANNING_ALERT,
            kind=ek.CAN_READ_SECRET_SCANNING_ALERT,
            description="Organization role can read secret scanning alert",
            traversable=True,
        ),
        EdgeDef(
            start=nk.SECRET_SCANNING_ALERT,
            end=nk.USER,
            kind=ek.VALID_TOKEN,
            description="Alert secret is a valid PAT for this user",
            traversable=True,
        ),
    ],
)
class SecretScanningAlert(BaseAsset):
    """One record from `secret_scanning_alerts` → one GH_SecretScanningAlert node + edges."""

    number: int
    created_at: datetime
    url: str
    html_url: str
    state: str
    resolution: str | None = None
    resolved_at: datetime | None = None
    resolved_by: ResolvedBy | None = None
    secret_type: str
    secret_type_display_name: str | None = None
    secret: str | None = None
    repository: Repository | None = None
    push_protection_bypassed: bool | None = None
    push_protection_bypassed_by: ResolvedBy | None = None
    push_protection_bypassed_at: datetime | None = None
    resolution_comment: str | None = None
    validity: str | None = None

    # Additional
    org_login: str
    valid_token_user_node_id: str | None = (
        None  # based on lookup of users with valid tokens matching the secret
    )

    @property
    def node_id(self) -> str | None:
        return collected_secret_scanning_alert_node_id(
            self.repository.id if self.repository else None, self.number
        )

    @property
    def org_node_id(self) -> str | None:
        if self.repository and self.repository.owner:
            return self.repository.owner.node_id
        return self._lookup.org_id_for_login(self.org_login)

    @property
    def as_node(self) -> GHNode | None:
        aid = self.node_id
        if aid is None:
            return None
        target = None
        lookup = getattr(self, "_lookup", None)
        if lookup is not None:
            target = lookup.secret_scanning_access().target_for_alert(
                self.number,
                self.repository.model_dump() if self.repository else None,
                self.org_login,
            )
            if target is None:
                return None
        repo_name = self.repository.name if self.repository else self.org_login
        label = self.secret_type or "secret alert"
        return GHNode(
            kinds=[nk.SECRET_SCANNING_ALERT],
            properties=GHSecretScanningAlertProperties(
                name=f"{repo_name}-{self.number}-{label}",
                displayname=f"{label} in {repo_name}",
                node_id=aid,
                alert_id=self.number,
                environmentid=self.org_node_id,
                repository_name=self.repository.name if self.repository else "",
                repository_private=target.private
                if target
                else self.repository.private,
                secret_type=self.secret_type,
                secret_type_display_name=self.secret_type_display_name,
                validity=self.validity,
                state=self.state,
                url=self.url,
            ),
        )

    @property
    def _contains_edges(self):
        if self.repository:
            yield Edge(
                kind=ek.CONTAINS,
                start=EdgePath(value=self.repository.node_id, match_by="id"),
                end=EdgePath(value=self.node_id, match_by="id"),
                properties=EdgeProperties(traversable=False),
            )

        if self.org_node_id:
            yield Edge(
                kind=ek.CONTAINS,
                start=EdgePath(value=self.org_node_id, match_by="id"),
                end=EdgePath(value=self.node_id, match_by="id"),
                properties=EdgeProperties(traversable=False),
            )

    @property
    def _valid_token_edge(self):
        if self.valid_token_user_node_id:
            yield Edge(
                kind=ek.VALID_TOKEN,
                start=EdgePath(value=self.node_id, match_by="id"),
                end=EdgePath(value=self.valid_token_user_node_id, match_by="id"),
                properties=EdgeProperties(traversable=True),
            )

    @property
    def edges(self):
        if self.node_id is None:
            return
        access = self._lookup.secret_scanning_access()
        target = access.target_for_alert(
            self.number,
            self.repository.model_dump() if self.repository else None,
            self.org_login,
        )
        if target is None:
            return
        yield from self._contains_edges
        yield from self._valid_token_edge
        yield from access.role_edges(target)
