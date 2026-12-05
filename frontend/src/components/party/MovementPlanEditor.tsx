import React from "react";
import type { MovementPlanMode } from "../../types";
import { ScheduleEditor, type ScheduleEditorProps } from "./ScheduleEditor";

export type MovementPlanEditorProps = Omit<ScheduleEditorProps, "onSuggest"> & {
  onSuggest?: (preferredMode: MovementPlanMode) => Promise<import("../../types").MovementPlanSuggestResponse>;
};

export const MovementPlanEditor: React.FC<MovementPlanEditorProps> = ({
  onSuggest,
  ...rest
}) => (
  <ScheduleEditor
    {...rest}
    onSuggest={onSuggest ? (mode) => onSuggest(mode) : undefined}
  />
);
