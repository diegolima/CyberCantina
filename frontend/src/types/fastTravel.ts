import type { CompassDirection } from "./world";

export interface FastTravelSummary {
  from_location_id: string;
  from_location_name: string;
  to_location_id: string;
  to_location_name: string;
  edge_id: string;
  direction_label: string;
  compass_direction?: CompassDirection | string | null;
  elapsed_minutes: number;
  prev_world_timestamp: string;
  new_world_timestamp: string;
  access_status:
    | "open"
    | "branch_unlocked"
    | "accessible_item"
    | "accessible_clearance"
    | "accessible_escort";
  via_item_name?: string | null;
  companion_ids?: string[];
  companion_names?: string[];
  missed_appointment_notes?: string[];
}

export interface FastMoveComposerProps {
  enabled: boolean;
  onToggle: () => void;
  eligibleEdgeIds: ReadonlySet<string>;
}
