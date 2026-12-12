"""Rule text of the parity notebooks (description, equation, symbols): the parts are in rule_math_a.py (AHU), rule_math_b.py (plant, operation) and rule_math_c.py (VAV, FCU, sensors, weather, summaries); the SQL gating text is in rule_math_gate.py."""
from open_fdd.notebook.rule_math_c import MATH, NAMES  # noqa: F401
from open_fdd.notebook.rule_math_gate import GATE  # noqa: F401
