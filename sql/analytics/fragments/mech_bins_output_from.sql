FROM binned b
JOIN chosen c ON c.equipment_id = b.equipment_id
JOIN alt_pick a ON a.equipment_id = c.equipment_id AND a.tier = c.tier
JOIN coverage v ON v.equipment_id = b.equipment_id
