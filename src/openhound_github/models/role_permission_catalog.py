"""Collected permission-definition catalogs; these records emit no graph nodes."""

from pydantic import BaseModel, Field


class RolePermissionDefinition(BaseModel):
    name: str
    description: str | None = None


class RolePermissionCatalog(BaseModel):
    org_login: str
    permissions: list[RolePermissionDefinition] = Field(default_factory=list)
    collection_complete: bool = False
