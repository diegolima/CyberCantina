export {
  COMPASS_UNIT_VECTORS,
  vectorToCompass,
  formatSuggestedDistanceLabel,
  normalizeEdgeDistanceMode,
  normalizeEdgeIsVertical,
  isValidSpatialAnchor,
  getValidAnchorCandidates,
  type EdgeDistanceMode,
  type ConsistencyIssueKind,
  type EdgeConsistencyDiagnostic,
  type AnchorResolution,
  type ReconciliationAdjustment,
  type ConsistencyReport,
  type WorldConsistencySummary,
  type ConsistencyAnalysisOptions,
  type AnchorCandidateGroup,
  type ImpliedEdgeGeometry,
  type ExistingLinkSuggestion,
} from "./consistency/typesAndAnchors";

export {
  estimateImpliedEdgeDistance,
  suggestExistingLinkGeometry,
  analyzeSpatialConsistency,
  computeReconciliationPlan,
  analyzeWorldConsistencySummary,
} from "./consistency/diagnosticsAndGeometry";
