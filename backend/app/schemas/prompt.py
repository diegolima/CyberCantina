"""Schemas for Prompt Presets, Template Customization, Governance, and Documentation."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PromptScope = Literal["preset", "system"]
PromptPresetCategory = Literal["storytelling", "cognition", "wizard"]
SystemPromptCategory = Literal["simulation", "spatial_and_memory", "fallback"]


class PromptVariableDoc(BaseModel):
    name: str
    description: str


class PromptMetadata(BaseModel):
    key: str
    title: str
    description: str
    scope: PromptScope = "preset"
    category: str = "storytelling"
    available_variables: list[PromptVariableDoc] = Field(default_factory=list)
    required_tags: list[str] = Field(default_factory=list)


class PromptEditPermissions(BaseModel):
    storytelling: bool = True
    cognition: bool = False
    wizard: bool = False
    can_manage_custom_presets: bool = True


class PromptPresetRecord(BaseModel):
    id: str
    owner_id: str | None = None
    name: str
    description: str = ""
    is_builtin: bool = False
    prompts: dict[str, str] = Field(default_factory=dict)
    overridden_keys: list[str] = Field(default_factory=list)
    inactive_keys: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str


class PromptPresetCreatePayload(BaseModel):
    name: str
    description: str = ""
    base_preset_id: str | None = None
    prompts: dict[str, str] | None = None


class PromptPresetUpdatePayload(BaseModel):
    name: str | None = None
    description: str | None = None
    prompts: dict[str, str] | None = None


class PromptDefaultsResponse(BaseModel):
    presets: list[PromptPresetRecord]
    defaults: dict[str, str]
    metadata: list[PromptMetadata]
    active_preset_id: str | None = None
    edit_permissions: PromptEditPermissions = Field(default_factory=PromptEditPermissions)


class SystemPromptOverrideRecord(BaseModel):
    prompt_key: str
    template: str
    updated_at: str
    updated_by: str | None = None


class SystemPromptsAdminResponse(BaseModel):
    metadata: list[PromptMetadata]
    defaults: dict[str, str]
    overrides: dict[str, SystemPromptOverrideRecord] = Field(default_factory=dict)
    effective: dict[str, str] = Field(default_factory=dict)


class SystemPromptUpdatePayload(BaseModel):
    template: str
