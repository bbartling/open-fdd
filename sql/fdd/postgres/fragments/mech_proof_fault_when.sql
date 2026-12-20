-- Mechanical proof on row (requires h + proof_pick pp inside fault CASE).
WHEN pp.proof_kind = 1 AND h.c1 = 1 THEN 1
WHEN pp.proof_kind = 2 AND h.c2 = 1 THEN 1
WHEN pp.proof_kind = 3 AND h.c3 = 1 THEN 1
WHEN pp.proof_kind = 4 AND h.c4 = 1 THEN 1
