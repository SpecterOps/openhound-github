"""
Tests for EnterpriseOrganization.as_node `collected` resolution.

An organization discovered via the enterprise is a stub node. Its `collected`
flag must be derived from the organizations lookup table so that it agrees with
the full Organization node regardless of ingestion order:

    - explicitly collected org (present in lookup) -> collected=True
    - enterprise-only discovered org (absent)       -> collected=False
"""

from unittest.mock import MagicMock

from openhound.sources.opengraph.source import _generate_graph_content

from openhound_github.models import EnterpriseOrganization, EnterpriseTeamOrganization


def _make_org(
    node_id: str = "ORG_NODE_1", login: str = "acme"
) -> EnterpriseOrganization:
    """Construct an enterprise-discovered organization for collection-state tests."""
    org = EnterpriseOrganization(
        id=node_id,
        login=login,
        enterprise_node_id="ENT_NODE_1",
        enterprise_slug="acme-enterprise",
    )
    return org


def test_collected_true_when_org_in_lookup() -> None:
    """An org present in the organizations lookup is marked collected=True."""
    org = _make_org(node_id="ORG_NODE_1", login="acme")
    lookup = MagicMock()
    lookup.org_login_for_id.return_value = "acme"
    org._lookup = lookup

    node = org.as_node

    assert node.properties.collected is True
    lookup.org_login_for_id.assert_called_once_with("ORG_NODE_1")


def test_collected_false_when_org_not_in_lookup() -> None:
    """An enterprise-only discovered org (absent from lookup) is collected=False."""
    org = _make_org(node_id="ORG_NODE_2", login="beta")
    lookup = MagicMock()
    lookup.org_login_for_id.return_value = None
    org._lookup = lookup

    node = org.as_node

    assert node.properties.collected is False
    lookup.org_login_for_id.assert_called_once_with("ORG_NODE_2")


def test_collected_resolved_per_node_id_in_multi_org_enterprise() -> None:
    """Each stub resolves `collected` against its own node_id independently."""
    collected_ids = {"ORG_NODE_COLLECTED"}

    def fake_lookup(node_id: str):
        return "login" if node_id in collected_ids else None

    lookup = MagicMock()
    lookup.org_login_for_id.side_effect = fake_lookup
    lookup.enterprise_id.return_value = "ENT_NODE_1"

    collected_org = _make_org(node_id="ORG_NODE_COLLECTED", login="collected")
    stub_org = _make_org(node_id="ORG_NODE_STUB", login="stub")

    def apply_context(org):
        org._lookup = lookup

    graph = _generate_graph_content(
        [org.model_dump() for org in (collected_org, stub_org)],
        EnterpriseOrganization,
        150,
        apply_context,
    )
    properties_by_id = {
        entry["graph"]["content"]["id"]: entry["graph"]["content"]["properties"]
        for entry in graph
        if entry["graph"]["entity_type"] == "node"
    }
    assert properties_by_id["ORG_NODE_COLLECTED"]["collected"] is True
    assert "collected" not in properties_by_id["ORG_NODE_STUB"]


def test_enterprise_team_organization_links_native_team_directly_to_org() -> None:
    """Verify assignments connect native enterprise teams directly to organizations."""
    assignment = EnterpriseTeamOrganization(
        node_id="ORG_1",
        login="github",
        team_id=16703656,
        enterprise_node_id="E_kgDOAAiv9g",
        enterprise_slug="example-enterprise",
    )
    lookup = MagicMock()
    lookup.enterprise_team_node_id.return_value = "ET_kwDOAAiv9s4A_uCo"
    assignment._lookup = lookup
    edges = list(assignment.edges)
    assert len(edges) == 1
    assert edges[0].kind == "GH_AssignedTo"
    assert edges[0].start.value == "ET_kwDOAAiv9s4A_uCo"
    assert edges[0].end.value == "ORG_1"
    lookup.enterprise_team_node_id.assert_called_once_with("E_kgDOAAiv9g", 16703656)
