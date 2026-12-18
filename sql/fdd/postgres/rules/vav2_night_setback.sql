-- VAV-2: Unoccupied zone above heating setback
-- Scores setback only on portable unoccupied occupancy readings.
-- Missing occupancy leaves the zone unassessed for this rule.
-- Unoccupied portable tokens match the pandas setback mask.
WITH {{> textbook_vav2_operating}},
{{> elapsed_hold_h}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed}}
{{> output_simple}}
