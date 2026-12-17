export interface ItemTransferSpec {
  item_id: string;
  from_holder_id: string;
  to_holder_id: string;
}

export interface ItemTransferRecord {
  item_id: string;
  item_name: string;
  from_holder_id: string;
  from_holder_name: string;
  to_holder_id: string;
  to_holder_name: string;
  spawned_prop_id?: string | null;
}

export interface DroppedItemPropRecord {
  prop_id: string;
  item_id: string;
  item_name: string;
  from_character_id: string;
  from_character_name: string;
  location_id: string;
  location_name: string;
}

export interface ArbitrationRulingRecord {
  item_name: string;
  reason: "multi_claim" | "unrelinquished_transfer";
  claimant_ids: string[];
  prior_holder_id?: string | null;
  winner_id: string;
  winner_label: string;
  rationale: string;
}

export interface PlayerInventoryDeltaFields {
  player_items_equipped?: string[];
  player_items_unequipped?: string[];
  player_items_obtained?: string[];
  player_items_removed?: string[];
  player_items_consumed?: string[];
}
