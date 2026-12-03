from openhound_github.kinds import nodes as nk


def variable_node_id_prefix(kind: str) -> str:
    return nk.VARIABLE if kind == nk.REPO_VARIABLE else kind


def variable_node_id(kind: str, scope_id: str | None, name: str) -> str:
    """Use the existing scope-specific OpenGraph IDs for Actions variables."""
    return f"{variable_node_id_prefix(kind)}_{scope_id}_{name}"
