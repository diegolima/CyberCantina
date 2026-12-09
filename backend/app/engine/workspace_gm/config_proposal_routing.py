"""Shared situational routing (`model_routing.*`) proposal builder and applier for user & admin scopes."""

from __future__ import annotations

import uuid
from typing import Any

from app.config import AppSettings, ModelProfile, ModelRoutingConfig
from app.db.repository import CantinaRepository
from app.engine.workspace_gm.config_proposal_common import (
    PROFILE_SUBFIELD_SPECS,
    ScalarFieldSpec,
    strip_secret_profile_dict,
    strip_secret_routing_dict,
    validate_provider_model_pair,
    validate_routing_rule_count,
    validate_routing_rule_patch,
    validate_scalar_value,
)
from app.engine.workspace_gm.proposals_common import ProposalValidationError
from app.schemas.auth import UserProfile
from app.schemas.workspace_gm import WorkspaceGmChangeItem


def _serialize_rule_dict(rule: Any) -> dict[str, Any]:
    dumped = strip_secret_routing_dict(ModelRoutingConfig(rules=[rule]))
    assert dumped is not None
    return dumped["rules"][0]


def _build_routing_rules_change(
    *,
    field_path: str,
    op: str,
    raw_val: Any,
    target_id: str | None,
    rationale: str,
    routing: ModelRoutingConfig,
    user: UserProfile | None,
    admin_system_only: bool,
    repo: CantinaRepository,
    app_settings: AppSettings,
) -> WorkspaceGmChangeItem:
    rules_by_id = {r.id: r for r in routing.rules}
    if op == "add_item":
        rule_obj = validate_routing_rule_patch(
            raw_val=raw_val,
            existing_rule=None,
            user=user,
            admin_system_only=admin_system_only,
            repo=repo,
            default_actor=app_settings.actor_profile,
            default_clerk=app_settings.clerk_profile,
            app_settings=app_settings,
        )
        return WorkspaceGmChangeItem(
            change_id=f"chg_{uuid.uuid4().hex[:8]}",
            field_path=field_path,
            op="add_item",
            target_id=rule_obj.id,
            label=f"Routing Rule: {rule_obj.name}",
            value_kind="object",
            before=None,
            after=_serialize_rule_dict(rule_obj),
            editable_inline=False,
            rationale=rationale,
        )
    if op == "update_item":
        if not target_id or target_id not in rules_by_id:
            raise ProposalValidationError("Updating a routing rule requires a valid existing 'target_id'.")
        existing_rule = rules_by_id[target_id]
        rule_obj = validate_routing_rule_patch(
            raw_val=raw_val,
            existing_rule=existing_rule,
            user=user,
            admin_system_only=admin_system_only,
            repo=repo,
            default_actor=app_settings.actor_profile,
            default_clerk=app_settings.clerk_profile,
            app_settings=app_settings,
        )
        return WorkspaceGmChangeItem(
            change_id=f"chg_{uuid.uuid4().hex[:8]}",
            field_path=field_path,
            op="update_item",
            target_id=existing_rule.id,
            label=f"Routing Rule: {rule_obj.name}",
            value_kind="object",
            before=_serialize_rule_dict(existing_rule),
            after=_serialize_rule_dict(rule_obj),
            editable_inline=False,
            rationale=rationale,
        )
    if op == "remove_item":
        if not target_id or target_id not in rules_by_id:
            raise ProposalValidationError("Removing a routing rule requires a valid existing 'target_id'.")
        existing_rule = rules_by_id[target_id]
        return WorkspaceGmChangeItem(
            change_id=f"chg_{uuid.uuid4().hex[:8]}",
            field_path=field_path,
            op="remove_item",
            target_id=existing_rule.id,
            label=f"Routing Rule: {existing_rule.name}",
            value_kind="object",
            before=_serialize_rule_dict(existing_rule),
            after=None,
            editable_inline=False,
            rationale=rationale,
        )
    raise ProposalValidationError(f"Unsupported routing rules operation '{op}'.")


def build_routing_change_item(
    *,
    field_path: str,
    op: str,
    raw_val: Any,
    target_id: str | None,
    rationale: str,
    repo: CantinaRepository,
    user: UserProfile | None,
    admin_system_only: bool,
    fallback_classifier: ModelProfile,
    app_settings: AppSettings,
    routing: ModelRoutingConfig,
) -> WorkspaceGmChangeItem:
    """Validate and stage one `model_routing.*` change item."""
    norm = field_path if field_path.startswith("model_routing.") else f"model_routing.{field_path}"
    if norm == "model_routing.enabled" and op == "set":
        val = validate_scalar_value(
            ScalarFieldSpec("Situational Model Routing", "boolean"),
            raw_val,
            field_label="Situational Model Routing",
        )
        return WorkspaceGmChangeItem(
            change_id=f"chg_{uuid.uuid4().hex[:8]}",
            field_path=norm,
            op="set",
            label="Situational Model Routing",
            value_kind="boolean",
            before=bool(routing.enabled),
            after=val,
            editable_inline=False,
            rationale=rationale,
        )
    if norm == "model_routing.fallback_rule_id" and op == "set":
        spec = ScalarFieldSpec("Fallback Routing Rule ID", "string", nullable=True)
        raw_scalar = validate_scalar_value(spec, raw_val, field_label=spec.label)
        val = (raw_scalar or "").strip() or None if isinstance(raw_scalar, str) else None
        if val is not None and not any(r.id == val for r in routing.rules):
            raise ProposalValidationError("Fallback rule ID must reference an existing routing rule.")
        return WorkspaceGmChangeItem(
            change_id=f"chg_{uuid.uuid4().hex[:8]}",
            field_path=norm,
            op="set",
            label=spec.label,
            value_kind="string",
            before=routing.fallback_rule_id,
            after=val,
            editable_inline=True,
            nullable=True,
            rationale=rationale,
        )
    if norm == "model_routing.classifier_profile" and op == "set" and raw_val is None:
        return WorkspaceGmChangeItem(
            change_id=f"chg_{uuid.uuid4().hex[:8]}",
            field_path=norm,
            op="set",
            label="Routing Classifier Profile",
            value_kind="object",
            before=strip_secret_profile_dict(routing.classifier_profile),
            after=None,
            editable_inline=False,
            nullable=True,
            rationale=rationale,
        )
    if norm.startswith("model_routing.classifier_profile.") and op == "set":
        sub = norm.split(".", 2)[2]
        cls_prof = routing.classifier_profile or fallback_classifier
        if sub == "provider_model":
            pair = validate_provider_model_pair(
                raw_val,
                role="routing_classifier",
                user=user,
                admin_system_only=admin_system_only,
                repo=repo,
                app_settings=app_settings,
            )
            before_pair = (
                {"provider_id": routing.classifier_profile.provider_id, "model": routing.classifier_profile.model}
                if routing.classifier_profile
                else None
            )
            return WorkspaceGmChangeItem(
                change_id=f"chg_{uuid.uuid4().hex[:8]}",
                field_path=norm,
                op="set",
                label="Classifier Provider & Model",
                value_kind="object",
                before=before_pair,
                after=pair,
                editable_inline=False,
                rationale=rationale,
            )
        if sub in PROFILE_SUBFIELD_SPECS:
            spec = PROFILE_SUBFIELD_SPECS[sub]
            val = validate_scalar_value(spec, raw_val, field_label=f"Classifier {spec.label}")
            return WorkspaceGmChangeItem(
                change_id=f"chg_{uuid.uuid4().hex[:8]}",
                field_path=norm,
                op="set",
                label=f"Classifier {spec.label}",
                value_kind=spec.value_kind,
                before=getattr(cls_prof, sub, None),
                after=val,
                editable_inline=spec.editable_inline,
                min_value=spec.min_value,
                max_value=spec.max_value,
                nullable=spec.nullable,
                rationale=rationale,
            )
    if norm == "model_routing.rules":
        return _build_routing_rules_change(
            field_path=norm,
            op=op,
            raw_val=raw_val,
            target_id=target_id,
            rationale=rationale,
            routing=routing,
            user=user,
            admin_system_only=admin_system_only,
            repo=repo,
            app_settings=app_settings,
        )
    raise ProposalValidationError(f"Unsupported routing field or operation '{field_path}' ({op}).")


def apply_routing_change(
    routing: ModelRoutingConfig,
    *,
    chg: WorkspaceGmChangeItem,
    eff_val: Any,
    repo: CantinaRepository,
    user: UserProfile | None,
    admin_system_only: bool,
    fallback_classifier: ModelProfile,
    default_actor: ModelProfile,
    default_clerk: ModelProfile,
    app_settings: AppSettings | None = None,
) -> None:
    """Mutate a `ModelRoutingConfig` in place for one validated routing change item."""
    if chg.field_path == "model_routing.enabled":
        routing.enabled = bool(validate_scalar_value(
            ScalarFieldSpec("Situational Model Routing", "boolean"),
            eff_val,
            field_label="Situational Model Routing",
        ))
        return
    if chg.field_path == "model_routing.fallback_rule_id":
        raw_scalar = validate_scalar_value(
            ScalarFieldSpec("Fallback Routing Rule ID", "string", nullable=True),
            eff_val,
            field_label="Fallback Routing Rule ID",
        )
        val = (raw_scalar or "").strip() or None if isinstance(raw_scalar, str) else None
        if val is not None and not any(r.id == val for r in routing.rules):
            raise ProposalValidationError("Fallback rule ID must reference an existing routing rule.")
        routing.fallback_rule_id = val
        return
    if chg.field_path == "model_routing.classifier_profile" and eff_val is None:
        routing.classifier_profile = None
        return
    if chg.field_path.startswith("model_routing.classifier_profile."):
        sub = chg.field_path.split(".", 2)[2]
        if routing.classifier_profile is None:
            routing.classifier_profile = fallback_classifier.model_copy(
                update={
                    "base_url": default_clerk.base_url,
                    "api_key": default_clerk.api_key,
                    "resolved": None,
                }
            )
        if sub == "provider_model":
            pair = validate_provider_model_pair(
                eff_val,
                role="routing_classifier",
                user=user,
                admin_system_only=admin_system_only,
                repo=repo,
                app_settings=app_settings,
            )
            routing.classifier_profile = routing.classifier_profile.model_copy(update=pair)
            return
        if sub in PROFILE_SUBFIELD_SPECS:
            spec = PROFILE_SUBFIELD_SPECS[sub]
            val = validate_scalar_value(spec, eff_val, field_label=f"Classifier {spec.label}")
            routing.classifier_profile = routing.classifier_profile.model_copy(update={sub: val})
            return
    if chg.field_path == "model_routing.rules":
        rules = list(routing.rules)
        if chg.op == "add_item":
            rule_obj = validate_routing_rule_patch(
                raw_val=eff_val,
                existing_rule=None,
                user=user,
                admin_system_only=admin_system_only,
                repo=repo,
                default_actor=default_actor,
                default_clerk=default_clerk,
                app_settings=app_settings,
            )
            if chg.target_id:
                rule_obj = rule_obj.model_copy(update={"id": chg.target_id})
            rules.append(rule_obj)
            validate_routing_rule_count(rules)
            routing.rules = rules
            return
        if chg.op == "update_item":
            idx = next((i for i, r in enumerate(rules) if r.id == chg.target_id), None)
            if idx is None:
                raise ProposalValidationError("Target routing rule no longer exists.")
            rules[idx] = validate_routing_rule_patch(
                raw_val=eff_val,
                existing_rule=rules[idx],
                user=user,
                admin_system_only=admin_system_only,
                repo=repo,
                default_actor=default_actor,
                default_clerk=default_clerk,
                app_settings=app_settings,
            )
            routing.rules = rules
            return
        if chg.op == "remove_item":
            next_rules = [r for r in rules if r.id != chg.target_id]
            if len(next_rules) == len(rules):
                raise ProposalValidationError("Target routing rule no longer exists.")
            routing.rules = next_rules
            if routing.fallback_rule_id == chg.target_id:
                routing.fallback_rule_id = None
            return
    raise ProposalValidationError(f"Unsupported routing field '{chg.field_path}'.")
