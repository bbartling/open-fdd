
# DataFusion parity fragments

Pack-neutral SQL used only by the Python DataFusion parity adapter. DuckDB and Timescale installs run the rendered Postgres pack unchanged; these fragments are injected at runtime when DataFusion cannot plan correlated `Exists` nodes.

| Fragment | Purpose |
|----------|---------|
| `fragments/weather_asof_equipment.sql` | Editor copy; must match `open_fdd/data/datafusion_weather_asof_equipment.sql` (shipped in the PyPI wheel). Decorrelate the shared skip predicate for `EXISTS_DECORRELATION_RULE_IDS`. |

Upstream gap: DataFusion 55 physical plans reject nested correlated `Exists`; the adapter rewrites to a join CTE plus scalar `COUNT(*)`. File upstream issues if a future release plans the pack SQL without this rewrite.
