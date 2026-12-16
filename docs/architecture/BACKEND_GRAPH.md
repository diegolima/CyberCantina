# Backend Architecture & Dependency Graph

Source of truth: [backend/tach.toml](../../backend/tach.toml) validated by `tach check`.

## Declared Domain Boundaries

| Module | Allowed `depends_on` |
| :--- | :--- |
| `app.auth` | `app.config`, `app.db`, `app.providers`, `app.schemas` |
| `app.config` | `app.providers` |
| `app.db` | `app.config`, `app.engine.affective_engine`, `app.engine.movement`, `app.engine.parties`, `app.engine.spatial_access`, `app.errors`, `app.prompts`, `app.providers`, `app.schemas`, `app.security` |
| `app.dependencies` | `app.auth`, `app.config`, `app.db`, `app.providers`, `app.schemas`, `app.security` |
| `app.engine` | *(leaf / none)* |
| `app.engine.affective` | `app.schemas` |
| `app.engine.affective_engine` | `app.engine.affective`, `app.schemas` |
| `app.engine.appointment_extractor` | `app.config`, `app.engine.llm_client`, `app.engine.movement`, `app.engine.telemetry`, `app.prompts`, `app.schemas`, `app.security` |
| `app.engine.appointment_outcome_effects` | `app.engine.affective_engine`, `app.engine.movement`, `app.schemas` |
| `app.engine.bundled_activation` | `app.engine.mentions`, `app.schemas` |
| `app.engine.chapter_novelizer` | `app.config`, `app.engine.llm_client`, `app.prompts`, `app.schemas`, `app.security` |
| `app.engine.chapter_routing` | `app.config`, `app.engine.model_router`, `app.schemas` |
| `app.engine.char_agent` | `app.config`, `app.engine.affective_engine`, `app.engine.llm_client`, `app.engine.mentions`, `app.engine.movement`, `app.engine.parties`, `app.engine.telemetry`, `app.prompts`, `app.schemas` |
| `app.engine.character_agent` | `app.config`, `app.engine.affective_engine`, `app.engine.char_agent`, `app.engine.llm_client`, `app.engine.mentions`, `app.engine.movement`, `app.engine.parties`, `app.prompts`, `app.schemas` |
| `app.engine.choices` | `app.engine.phase1_pre`, `app.schemas` |
| `app.engine.clerk` | `app.config`, `app.db`, `app.engine.affective_engine`, `app.engine.appointment_extractor`, `app.engine.appointment_outcome_effects`, `app.engine.bundled_activation`, `app.engine.character_agent`, `app.engine.llm_client`, `app.engine.mentions`, `app.engine.movement`, `app.engine.parties`, `app.engine.phase2_context`, `app.engine.routine_extractor`, `app.engine.spatial_access`, `app.engine.spatial_geometry`, `app.engine.telemetry`, `app.engine.workspace_gm`, `app.engine.world_clock`, `app.prompts`, `app.schemas`, `app.security` |
| `app.engine.clerk_placement` | `app.config`, `app.engine.llm_client`, `app.prompts`, `app.schemas` |
| `app.engine.cognition` | `app.config`, `app.engine.affective_engine`, `app.engine.choices`, `app.engine.llm_client`, `app.engine.mentions`, `app.engine.movement`, `app.engine.parties`, `app.engine.phase2_context`, `app.engine.spatial_access`, `app.engine.spatial_geometry`, `app.engine.telemetry`, `app.prompts`, `app.schemas` |
| `app.engine.context` | `app.config`, `app.db`, `app.engine.affective_engine`, `app.engine.choices`, `app.engine.mentions`, `app.engine.movement`, `app.engine.parties`, `app.engine.spatial_access`, `app.engine.telemetry`, `app.engine.workspace_gm`, `app.engine.world_clock`, `app.prompts`, `app.providers`, `app.schemas` |
| `app.engine.fast_travel` | `app.engine.affective_engine`, `app.engine.appointment_outcome_effects`, `app.engine.bundled_activation`, `app.engine.fast_travel_routing`, `app.engine.mentions`, `app.engine.movement`, `app.engine.parties`, `app.engine.spatial_access`, `app.engine.world_clock`, `app.schemas` |
| `app.engine.fast_travel_routing` | `app.engine.movement`, `app.engine.spatial_access`, `app.schemas` |
| `app.engine.game_mechanics` | *(leaf / none)* |
| `app.engine.gm_codex` | `app.config`, `app.db`, `app.engine.gm_talk`, `app.engine.llm_client`, `app.prompts`, `app.providers`, `app.schemas`, `app.security` |
| `app.engine.gm_talk` | `app.config`, `app.db`, `app.engine.bundled_activation`, `app.engine.game_mechanics`, `app.engine.movement`, `app.engine.parties`, `app.prompts`, `app.schemas`, `app.security` |
| `app.engine.gm_tools` | `app.config`, `app.db`, `app.engine.game_mechanics`, `app.engine.gm_codex`, `app.engine.gm_talk`, `app.engine.llm_client`, `app.engine.movement`, `app.engine.npc_draft_hydration`, `app.engine.parties`, `app.engine.spatial_access`, `app.providers`, `app.schemas`, `app.security` |
| `app.engine.llm` | `app.config`, `app.engine.telemetry`, `app.providers`, `app.schemas`, `app.security` |
| `app.engine.llm_client` | `app.config`, `app.engine.llm`, `app.engine.telemetry`, `app.providers`, `app.schemas`, `app.security` |
| `app.engine.mentions` | `app.schemas` |
| `app.engine.model_router` | `app.config`, `app.engine.chapter_routing`, `app.engine.llm_client`, `app.engine.telemetry`, `app.prompts`, `app.providers`, `app.schemas`, `app.security` |
| `app.engine.movement` | `app.engine.spatial_access`, `app.engine.world_clock`, `app.schemas` |
| `app.engine.npc_draft_hydration` | `app.schemas` |
| `app.engine.parties` | `app.engine.movement`, `app.engine.spatial_access`, `app.schemas` |
| `app.engine.phase1_pre` | `app.config`, `app.engine.affective_engine`, `app.engine.choices`, `app.engine.llm_client`, `app.engine.mentions`, `app.engine.model_router`, `app.engine.movement`, `app.engine.npc_draft_hydration`, `app.engine.parties`, `app.engine.spatial_access`, `app.engine.spatial_geometry`, `app.engine.telemetry`, `app.prompts`, `app.schemas` |
| `app.engine.phase2_context` | `app.config`, `app.db`, `app.engine.affective_engine`, `app.engine.context`, `app.engine.mentions`, `app.engine.parties`, `app.engine.world_clock`, `app.prompts`, `app.schemas` |
| `app.engine.phase3_actor` | `app.engine.llm_client`, `app.engine.phase3_cognition`, `app.engine.phase4_prose`, `app.schemas` |
| `app.engine.phase3_cognition` | `app.config`, `app.engine.affective_engine`, `app.engine.cognition`, `app.engine.llm_client`, `app.engine.mentions`, `app.engine.movement`, `app.engine.parties`, `app.engine.phase2_context`, `app.prompts`, `app.schemas` |
| `app.engine.phase4_clerk` | `app.engine.phase5_clerk` |
| `app.engine.phase4_prose` | `app.config`, `app.engine.llm_client`, `app.engine.mentions`, `app.engine.movement`, `app.engine.parties`, `app.engine.phase3_cognition`, `app.engine.telemetry`, `app.schemas` |
| `app.engine.phase5_clerk` | `app.config`, `app.db`, `app.engine.affective_engine`, `app.engine.appointment_extractor`, `app.engine.character_agent`, `app.engine.clerk`, `app.engine.llm_client`, `app.engine.mentions`, `app.engine.movement`, `app.engine.parties`, `app.engine.phase2_context`, `app.engine.world_clock`, `app.prompts`, `app.schemas` |
| `app.engine.pov_handover` | `app.config`, `app.engine.context`, `app.engine.llm_client`, `app.engine.mentions`, `app.schemas` |
| `app.engine.pov_rewriter` | `app.config`, `app.engine.context`, `app.engine.llm_client`, `app.engine.mentions`, `app.schemas`, `app.security` |
| `app.engine.prop_spawn` | `app.config`, `app.engine.llm_client`, `app.engine.telemetry`, `app.prompts`, `app.schemas` |
| `app.engine.routine_extractor` | `app.config`, `app.engine.llm_client`, `app.engine.movement`, `app.engine.telemetry`, `app.prompts`, `app.providers`, `app.schemas`, `app.security` |
| `app.engine.spatial_access` | `app.schemas` |
| `app.engine.spatial_geometry` | `app.schemas` |
| `app.engine.telemetry` | `app.schemas` |
| `app.engine.workspace_gm` | `app.config`, `app.db`, `app.engine.game_mechanics`, `app.engine.gm_talk`, `app.engine.llm_client`, `app.engine.npc_draft_hydration`, `app.providers`, `app.schemas`, `app.security` |
| `app.engine.world_clock` | `app.schemas` |
| `app.errors` | *(leaf / none)* |
| `app.housekeeping` | `app.config`, `app.db`, `app.errors`, `app.schemas`, `app.security` |
| `app.main` | `app.auth`, `app.config`, `app.db`, `app.dependencies`, `app.engine.llm_client`, `app.errors`, `app.housekeeping`, `app.providers`, `app.routers`, `app.security` |
| `app.prompts` | *(leaf / none)* |
| `app.providers` | `app.config`, `app.db`, `app.schemas`, `app.security` |
| `app.routers` | `app.auth`, `app.config`, `app.db`, `app.dependencies`, `app.engine.affective_engine`, `app.engine.bundled_activation`, `app.engine.chapter_novelizer`, `app.engine.chapter_routing`, `app.engine.choices`, `app.engine.clerk_placement`, `app.engine.fast_travel`, `app.engine.fast_travel_routing`, `app.engine.gm_codex`, `app.engine.gm_talk`, `app.engine.gm_tools`, `app.engine.llm_client`, `app.engine.mentions`, `app.engine.model_router`, `app.engine.movement`, `app.engine.npc_draft_hydration`, `app.engine.parties`, `app.engine.phase1_pre`, `app.engine.phase2_context`, `app.engine.phase3_actor`, `app.engine.phase3_cognition`, `app.engine.phase4_clerk`, `app.engine.phase4_prose`, `app.engine.phase5_clerk`, `app.engine.pov_handover`, `app.engine.pov_rewriter`, `app.engine.prop_spawn`, `app.engine.routine_extractor`, `app.engine.spatial_access`, `app.engine.spatial_geometry`, `app.engine.telemetry`, `app.engine.workspace_gm`, `app.engine.world_clock`, `app.errors`, `app.housekeeping`, `app.prompts`, `app.providers`, `app.schemas`, `app.security`, `app.services`, `app.wizards` |
| `app.schemas` | `app.config` |
| `app.security` | *(leaf / none)* |
| `app.services` | `app.config`, `app.db`, `app.dependencies`, `app.schemas`, `app.security`, `app.wizards` |
| `app.wizards` | `app.config`, `app.db`, `app.engine.llm_client`, `app.errors`, `app.prompts`, `app.schemas` |

## Full Module Graph (`tach show --mermaid`)

```mermaid
graph TD
    app.auth --> app.config
    app.auth --> app.db
    app.auth --> app.providers
    app.auth --> app.schemas
    app.config --> app.providers
    app.db --> app.config
    app.db --> app.engine.affective_engine
    app.db --> app.engine.movement
    app.db --> app.engine.parties
    app.db --> app.engine.spatial_access
    app.db --> app.errors
    app.db --> app.prompts
    app.db --> app.providers
    app.db --> app.schemas
    app.db --> app.security
    app.dependencies --> app.auth
    app.dependencies --> app.config
    app.dependencies --> app.db
    app.dependencies --> app.providers
    app.dependencies --> app.schemas
    app.dependencies --> app.security
    app.engine
    app.engine.affective --> app.schemas
    app.engine.affective_engine --> app.engine.affective
    app.engine.affective_engine --> app.schemas
    app.engine.appointment_extractor --> app.config
    app.engine.appointment_extractor --> app.engine.llm_client
    app.engine.appointment_extractor --> app.engine.movement
    app.engine.appointment_extractor --> app.engine.telemetry
    app.engine.appointment_extractor --> app.prompts
    app.engine.appointment_extractor --> app.schemas
    app.engine.appointment_extractor --> app.security
    app.engine.appointment_outcome_effects --> app.engine.affective_engine
    app.engine.appointment_outcome_effects --> app.engine.movement
    app.engine.appointment_outcome_effects --> app.schemas
    app.engine.bundled_activation --> app.engine.mentions
    app.engine.bundled_activation --> app.schemas
    app.engine.chapter_novelizer --> app.config
    app.engine.chapter_novelizer --> app.engine.llm_client
    app.engine.chapter_novelizer --> app.prompts
    app.engine.chapter_novelizer --> app.schemas
    app.engine.chapter_novelizer --> app.security
    app.engine.chapter_routing --> app.config
    app.engine.chapter_routing --> app.engine.model_router
    app.engine.chapter_routing --> app.schemas
    app.engine.char_agent --> app.config
    app.engine.char_agent --> app.engine.affective_engine
    app.engine.char_agent --> app.engine.llm_client
    app.engine.char_agent --> app.engine.mentions
    app.engine.char_agent --> app.engine.movement
    app.engine.char_agent --> app.engine.parties
    app.engine.char_agent --> app.engine.telemetry
    app.engine.char_agent --> app.prompts
    app.engine.char_agent --> app.schemas
    app.engine.character_agent --> app.config
    app.engine.character_agent --> app.engine.affective_engine
    app.engine.character_agent --> app.engine.char_agent
    app.engine.character_agent --> app.engine.llm_client
    app.engine.character_agent --> app.engine.mentions
    app.engine.character_agent --> app.engine.movement
    app.engine.character_agent --> app.engine.parties
    app.engine.character_agent --> app.prompts
    app.engine.character_agent --> app.schemas
    app.engine.choices --> app.engine.phase1_pre
    app.engine.choices --> app.schemas
    app.engine.clerk --> app.config
    app.engine.clerk --> app.db
    app.engine.clerk --> app.engine.affective_engine
    app.engine.clerk --> app.engine.appointment_extractor
    app.engine.clerk --> app.engine.appointment_outcome_effects
    app.engine.clerk --> app.engine.bundled_activation
    app.engine.clerk --> app.engine.character_agent
    app.engine.clerk --> app.engine.llm_client
    app.engine.clerk --> app.engine.mentions
    app.engine.clerk --> app.engine.movement
    app.engine.clerk --> app.engine.parties
    app.engine.clerk --> app.engine.phase2_context
    app.engine.clerk --> app.engine.routine_extractor
    app.engine.clerk --> app.engine.spatial_access
    app.engine.clerk --> app.engine.spatial_geometry
    app.engine.clerk --> app.engine.telemetry
    app.engine.clerk --> app.engine.workspace_gm
    app.engine.clerk --> app.engine.world_clock
    app.engine.clerk --> app.prompts
    app.engine.clerk --> app.schemas
    app.engine.clerk --> app.security
    app.engine.clerk_placement --> app.config
    app.engine.clerk_placement --> app.engine.llm_client
    app.engine.clerk_placement --> app.prompts
    app.engine.clerk_placement --> app.schemas
    app.engine.cognition --> app.config
    app.engine.cognition --> app.engine.affective_engine
    app.engine.cognition --> app.engine.choices
    app.engine.cognition --> app.engine.llm_client
    app.engine.cognition --> app.engine.mentions
    app.engine.cognition --> app.engine.movement
    app.engine.cognition --> app.engine.parties
    app.engine.cognition --> app.engine.phase2_context
    app.engine.cognition --> app.engine.spatial_access
    app.engine.cognition --> app.engine.spatial_geometry
    app.engine.cognition --> app.engine.telemetry
    app.engine.cognition --> app.prompts
    app.engine.cognition --> app.schemas
    app.engine.context --> app.config
    app.engine.context --> app.db
    app.engine.context --> app.engine.affective_engine
    app.engine.context --> app.engine.choices
    app.engine.context --> app.engine.mentions
    app.engine.context --> app.engine.movement
    app.engine.context --> app.engine.parties
    app.engine.context --> app.engine.spatial_access
    app.engine.context --> app.engine.telemetry
    app.engine.context --> app.engine.workspace_gm
    app.engine.context --> app.engine.world_clock
    app.engine.context --> app.prompts
    app.engine.context --> app.providers
    app.engine.context --> app.schemas
    app.engine.fast_travel --> app.engine.affective_engine
    app.engine.fast_travel --> app.engine.appointment_outcome_effects
    app.engine.fast_travel --> app.engine.bundled_activation
    app.engine.fast_travel --> app.engine.fast_travel_routing
    app.engine.fast_travel --> app.engine.mentions
    app.engine.fast_travel --> app.engine.movement
    app.engine.fast_travel --> app.engine.parties
    app.engine.fast_travel --> app.engine.spatial_access
    app.engine.fast_travel --> app.engine.world_clock
    app.engine.fast_travel --> app.schemas
    app.engine.fast_travel_routing --> app.engine.movement
    app.engine.fast_travel_routing --> app.engine.spatial_access
    app.engine.fast_travel_routing --> app.schemas
    app.engine.game_mechanics
    app.engine.gm_codex --> app.config
    app.engine.gm_codex --> app.db
    app.engine.gm_codex --> app.engine.gm_talk
    app.engine.gm_codex --> app.engine.llm_client
    app.engine.gm_codex --> app.prompts
    app.engine.gm_codex --> app.providers
    app.engine.gm_codex --> app.schemas
    app.engine.gm_codex --> app.security
    app.engine.gm_talk --> app.config
    app.engine.gm_talk --> app.db
    app.engine.gm_talk --> app.engine.bundled_activation
    app.engine.gm_talk --> app.engine.game_mechanics
    app.engine.gm_talk --> app.engine.movement
    app.engine.gm_talk --> app.engine.parties
    app.engine.gm_talk --> app.prompts
    app.engine.gm_talk --> app.schemas
    app.engine.gm_talk --> app.security
    app.engine.gm_tools --> app.config
    app.engine.gm_tools --> app.db
    app.engine.gm_tools --> app.engine.game_mechanics
    app.engine.gm_tools --> app.engine.gm_codex
    app.engine.gm_tools --> app.engine.gm_talk
    app.engine.gm_tools --> app.engine.llm_client
    app.engine.gm_tools --> app.engine.movement
    app.engine.gm_tools --> app.engine.npc_draft_hydration
    app.engine.gm_tools --> app.engine.parties
    app.engine.gm_tools --> app.engine.spatial_access
    app.engine.gm_tools --> app.providers
    app.engine.gm_tools --> app.schemas
    app.engine.gm_tools --> app.security
    app.engine.llm --> app.config
    app.engine.llm --> app.engine.telemetry
    app.engine.llm --> app.providers
    app.engine.llm --> app.schemas
    app.engine.llm --> app.security
    app.engine.llm_client --> app.config
    app.engine.llm_client --> app.engine.llm
    app.engine.llm_client --> app.engine.telemetry
    app.engine.llm_client --> app.providers
    app.engine.llm_client --> app.schemas
    app.engine.llm_client --> app.security
    app.engine.mentions --> app.schemas
    app.engine.model_router --> app.config
    app.engine.model_router --> app.engine.chapter_routing
    app.engine.model_router --> app.engine.llm_client
    app.engine.model_router --> app.engine.telemetry
    app.engine.model_router --> app.prompts
    app.engine.model_router --> app.providers
    app.engine.model_router --> app.schemas
    app.engine.model_router --> app.security
    app.engine.movement --> app.engine.spatial_access
    app.engine.movement --> app.engine.world_clock
    app.engine.movement --> app.schemas
    app.engine.npc_draft_hydration --> app.schemas
    app.engine.parties --> app.engine.movement
    app.engine.parties --> app.engine.spatial_access
    app.engine.parties --> app.schemas
    app.engine.phase1_pre --> app.config
    app.engine.phase1_pre --> app.engine.affective_engine
    app.engine.phase1_pre --> app.engine.choices
    app.engine.phase1_pre --> app.engine.llm_client
    app.engine.phase1_pre --> app.engine.mentions
    app.engine.phase1_pre --> app.engine.model_router
    app.engine.phase1_pre --> app.engine.movement
    app.engine.phase1_pre --> app.engine.npc_draft_hydration
    app.engine.phase1_pre --> app.engine.parties
    app.engine.phase1_pre --> app.engine.spatial_access
    app.engine.phase1_pre --> app.engine.spatial_geometry
    app.engine.phase1_pre --> app.engine.telemetry
    app.engine.phase1_pre --> app.prompts
    app.engine.phase1_pre --> app.schemas
    app.engine.phase2_context --> app.config
    app.engine.phase2_context --> app.db
    app.engine.phase2_context --> app.engine.affective_engine
    app.engine.phase2_context --> app.engine.context
    app.engine.phase2_context --> app.engine.mentions
    app.engine.phase2_context --> app.engine.parties
    app.engine.phase2_context --> app.engine.world_clock
    app.engine.phase2_context --> app.prompts
    app.engine.phase2_context --> app.schemas
    app.engine.phase3_actor --> app.engine.llm_client
    app.engine.phase3_actor --> app.engine.phase3_cognition
    app.engine.phase3_actor --> app.engine.phase4_prose
    app.engine.phase3_actor --> app.schemas
    app.engine.phase3_cognition --> app.config
    app.engine.phase3_cognition --> app.engine.affective_engine
    app.engine.phase3_cognition --> app.engine.cognition
    app.engine.phase3_cognition --> app.engine.llm_client
    app.engine.phase3_cognition --> app.engine.mentions
    app.engine.phase3_cognition --> app.engine.movement
    app.engine.phase3_cognition --> app.engine.parties
    app.engine.phase3_cognition --> app.engine.phase2_context
    app.engine.phase3_cognition --> app.prompts
    app.engine.phase3_cognition --> app.schemas
    app.engine.phase4_clerk --> app.engine.phase5_clerk
    app.engine.phase4_prose --> app.config
    app.engine.phase4_prose --> app.engine.llm_client
    app.engine.phase4_prose --> app.engine.mentions
    app.engine.phase4_prose --> app.engine.movement
    app.engine.phase4_prose --> app.engine.parties
    app.engine.phase4_prose --> app.engine.phase3_cognition
    app.engine.phase4_prose --> app.engine.telemetry
    app.engine.phase4_prose --> app.schemas
    app.engine.phase5_clerk --> app.config
    app.engine.phase5_clerk --> app.db
    app.engine.phase5_clerk --> app.engine.affective_engine
    app.engine.phase5_clerk --> app.engine.appointment_extractor
    app.engine.phase5_clerk --> app.engine.character_agent
    app.engine.phase5_clerk --> app.engine.clerk
    app.engine.phase5_clerk --> app.engine.llm_client
    app.engine.phase5_clerk --> app.engine.mentions
    app.engine.phase5_clerk --> app.engine.movement
    app.engine.phase5_clerk --> app.engine.parties
    app.engine.phase5_clerk --> app.engine.phase2_context
    app.engine.phase5_clerk --> app.engine.world_clock
    app.engine.phase5_clerk --> app.prompts
    app.engine.phase5_clerk --> app.schemas
    app.engine.pov_handover --> app.config
    app.engine.pov_handover --> app.engine.context
    app.engine.pov_handover --> app.engine.llm_client
    app.engine.pov_handover --> app.engine.mentions
    app.engine.pov_handover --> app.schemas
    app.engine.pov_rewriter --> app.config
    app.engine.pov_rewriter --> app.engine.context
    app.engine.pov_rewriter --> app.engine.llm_client
    app.engine.pov_rewriter --> app.engine.mentions
    app.engine.pov_rewriter --> app.schemas
    app.engine.pov_rewriter --> app.security
    app.engine.prop_spawn --> app.config
    app.engine.prop_spawn --> app.engine.llm_client
    app.engine.prop_spawn --> app.engine.telemetry
    app.engine.prop_spawn --> app.prompts
    app.engine.prop_spawn --> app.schemas
    app.engine.routine_extractor --> app.config
    app.engine.routine_extractor --> app.engine.llm_client
    app.engine.routine_extractor --> app.engine.movement
    app.engine.routine_extractor --> app.engine.telemetry
    app.engine.routine_extractor --> app.prompts
    app.engine.routine_extractor --> app.providers
    app.engine.routine_extractor --> app.schemas
    app.engine.routine_extractor --> app.security
    app.engine.spatial_access --> app.schemas
    app.engine.spatial_geometry --> app.schemas
    app.engine.telemetry --> app.schemas
    app.engine.workspace_gm --> app.config
    app.engine.workspace_gm --> app.db
    app.engine.workspace_gm --> app.engine.game_mechanics
    app.engine.workspace_gm --> app.engine.gm_talk
    app.engine.workspace_gm --> app.engine.llm_client
    app.engine.workspace_gm --> app.engine.npc_draft_hydration
    app.engine.workspace_gm --> app.providers
    app.engine.workspace_gm --> app.schemas
    app.engine.workspace_gm --> app.security
    app.engine.world_clock --> app.schemas
    app.errors
    app.housekeeping --> app.config
    app.housekeeping --> app.db
    app.housekeeping --> app.errors
    app.housekeeping --> app.schemas
    app.housekeeping --> app.security
    app.main --> app.auth
    app.main --> app.config
    app.main --> app.db
    app.main --> app.dependencies
    app.main --> app.engine.llm_client
    app.main --> app.errors
    app.main --> app.housekeeping
    app.main --> app.providers
    app.main --> app.routers
    app.main --> app.security
    app.prompts
    app.providers --> app.config
    app.providers --> app.db
    app.providers --> app.schemas
    app.providers --> app.security
    app.routers --> app.auth
    app.routers --> app.config
    app.routers --> app.db
    app.routers --> app.dependencies
    app.routers --> app.engine.affective_engine
    app.routers --> app.engine.bundled_activation
    app.routers --> app.engine.chapter_novelizer
    app.routers --> app.engine.chapter_routing
    app.routers --> app.engine.choices
    app.routers --> app.engine.clerk_placement
    app.routers --> app.engine.fast_travel
    app.routers --> app.engine.fast_travel_routing
    app.routers --> app.engine.gm_codex
    app.routers --> app.engine.gm_talk
    app.routers --> app.engine.gm_tools
    app.routers --> app.engine.llm_client
    app.routers --> app.engine.mentions
    app.routers --> app.engine.model_router
    app.routers --> app.engine.movement
    app.routers --> app.engine.npc_draft_hydration
    app.routers --> app.engine.parties
    app.routers --> app.engine.phase1_pre
    app.routers --> app.engine.phase2_context
    app.routers --> app.engine.phase3_actor
    app.routers --> app.engine.phase3_cognition
    app.routers --> app.engine.phase4_clerk
    app.routers --> app.engine.phase4_prose
    app.routers --> app.engine.phase5_clerk
    app.routers --> app.engine.pov_handover
    app.routers --> app.engine.pov_rewriter
    app.routers --> app.engine.prop_spawn
    app.routers --> app.engine.routine_extractor
    app.routers --> app.engine.spatial_access
    app.routers --> app.engine.spatial_geometry
    app.routers --> app.engine.telemetry
    app.routers --> app.engine.workspace_gm
    app.routers --> app.engine.world_clock
    app.routers --> app.errors
    app.routers --> app.housekeeping
    app.routers --> app.prompts
    app.routers --> app.providers
    app.routers --> app.schemas
    app.routers --> app.security
    app.routers --> app.services
    app.routers --> app.wizards
    app.schemas --> app.config
    app.security
    app.services --> app.config
    app.services --> app.db
    app.services --> app.dependencies
    app.services --> app.schemas
    app.services --> app.security
    app.services --> app.wizards
    app.wizards --> app.config
    app.wizards --> app.db
    app.wizards --> app.engine.llm_client
    app.wizards --> app.errors
    app.wizards --> app.prompts
    app.wizards --> app.schemas
```
