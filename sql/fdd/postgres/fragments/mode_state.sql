-- operating_mode_status as the control-loop gate reads it ({{> mode_state}}): a mode that is not bound is no gate (known, on); a bound
-- mode without a value on the row is unknown (ADR-015).
CASE WHEN operating_mode_status IS NOT NULL OR COUNT(operating_mode_status) OVER (PARTITION BY history.equipment_id) = 0 THEN 1 ELSE 0 END AS mode_known,
    CASE WHEN operating_mode_status > 0.05 OR COUNT(operating_mode_status) OVER (PARTITION BY history.equipment_id) = 0 THEN 1 ELSE 0 END AS mode_on
