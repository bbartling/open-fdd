FROM carried
WHERE src = 2
GROUP BY equipment_id, role, family, week_ms
HAVING SUM(on_ms) > 0
