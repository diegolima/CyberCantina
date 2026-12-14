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
