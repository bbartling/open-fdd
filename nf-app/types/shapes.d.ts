// GENERATED COPY of shared/types/shapes.d.ts by scripts/nf/sync_shared.py: edit the source, then re-run the script.
// Shared data shapes (global types; used from JSDoc as {OfddPoint}, {OfddModel}, ...).

/** A raw NF point/entity record (point/query result row). */
interface NfRecord {
  uuid: string; name: string; pointType?: string; latestValue?: any;
  attrs?: Record<string, string>; [k: string]: any;
}

/** A point as model.js toPoint() builds it. */
interface OfddPoint {
  uuid: string; tags: string[]; dis: string; units: string; kind: string; name: string;
  equipRef: string; equipRefs: string[]; weatherStationRef: string; siteRef: string; deviceRef: string;
  objectId: string; bacnet: string; cls: string; latest: any; rec: NfRecord;
}

/** The loadModel() result: entity records plus every point on every modeled site. */
interface OfddModel { sites: NfRecord[]; equips: NfRecord[]; devices: NfRecord[]; points: OfddPoint[]; }

/** Roles bound to points on one equipment: { role: [points] }. */
type OfddBound = Record<string, OfddPoint[]>;

/** An equipment that can feed a view/rule: rcxBind() / bindRoles() output. */
interface OfddEquip { rec: NfRecord; id: string; name: string; kinds: string[]; bound: OfddBound; }

/** One rule of static/fdd-catalog.json (built by scripts/nf/build_rule_catalog.py). */
interface CatalogRule {
  id: string; equipment_kinds?: string[]; required_roles?: string[]; optional_roles?: string[];
  [k: string]: any;
}

/** static/fdd-catalog.json. */
interface FddCatalog {
  equipment_kinds: Record<string, string[]>; rules: CatalogRule[]; roles?: Record<string, any>;
  [k: string]: any;
}

/** An RCx view definition (rcxView(def)); see the header of static/rcx.js. */
interface RcxViewDef {
  id: string; group: string; title: string; kinds?: string[];
  roles?: { required: string[]; anyOf?: string[]; optional?: string[] };
  scope?: "equip" | "site"; minEquips?: number; hours?: number;
  render: (el: HTMLElement, ctx: RcxContext) => Promise<string | void> | string | void;
  [k: string]: any;
}

/** #1649: sql/analytics/*.sql on an aligned grid (hooks/lib/sql-analytics.js, static/sql-analytics-client.js). */
interface OfddSqlAnalytics {
  runtime(g: { t: number[]; cols: Record<string, (number | null)[]> }, specs: any[]): Promise<Map<string, Map<number, any>>>;
  /** Per grid time: zones reporting and the 10th / 50th / 90th percentile (null below minZones zones). */
  zoneBand(g: { t: number[]; cols: Record<string, (number | null)[]> }, opts: { bucketSeconds: number; minZones?: number }): Promise<{ t: number; n: number; p10: number | null; p50: number | null; p90: number | null }[]>;
  /** Box-plot statistics per series (VAV box plots) with the fan-running filter: proofs name the column holding each equip's feeding fan signal. Statistics are null below 5 samples. */
  boxPlot(g: { t: number[]; cols: Record<string, (number | null)[]> }, opts: { series: { key: string; equip: string; role: string; col: string }[]; proofs?: { equip: string; col: string; assumed?: boolean }[]; useFilter?: boolean; perSeries?: number; total?: number }): Promise<{ series: { key: string; equip: string; role: string; n: number; n_total: number; n_filtered_out: number; n_outliers: number | null; min: number | null; p25: number | null; median: number | null; p75: number | null; max: number | null; mean: number | null; whisker_lo: number | null; whisker_hi: number | null; filter_status: string }[]; outliers: { key: string; equip: string; role: string; ts_ms: number; value: number }[] }>;
  mech(g: { t: number[]; cols: Record<string, (number | null)[]> }, specs: any[]): Promise<Map<string, number[]>>;
  econ(g: { t: number[]; cols: Record<string, (number | null)[]> }): Promise<{ rows: any[]; summary: any }>;
  bas(g: { t: number[]; cols: Record<string, (number | null)[]> }): Promise<{ rows: { t: number; bas: number; web: number; d: number }[]; band: number; stats: any }>;
}

/** What a view's render() receives (rcxContext()). Chart options stay `any` (ECharts). */
interface RcxContext {
  view: RcxViewDef; equips: OfddEquip[]; hours: number; model: OfddModel; catalog: FddCatalog; range: any; siteTz: string;
  first(eq: OfddEquip, role: string): OfddPoint | null;
  series(pts: OfddPoint[], o?: { hours?: number; method?: string; windowSec?: number }): Promise<Map<string, [number, number][]>>;
  aligned(cols: Record<string, OfddPoint>, o?: { hours?: number; method?: string; windowSec?: number }): Promise<{ t: number[]; cols: Record<string, (number | null)[]> }>;
  alignedFine(cols: Record<string, OfddPoint>, o?: { hours?: number; method?: string; windowSec?: number }): Promise<{ t: number[]; cols: Record<string, (number | null)[]>; windowSec: number; fine: boolean }>;
  chart(el: Element): any;
  siUnit(p: OfddPoint): string;
  disp(v: number, siUnit: string): { value: number; unit: string };
  dispDelta(d: number, siUnit: string): { value: number; unit: string };
  dispUnit(siUnit: string): string;
  dispSystem(): string;
  dispSeries(arr: any[][], siUnit: string, delta?: boolean): [number, number][];
  unit(p: OfddPoint): string;
  weather: OfddPoint[];
  /** The tab's "AHU on" filter is active. */
  ahuOn: boolean;
  feedingAhu(eq: OfddEquip): { ahu: { rec: NfRecord; id: string; name: string }; assumed: boolean } | null;
  ahuMask(eq: OfddEquip, windowSec?: number): Promise<{ on: Map<number, boolean>; ahu: { rec: NfRecord; id: string; name: string }; assumed: boolean; role: string } | null>;
  /** #1649: the analytics as SQL (hook in-process, or the browser's client via the analytics hook). */
  sqlAnalytics: OfddSqlAnalytics | null;
  /** Publish a summary tile for the tab's KPI row. */
  kpi(tile: { id: string; label: string; value: string; sub?: string; tone?: "warn" | "ok"; order?: number }): void;
}
