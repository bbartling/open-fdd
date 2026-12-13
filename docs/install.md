---
title: NF app install reference
---

# NF app install reference

The full installer runbook. Not published on the site: the site has the short [Normal Framework](normal-framework.html) page.

Open-FDD is an app for the Normal Framework (NF). It reads the modeled site, equipment, points, and history from NF.
It does not need a separate login or historian. One app, two backends: DuckDB for a single building and small hosts, Timescale for multi-site and larger hosts.

## Choose DuckDB or Timescale

See [DuckDB vs Timescale](editions.html). The app id is `open-fdd` (`nf-app/app.json`) for both backends.

Install the app once. Build, test, and run installer commands from a PC. NF runs the
installed app and hooks.

## Choose an install route

### Recommended workstation route

Clone or download the repository on a workstation that can reach the NF console. The installer uses Python 3 and the
standard library. It does not build the app. Prepare a protected environment file outside the repository and include
these variables.

```text
NF_CONSOLE_URL=<reachable-NF-console-url>
CONSOLE_USERNAME=<console-user>
CONSOLE_PASSWORD=<console-password>
```

Use the local console login. A Normal Online API key is read-only and cannot install files or hooks. Protect the env
file and do not put credentials in command-line arguments.

```bash
python3 scripts/nf/hooks/nf_app_sync.py --env <protected-env-file> doctor nf-app/app.json
python3 scripts/nf/hooks/nf_app_sync.py --env <protected-env-file> install nf-app/app.json
```

To install or upgrade, `install` checks connectivity, syncs app files and hook
definitions, installs app dependencies when needed, restarts the app, and verifies scheduled hooks. It refuses to
overwrite hand-edited files unless you explicitly choose the force option. Read the diff first.

### Console-first or managed workstation

When a workstation cannot run the installer, an authorized operator can use the NF MCP console tools to create the
app, upload every file listed in `nf-app/app.json`, deploy each declared hook, install
dependencies, and restart the app. This is a manual alternative, not a one-click app-store install. A partial upload
is not a valid install.

For a non-SSH or restricted-IT environment, ask the NF administrator to provide a temporary supported console route
or to run the installer from an approved workstation. Hand off the backend, release or commit to pin, protected
credentials location, required API access, and verification checklist. Do not ask IT to open field-device protocols
or expose the console to the public internet. See [Security](security.html).

## Reach NF safely

The workstation must reach the NF console over the site LAN, an approved VPN, or a temporary SSH forward. If the
console is behind a TLS proxy, trust its certificate with the installer CA-file or certificate-pin option. Do not
disable certificate verification. Use the front-door URL that the workstation can reach and confirm that the proxy
and NF accept the same console login. Plain HTTP is for a trusted local network only. On that front door the dashboard and its read-only GETs are open; the console and writes ask for the login, and cancelling it does not show the console. The portal API key path is for
reads and is not a deployment route.

## Timescale option and schema preflight

The app runs Node `@duckdb/node-api` 2.0.1-r.1 (Parquet on disk) unless this is the Timescale build. `sqlite` and `pglite` are rejected and the message names `duckdb`. A DuckDB package that does not load stops the run. For Timescale, configure the app option
`timescale` as a JSON string or PostgreSQL URL, then apply `core.sql`, `adapter_nf.sql` and `install.sql` (in that
order, `psql -v ON_ERROR_STOP=1 -1`) using a database installer role. Give the hooks a separate least-privilege runtime role. See the
[`nf-app/timescale` guide](https://github.com/bbartling/open-fdd/tree/master/nf-app/timescale).

The installer and `doctor` check the selected Timescale schema before upgrading. If the schema is behind, apply
`nf-app/timescale/install.sql` as the database installer role, then repeat the check. Releases from 5.0.13 ship a
read-only `schema` hook: the check runs inside NF with the hook's own `timescale` option and returns only the installed
and required versions. It needs no database route and no `psql` on the workstation. When the installed app has no
`schema` hook (any upgrade from 5.0.12 or earlier), `install` bootstraps it first: it checks the probe's files for hand
edits (`--force` overrides), pushes only `hooks/schema.js`, `hooks/lib/engine-build.js`, `hooks/lib/settings.js`, `hooks/lib/timescale.js`,
`static/engine-build.json` and `static/units.js`, registers only the `schema` hook, records them in the push manifest, runs the probe, and then
continues with the normal install. If the schema is behind, the install stops there and those probe files stay on the
box; the app keeps its version and its other hooks. `install --dry-run` only reports "would bootstrap the schema probe".
`doctor` stays read-only and shows a WARN until the probe is installed. If the probe cannot run (the hook does not start,
or the `pg` package is missing), the installer stops and names both remedies: forward the database and use `psql`
(set `NF_TIMESCALE_PREFLIGHT_DSN` in the protected environment to a reachable endpoint for the same database and install
a PostgreSQL client; a `localhost`, `127.0.0.1` or `::1` option names the NF host, so it is never used from the
workstation), or fix the probe by installing the app dependencies. Keep credentials out of the command line.
The DuckDB backend (no Timescale connection) skips this preflight and never bootstrap the probe. An option that still says `sqlite` or `pglite` fails the install and names `duckdb`.

## Weather hook: on, off, exporters

Both backends run the same weather hook. NF drops hook-level config, so every setting is an app **option** (NF console >
app settings; or `PATCH /api/v1/apps/<id>` with `updateMask: ["options"]`).

| option | default | meaning |
|---|---|---|
| `weather` (alias `weatherEnabled`) | on | `false` = off: no outbound request at all |
| `exporters` | `bacnet-av` when NF's BACnet server is present | where the values go besides the hook variables: a comma list or JSON array of ids, or `none` |
| `bacnetMirror` (alias `bacnet_mirror`) | on | `false` removes `bacnet-av` from the list; `true` asks for it by name |
| `avInstances` | `[1, 2, 3]` | AV instance numbers for the `bacnet-av` exporter |
| `latitude`, `longitude`, `site` | unset | location override; otherwise NF Sites, then the modeled site |
| `zoneMinValidShare` | `0.5` | `fdd`: share (0 to 1) of the zones a motor is judged against that must report for SCHED-MOTOR-OFFHRS to decide a time step; fewer is unknown, `0` = any one zone |

**Off (air-gapped or IT-restricted site).** Set `weather` to `false` before or after install. The hook then makes no outbound
request and no NF call, and returns `{skipped: true, reason: "weather disabled"}`; its schedule can stay. `doctor` reports
"weather disabled" and passes. Rules and charts that read the web outdoor-air temperature (`weather_service_air_temperature`) ignore the old weather
points (they would be stale) and use the equipment's own outside-air sensor (role `outdoor_air_intake_temperature`) when one is tagged: the `fdd` run
summary has `oat: {weather, web, local, none}` and the log names each equip that fell back. A rule with no outside-air
temperature at all is skipped with the reason; the OAT-METEO check (BAS sensor against web weather) is skipped because it would
compare a sensor with itself. On the Timescale engine the local fallback is not available (one role per point), so those rules are
skipped. The policy everywhere is "web first, else local".

**Back on.** Set `weather` to `true` (or clear it). The next scheduled run (or `run --hook weather`) writes new samples to the same
variables, so their history continues; nothing else needs a restart.

**Exporters.** The hook variables (`oa_dry_bulb_web`, `oa_rh_web`, `oa_dewpoint_web`, with history) are always written. Each
exporter is then detected and run. Unset `exporters` means `bacnet-av`, run only if `GET /api/v1/bacnet/configuration`
answers; when it does not, the run still succeeds and the summary shows `exporters["bacnet-av"] = {status: "skipped", reason}`.
An exporter you name that is absent or fails makes the run fail after the variables were written. To add another output
(Modbus, OPC UA, ...) add an object to `EXPORTERS` in `shared/hooks/open_meteo_weather.js` (or `registerExporter`):
`{ id, detect(sdk, config) -> {available, reason?}, export(sdk, {site, values, observed, config, log}) -> summary }`, where
`values` holds the three variables in the units above; then name its id in `exporters`.

## Site timezone

Range pickers, hour labels, and RCx weekly views use the site timezone. Open-FDD takes the first of: the modeled site's
`tz` or `timezone`, the app option `timezone` (an IANA name such as `America/Chicago`, set in the NF console app
settings like `latitude` and `longitude`), the NF Sites API `timezone`, the browser zone, then UTC. The `fdd` hook's
occupancy schedule (VAV-1 `occupancy_status`) and the `analytics` weekly runtime use the same order with the host zone in place of the
browser zone (UTC on real NF); the `fdd` run summary reports `timezones: {site: {zone, source}}`. When the UI has to
fall back, the label says so, for example `UTC (fallback)`, and `doctor` reports a WARN that names the fix. No point is
retagged. Keep `windowHours` no longer than the history retention of the timeline points: NF acknowledges an AddData
batch even when it drops a sample older than the retention, and the timeline watermark does not retry it.

## Model and verify

Tag sites, equipment, points, and units in NF. Open-FDD has no per-site configuration. Points need history for charts
and rules. The FDD page lists missing required roles. See the [data model](modeling.html).

After install, verify the following.

- `doctor` reports a clean install and the expected engine/schema state.
- The dashboard and charts load. FDD reports current results.
- RDF export has no dangling references.
- The weather hook has coordinates from its app option or modeled site.
- If using the BACnet server, validate point mappings before enabling its output. See the
  [BACnet validation guide](https://github.com/bbartling/open-fdd/blob/master/docs/operations/nf/bacnet-validate.md).

## Upgrade, pin, and remove

Before an upgrade, run `doctor` and review the target release notes. Fetch or check out the exact release tag or commit
you intend to deploy, then run `install` from that tree. Keep the app pinned to the same reviewed revision on
each site. Avoid floating `master` in a controlled rollout.

`install --remove-old` lists predecessor apps. Add `--yes` only when you intend to remove those apps. It does not
delete hook-created history or points. Run `uninstall` to remove the current app after reviewing its dry-run output.
Back up NF configuration before changing the host itself. Upgrading the NF framework is a separate operation. Follow
the framework's release instructions and verify its console before installing Open-FDD. For the NF Compose backup,
upgrade, and rollback steps, see the [NF Compose guide](https://github.com/bbartling/open-fdd/blob/master/docs/operations/nf/nf-upgrade-compose.md).
App uninstall is not a substitute for an NF backup.

A release that drops a file: `install` and `push` delete files an earlier push wrote that the new manifest no longer
lists, only when unchanged since that push and not a hook's entry point. Files the tool never wrote and NF's own files
stay. `install --dry-run` and `doctor` (`extra files`) list them; `--keep-files` keeps them.

Points the app leaves behind are cleaned up with `prune-points`, which is a dry run unless `--yes` is given:

```bash
python3 scripts/nf/hooks/nf_app_sync.py --env <protected-env-file> prune-points nf-app/app.json                 # list only
python3 scripts/nf/hooks/nf_app_sync.py --env <protected-env-file> prune-points nf-app/app.json --stale-days 30 --yes
```

It lists two groups and deletes nothing else:

- **Orphans:** automation-layer points whose `attrs.application_id` is this manifest's id or one of its `replaces`
  ids, and that app is no longer installed.
- **Stale results:** `fdd-result` / `fdd-fault-timeline` points of the installed app whose model record is flagged
  `fddStatus: stale` (the release no longer runs that rule for that equipment) and whose newest value is older than
  `--stale-days` (default 30).

Points of any other app, BACnet or field layers and hand-made points are never candidates.
An empty/invalid apps list always stops pruning. A missing current app also stops it: only after independently
confirming it was removed, pass `--self-uninstalled` with a nonempty list. This never implies `--yes`.

More than `--max-delete`
candidates (default 500) stops with nothing changed. `--yes` deletes exactly the listed uuids through the NF point
API, which removes the point and its NF history in every layer; Timescale tables are not touched. Without the tool,
the same uuids can be deleted with the NF MCP `delete_points` tool (dry run first).

### Upgrading from the DuckDB install (`open-fdd-duckdb`)

The separate DuckDB app (`lite/`, ids `open-fdd-duckdb` and the older `open-fdd-lite`) is gone. `open-fdd` runs the DuckDB backend when
`timescale` is not set. Upgrade in steps, from a PC:

```bash
S=scripts/nf/hooks/nf_app_sync.py
python3 $S --env <protected-env-file> doctor nf-app/app.json                  # 1. before
python3 $S --env <protected-env-file> install nf-app/app.json --remove-old    # 2. install, verify, list the old app
python3 $S --env <protected-env-file> doctor nf-app/app.json                  # 3. check (and: run --hook fdd)
python3 $S --env <protected-env-file> remove-old nf-app/app.json --yes        # 5. delete the old app (step 4 is the manual Parquet copy)
```

1. **`doctor` first.** On a 1 GB box both apps run for a while, and `npm install` of `@duckdb/node-api` happens before the old app is removed. Stop if memory is tight.
2. **`install --remove-old` without `--yes`** installs and verifies `open-fdd`, carries the old app's options over (latitude, longitude, timezone, `timescale`, ...; names are printed, values never) and only lists the old app.
3. **Verify:** `doctor` and `run --hook fdd`.
4. **History (optional).** NF keeps about 7 days; the Parquet store keeps up to 90 by default and lives in the old app's working directory (`openfdd-parquet`). The new app starts empty and refills only from NF history. To keep older history, copy that folder into the new app's working directory before step 5. That needs host access (SSH); with console access only, the older history goes with the old app.
5. **`remove-old --yes`** (or re-run `install ... --remove-old --yes`) deletes the old app, never points.

Between steps 2 and 5 both apps run and write the same weather labels, so finish step 5 promptly. The old app's result points stay in NF; check them with a `prune-points` dry run (see above) before deleting any. Bookmarks that name `open-fdd-duckdb` must change to `open-fdd`.

## Hooks

The app schedules `fdd` hourly and `weather` every 20 minutes. The other hooks (`sparql`, `rdf`, `analytics`, ...) run on request; the Timescale-only ones are `tuning`, `history` and `schema`. Hook runs and results appear in NF. The app writes its own result points and weather variables. It does not
write to HVAC controllers or other field devices.

## Further help

- [NF gotchas](https://github.com/bbartling/open-fdd/blob/master/docs/operations/nf/nf-gotchas.md) documents NF-specific behaviors and workarounds.
- The [data model](modeling.html) covers classes, markers, roles, and point units.
- [API reference](fdd-data-access.html) covers NF points, results, and history.
- [Timescale guide](https://github.com/bbartling/open-fdd/tree/master/nf-app/timescale) covers schema, roles, and retention.
- [Development](development.html) covers the local mock, tests, and generated packs.

## Troubleshooting

Run `doctor` from the release checkout with the protected console environment file.

```bash
python3 scripts/nf/hooks/nf_app_sync.py --env <protected-env-file> doctor nf-app/app.json
```

Use the named failure to choose the next check.

- **connectivity** means the workstation could not reach NF. Use the front-door URL or approved forward, not an
  unreachable NF loopback address.
- **timescale schema** `schema probe not installed yet; install will bootstrap it` is a WARN, not a failure: the app
  predates the schema hook, and `install` pushes just the probe first (`install --dry-run` previews it). If `install`
  stops with "the NF-side schema probe could not run", install the app dependencies (`pg`) or use the `psql` route above.
  The same check reads `fdd.schema_meta` `core_version` and whether saved point and tuning rows look legacy, modern,
  mixed or empty. Mixed rows fail the check: `core.sql` does not multiply percent scales by 100. A modern database
  with no `core_version` is stamped 5 and is not rescaled.
- **tls** means the server certificate is not trusted. Use the installer CA-file or certificate-pin option.
- **auth** means NF rejected the console credentials. Verify the local console login before changing credentials.
- **fdd freshness** compares output age with raw history. If raw history is current, read the latest `fdd` hook run
  with `include_results=true` for per-equipment skip or stale reasons.
- **host memory / host disk / host services** come from one read-only `GET /api/v1/platform/info` (no SSH, no
  writes). Service health uses exact status names: unhealthy/inactive/not-running warn; unknown or absent health
  reports SKIP, never PASS. These informational lines do not change doctor's exit status. They WARN on low free
  memory (under 10 % or 256 MiB), low free disk (under 10 % or 1 GiB), restarted or
  stopped services, and SKIP when NF does not expose the value. NF 3.10.9 returns only a static hardware inventory
  there (disk sizes, CPUs, NICs) and an empty service list, so all three SKIP on it today; the checks pick the values
  up by name if a later NF adds them. These lines never fail `doctor`, and serials, MAC addresses and the license are
  never printed.
