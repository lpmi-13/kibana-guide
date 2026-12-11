# Speed changes proposed

Status (2026-12-11): **items 1, 2, 3, 7 and 8, and the heap, GeoIP and disk parts of 6, are implemented in
the working tree (uncommitted) and measured on an iximiuz playground.** A change that wasn't proposed here
(Kibana's saved-object refresh, below) made 4 and 5 unnecessary. Pipelined image loading, borrowed from
`loki-stopped-working`, shortens the init task. Not done: 9, 10, 11 and ML (6). See "Results on iximiuz"
below. The rest of this document is the original proposal (written 2026-12-09): each item gives what was
measured, where the code is, the change, its risks and how to check it. Line numbers are as of that writing;
search for the quoted code if they have moved.

## Results on iximiuz (2026-12-11)

Measured on one playground VM (4 vCPU, 10 GiB, Docker 29.9.2 with the containerd image store), before and
after on the same VM. The scripts used are described at the end of this section.

**Per run**, from `POST /api/runs` to `READY` (three runs each, keys fresh, so nothing was prepared ahead):

| Pack | Before | After |
| --- | --- | --- |
| Discover, log patterns (`http-error-regression`, `log-pattern-noise-reduction`) | 4.2–4.6 s | 0.45–0.54 s |
| Dashboard, ES\|QL (`dashboard-incident-triage`, `esql-top-failing-routes`) | 4.4–4.5 s | 0.39–0.53 s |
| APM, metrics (`slow-dependency-trace`, `cpu-saturation`) | 2.6–2.7 s | 0.38–0.55 s |
| `active-alert-triage` | 13.3–15.3 s | 7.2–7.7 s |

**Boot**, the init task on a fresh VM (no lab images, empty volumes, cold page cache):

| Step | Before | After |
| --- | --- | --- |
| `docker load` of all images | 49.5 s | overlapped with the containers' start (below) |
| `compose up --wait`, with the images loaded | 68 s | 35 s |
| Init task in all | ~120 s | 76.7 s |

The platform's own start (VM and rootfs) took another ~100 s before the init task began. These changes don't
touch it.

### New: Kibana's saved-object indices refresh every 100 ms

Kibana writes saved objects with `refresh=wait_for` and sets `index.refresh_interval: 1s` on its own
indices. So creating a run's Space, importing its saved objects, retitling its data view and creating each
alert rule each waited up to a second for a refresh. The controller now sets 100 ms on `.kibana`,
`.kibana_analytics` and `.kibana_alerting_cases` at start (`ensure_lifecycle_management`, step "kibana
saved-object refresh"). Space creation went from 0.28–0.98 s to 0.03–0.07 s, and the import with the data
view retitle from 1.94 s to 0.2 s. Elasticsearch 9.5.2 accepts this write to a system index with a
deprecation warning.

With that, #4 (title in the import) would save ~0.1 s and #5 (parallel seeding) at most the seeding time
(0.08–0.27 s with `refresh=true`). Neither is worth its risk now.

### Pipelined image loading (from `loki-stopped-working`)

That project's startup commit loads only what the scenario needs first, imports the rest later, and starts
each step as soon as its input is ready rather than when its dependency reports itself started. Here:

- `docker load` is disk-bound at ~95 MB/s. Per image: Elasticsearch 10.7 s, Kibana 21.7 s, Logstash 12.9 s,
  the lab's own 1.4 s. Loading all four at once took 46.6 s, the same as one after another, and the single
  tarball took 49.5 s. Docker's classic overlay2 store was slower (80 s; Kibana's image alone 49.5 s), so the
  containerd store stays.
- So the rootfs now carries one tarball per Elastic image plus one for the lab's own images
  (`iximiuz/build-rootfs-image.sh`). `iximiuz/start-lab.sh` starts Elasticsearch as soon as its image is
  loaded, and Kibana as soon as its own is. The lab's images and Logstash's load while Kibana boots.
- Loading Kibana's image first instead made no difference (76.2 s against 76.7 s).
- Compose's healthchecks now poll every second while a service starts (#8). This is that project's "poll
  every 0.2 s" applied here.

### Tried and dropped

- **Starting Logstash after the launcher's path** (`up --wait kibana-gateway`, then the rest). The launcher
  was healthy at 33.0 s instead of 34.7 s and Kibana at 25.7 s instead of 25.6 s, within the noise.
  Logstash's JVM doesn't slow Kibana's start noticeably.
- **ML off (#6).** `categorize_text` is refused under the basic license ("current license is non-compliant
  for [categorize-text-agg]"). So `log-pattern-noise-reduction` can't use it, and it doesn't: its
  "patterns" are message filtering. Elasticsearch takes ~7 s from "starting" to "started", so ML off can
  save little. Not done, because Kibana's APM and Observability pages would need a check in a browser first.

### Verified

- Unit suite: 286 tests OK (two tests updated for `refresh=true`, one added for the Kibana refresh).
- `tests/live_smoke.py` passed on the playground.
- `tests/live_scenario_matrix.py --track mvp --replay`: 53 passed, 1 failed. `deployment-version-regression`
  keys `matrix-deploymentvers-000`, `-006` and `-026` fail with "another facet variant's evidence also holds
  in this run: ['first_appearance']". **They fail the same way with the original controller**, so this is
  older than these changes.
- Brotli (#7): all 151 bundles arrive as `br`, 3.75 MB against 4.42 MB with gzip. Pages still reach nginx
  uncompressed (it gzips them), and the coach's bootstrap is still injected.
- Cluster green, no replicas, heap at 60% of 1 GB during the matrix.

### Not verified yet

- A rootfs built from these changes on a fresh playground. The new `start-lab.sh` ran on the test VM with
  the split tarballs put in place by hand, but the image hasn't been published.
- The coach audit in a browser (`hideAnnouncements`; Discover's first load after the faster `READY`).

### Next

- **#11 with `_run_soon`.** It exists in 9.5.2: `POST /s/<space>/internal/alerting/rule/<id>/_run_soon`
  with `x-elastic-internal-origin: kibana` returned 204. The alert pack's remaining ~7 s is the rules' first
  run (~1 s) and the second run of `routine-recovered` (its 5 s interval). Asking for that second run as
  soon as the first is done would bring the pack to about 3 s.
- **The service chain.** After Kibana is healthy, `kibana-setup` → controller → learning service →
  telemetry → gateway take ~8 s, one after another, at ~1.1 s each. The learning service calls the
  controller only per request, and telemetry serves static pages. Starting them together could save ~4 s.
  Check how nginx resolves its upstreams first.
- **The end of the init task.** After the launcher is healthy, `build-all.sh` waits for Logstash and asks
  the controller to reclaim orphaned runs: ~4 s that a fresh VM doesn't need (the controller reclaims at
  its own start).
- **Rootfs size.** The 4.47 GB of images likely dominate the platform's ~100 s. Logstash's tarball is
  0.93 GB of them (#10).

How it was measured: a script inside the controller container posted runs and polled their state every
20 ms. For the boot, `docker events` recorded each container's start and first `healthy` state from
`build-all.sh` (or `start-lab.sh`) onwards, after `docker compose down -v`, removing the lab's images and
dropping the page cache.

The goal is the learner's experience: how quickly a run reaches `READY` and Kibana opens on it, how quickly
Kibana answers once it's open, and how much the 4 vCPU / 10 GiB iximiuz VM spends on work nobody looks at.
Elasticsearch's operability does not matter here. The lab runs on an ephemeral VM, so settings that would be
wrong in production are fine.

Before changing anything, read `COLD_BOOT_REDUCTION_PLAN.md`: the client-side cold boot (~5.8 s of
CPU-bound bundle execution and Discover mount) has already been measured and its options decided. That plan
is not repeated here.

## How the numbers were measured

Against the local stack (`./build-all.sh`, Elastic 9.5.2), on 2026-12-08/09:

- Volume: `_cat/indices` and `_count` per data stream over an hour of an idle lab.
- Run timings: the controller's own `emit()` events (`scenario-controller` logs, `event.action`) for each
  step of `run_lifecycle`, plus timed direct calls to Elasticsearch and Kibana with the same bodies.
- Cold boot: container start times from `docker inspect` to Kibana's `/api/status` returning `available`.

Re-measure before and after each change. Readiness timings move by ±0.3 s from run to run.

## Order to do them in

| # | Change | Gain | Effort | Risk |
| --- | --- | --- | --- | --- |
| 1 | Don't auto-start the legacy live-traffic run | removes 89% of indexed volume and constant CPU | trivial | low |
| 2 | Poll readiness at once, then every 100–200 ms | ~1.0 s per run | small | low |
| 3 | `refresh=true` instead of `refresh=wait_for` on seeding | ~0.7 s per run | trivial | low |
| 4 | Set the data view's title in the import, not after it | ~1 s per run (estimate) | small | medium |
| 5 | Seed data in parallel with Space creation and import | ~0.4 s per run | medium | medium |
| 6 | Elasticsearch settings (heap, ML, GeoIP, disk) | steadier latency | trivial | low |
| 7 | Kibana settings (brotli, announcements) | smaller bundles remotely | trivial | low |
| 8 | Faster healthchecks and earlier Kibana start | up to ~20 s of cold boot | small | low |
| 9 | Reap abandoned runs | bounded background load | medium | medium |
| 10 | Legacy Compose profile without Logstash | 837 MiB RAM, one JVM boot | large | medium |
| 11 | Faster alert-triage readiness | up to ~7 s for that one pack | small | medium (CPU) |

Items 2–5 together take a seeded run from **4.5–5.2 s** to roughly **2 s** from `POST /api/runs` to `READY`.
The launcher prepares most scenarios ahead of Start, which already hides most of that time. These items
matter most for scenarios that can't be prepared ahead, for replays (reset), and when the learner clicks
Start before preparation finishes.

---

## 1. Stop auto-starting the legacy live-traffic run

**Measured.** With `SCENARIO_AUTO_START=true`, the controller starts the legacy `slow-payments` run at boot.
Its traffic loop never stops. It produced **89% of `microservices-*`**: 118k of 133k documents an hour,
about 74 MB an hour. None of the 14 MVP scenarios read it: each writes its own synthetic data to
`lab-<run_id>`.

**Where.**
- `iximiuz/start-lab.sh:20` (`SCENARIO_AUTO_START=true` in the `.env` it writes)
- `.env.example:6`
- `docker-compose.yml:200` (`SCENARIO_AUTO_START: ${SCENARIO_AUTO_START:-true}`)
- `scenario-controller/controller.py:33` (`AUTO_START = ...`, default `"true"`)

**Change.** Default it to `false` in all four places. Keep the variable so the legacy run can still be
started.

**Risks.**
- The README's "Reproduce or reset a run" section shows `SCENARIO_AUTO_START=true`. Update it.
- Check whether any test or doc expects `microservices-*` to fill at boot: `grep -rn "microservices-\*"
  tests scripts README.md`. The README's smoke `curl .../microservices-*/_count` would then show only the
  log seeder's batch.
- The five microservices keep running, but idle, so they use almost no CPU.

**Verify.** After `./build-all.sh`, `GET /_cat/indices/microservices-*?v` should stop growing (beyond the
seeder's 500 events). Run `python tests/live_smoke.py` and `python tests/live_scenario_matrix.py --track
mvp`.

## 2. Check readiness at once, then poll quickly

**Measured.** `readiness()` sleeps 1 s before its first check, so every run pays at least 1.0 s even when
its data is already there. For seeded runs it nearly always is, because `bulk_seed` refreshed the index.

**Where.** `scenario-controller/controller.py:1586`, `def readiness(manifest, stop)`. The loop is
`while not stop.wait(1):`.

**Change.** Evaluate the validators once before waiting. Then poll every 100–200 ms for the first few
seconds and back off to 1 s, so slow validators (the alert rules in #11) don't hammer Kibana. For example:

```python
started, delay = time.monotonic(), 0.0
while not stop.wait(delay):
    ...  # evaluate validators; return on success or deadline
    delay = 0.15 if time.monotonic() - started < 5 else 1.0
```

Keep the existing `stop` handling and deadline.

**Risks.** `kibana_api` and `kibana_rule_ready` validators call Kibana each round. Back off for those
(or for all of them after a few seconds) to avoid adding load while a learner works in another Space.

**Verify.** Watch the `WARMING` → `READY` gap in the controller's events. It should fall from ~1 s to under
0.2 s for seeded packs. The unit suite has readiness tests: `python -m unittest discover -s tests`.

## 3. Refresh at once instead of waiting for a scheduled refresh

**Measured.** `bulk_seed` uses `refresh=wait_for`: **1.15 s**. The same request with `refresh=true` took
**0.46 s**. `wait_for` waits for the next scheduled refresh, which takes up to the index's
`refresh_interval` (1 s by default). An index that hasn't been searched recently is *search-idle* and
refreshes even later.

**Where.**
- `scenario-controller/controller.py:1484` (`_bulk?refresh=wait_for` in `bulk_seed`)
- `scenario-controller/controller.py:1422`: the background bulk in `seed_background` sends no refresh
  parameter. Its documents appear only at the next scheduled refresh, so the learner's first Discover
  search can wait on it, or miss them.

**Change.**
- `bulk_seed`: `refresh=true`.
- Background bulk: add `?refresh=true` too. It runs on its own thread, so the extra cost is off the path
  to `READY`.
- Optionally add `"index.refresh_interval": "1s"` to the lab template's settings
  (`scenario-controller/controller.py:2035`, the `"index template"` step in the startup list). An explicit
  interval switches search-idle off, so an idle index never delays the first search.

**Risks.** `refresh=true` makes small segments. Each run's index is small and short-lived, so this doesn't
matter here.

**Verify.** Time `bulk_seed` through the `seeded` event in the controller log. Run
`python tests/live_scenario_matrix.py --track mvp`: every pack's readiness and truth checks must still pass.

## 4. Give the data view its run-specific title in the import

**Measured.** `import_saved_objects` imports the baseline objects (~1.0 s), then POSTs the data view again
with `"refresh_fields": True` to retitle it to `lab-<run_id>` (~1.0 s, mostly the field refresh). The
saving is estimated, not measured.

**Where.** `scenario-controller/controller.py:673` (`def import_saved_objects`). The second call is at
lines 701–708 (`{"data_view": {"title": index_title, ...}, "refresh_fields": True}`).

**Change.** Rewrite the `index-pattern` object's `attributes.title` (and `name`, `"Incident data"`) in the
ndjson before `_import`, so the import creates the data view with the right title. Then drop the second
call. Kibana reads fields lazily when Discover opens the data view, so `refresh_fields` isn't needed if the
index already exists when Discover loads. It does: `bulk_seed` runs before `READY`.

**Risks.**
- If #5 is also done, the index may not exist yet when the import runs. That's fine for the saved object
  itself, but check that Discover's first load shows fields, not "No fields".
- `rebind_starting_view` and the `id_map` use the import's `destinationId`s. Keep that flow.
- Packs whose starting view is ES|QL or Lens may depend on the stored field list. Run every surface:
  `python tests/live_scenario_matrix.py --all`.
- The coach audit opens Discover with the data view: run
  `cd scenario-recorder && node coach-audit.mjs --scenario http-error-regression`.

**Verify.** Time the `ACTIVATING` steps in the controller log. Run the full matrix and one coach audit
per surface.

## 5. Seed data in parallel with Space creation and import

**Measured.** In `run_lifecycle` (`scenario-controller/controller.py:1712–1745`), `create_space`, then
`import_saved_objects`, then `bulk_seed` run one after another. Seeding talks only to Elasticsearch, and
the Space and import talk only to Kibana. Neither needs the other's result. Overlapping them saves about
0.4 s.

A further step: create the run's index ahead, already mapped (index create **0.35 s**, a bulk into an
existing index **0.04 s**). For example, prepared runs could create the index at prepare time.

**Where.** `scenario-controller/controller.py:1718–1729`.

**Change.** Start `bulk_seed` on a thread (or a `concurrent.futures` executor) at the top of the
`seeded-events` branch, run the Space and import steps, then join it, taking its exceptions on the main
path. Keep `update_run(..., data_streams=...)` before anything can fail, because cleanup relies on it to
find what to delete.

**Risks.**
- Cleanup and `stop`: a run stopped during preparation must still remove what either branch created.
  Read `RunAborted` and the `stop` checks in `run_lifecycle`, and test a stop in each phase.
- The controller's state machine reports one step at a time (`advance()`). Make sure the launcher's
  progress display still makes sense.

**Verify.** `python -m unittest discover -s tests` (controller lifecycle tests), the matrix with
`--isolation --replay`, and a run stopped mid-preparation (`DELETE /api/runs/<id>` with its token, while
the run is `ACTIVATING`).

## 6. Elasticsearch settings

**Measured.** The heap sat at 68% of 512 MB, with 1,476 concurrent GC cycles in 23 hours.
`microservices-2026.12.08.22` was created before the controller installed the lab template. It has no ILM
policy, so it never expires, and its replica stays unassigned on the single node (yellow health).

**Where.** `docker-compose.yml:36–53` (the `elasticsearch` service). The template is installed at controller
start (`scenario-controller/controller.py:2035`).

**Change.**
- `ES_JAVA_OPTS: -Xms1g -Xmx1g` (up to 1.5g; the VM has 10 GiB).
- `xpack.ml.enabled: "false"` frees ML's memory and threads, **but probably breaks
  `log-pattern-noise-reduction`**: that pack uses Discover's Patterns view, which runs the
  `categorize_text` aggregation from Elasticsearch's ML plugin. Try it, and keep ML on if that pack's
  matrix run or coach audit fails. Kibana's ML app is a separate setting and can be off either way.
- `ingest.geoip.downloader.enabled: "false"`: no download at boot, no outbound network.
- `cluster.routing.allocation.disk.threshold_enabled: "false"`: indices never go read-only on a full VM disk.
  Index retention already bounds disk use. The controller's watermark and read-only-unblock steps
  (`controller.py:2010–2026`) can then go.
- The template race: install the lab template before anything writes to `microservices-*`. Either from a
  one-shot job that the log seeder and Logstash `depends_on`, or from `kibana-setup`. Or set
  `index.number_of_replicas: 0` cluster-wide with a low-priority catch-all template. Clean up the existing
  orphan index once.

**Risks.** Heap: the 10 GiB VM also holds Kibana (~1 GiB) and Logstash (837 MiB, unless #10). Watch
`docker stats` during a matrix run.

**Verify.** `GET /_cluster/health` is green. `GET /_nodes/stats/jvm` shows fewer GCs. The matrix passes.

## 7. Kibana settings

Both settings are accepted by Kibana 9.5.2 (checked at startup).

**Where.** `kibana/kibana.yml` (`uiSettings.overrides` at line 25).

**Change.**
- `server.compression.brotli.enabled: true`: smaller JS bundles for remote (iximiuz) learners. The gateway
  passes the browser's `Accept-Encoding` through for everything but page requests
  (`map $http_accept $kibana_accept_encoding`, `kibana-gateway/nginx.conf:34`), because `sub_filter` has to
  read the HTML it edits. Nothing there needs to change, but check that pages still arrive uncompressed
  from Kibana and that nginx's own gzip still applies to them.
- `uiSettings.overrides: "hideAnnouncements": true` hides Kibana's feature announcements and tours (the
  lab already suppresses the Discover tour callouts another way).
- Optionally lower `discover:sampleSize` (default 500) for faster Discover renders. This is a pedagogy
  question: a pack may count rows or expect a rare row to appear in the table. Check each pack's playbook
  first.

**Verify.** In a browser on the gateway, the bundles' `Content-Encoding` is `br`. The coach's runtime still
injects (the coach panel appears). `cd scenario-recorder && node coach-audit.mjs` on one pack.

## 8. Cold boot: healthchecks and start order

**Measured.** Locally, ~89 s from Elasticsearch starting to Kibana `available`.

**Where.** `docker-compose.yml`: the Elasticsearch healthcheck `interval: 10s` (line 49), the Kibana
healthcheck `interval: 10s` (line 92), and Kibana's `depends_on: elasticsearch: condition: service_healthy`
(lines 87–89).

**Change.**
- Add `start_period: 120s` and `start_interval: 1s` to both healthchecks. This needs Docker Engine 25 or
  later (local: 29.10.1, Compose 5.8.0). Check the iximiuz playground's Docker version. Each step in the dependency chain currently waits up to 10 s after its dependency is actually
  ready.
- Let Kibana start on `service_started`: it retries Elasticsearch itself, and its ~20 s of plugin setup
  then overlaps Elasticsearch's boot. The services that need Kibana ready still wait on its own
  healthcheck.
- iximiuz: `iximiuz/start-lab.sh:6–12` runs `docker load` on the whole `images.tar` when any lab image is
  missing, which is every fresh playground VM. Not measured. Time it on a playground. Dropping Logstash
  (#10) shrinks the tar by its image.
- A pre-baked Elasticsearch data directory (snapshot of a booted cluster with templates and the baseline
  saved objects) in the rootfs could skip first-boot setup. It is large and fragile across versions, so do
  it only if the measured boot time on iximiuz says it is worth it.

**Verify.** `time ./build-all.sh` from `docker compose down` (keep volumes). On iximiuz, the time from
playground start to the launcher answering.

## 9. Reap abandoned runs

**Why.** A run whose learner closes the tab without finishing never ends. Its traffic, background seeding
and, for alert packs, three alert rules every 5 s keep running until the controller restarts. The new
`MAX_ACTIVE_RUNS` cap (20) bounds the damage but doesn't stop it.

**Where.** `scenario-controller/controller.py`: the `runs` dict and `create_run`. `learning-service/server.py`
already drops idle sessions after `SESSION_RETENTION_SECONDS`.

**Change.** When the learning service forgets an idle session, close its run (`DELETE` on the controller).
Separately, the controller ends a `READY`/`INVESTIGATING` run with no session activity for N minutes (say
60). Prepared runs already expire (`PREPARED_RUN_MAX_AGE_SECONDS`).

**Risks.** Don't end a run a learner is still reading. Use the session's last-activity time, not the run's
age.

**Verify.** A unit test with a fake clock, and a live run left idle with a short timeout.

## 10. A `legacy` Compose profile without Logstash

**Measured.** Logstash takes 837 MiB and a JVM boot. Once #1 is done, it carries only the tutorial,
scenario and learning-service logs and the seeder's batch.

**Where.** `docker-compose.yml`: the `logstash`, `log-seeder` and microservice services, and the scenario
controller's `depends_on` (lines 213–227). The Logstash pipeline routes datasets to `tutorial-*` and
`scenario-*`.

**Change.** Put the microservices, `log-seeder` and Logstash under `profiles: [legacy]`. Give the controller,
learning service and telemetry another way to land their own events: write them straight to Elasticsearch
with `_bulk` (they already have its URL), or ship them with a small log shipper. If a shipper is wanted,
this is the one place Go or Rust pays off: Vector or Fluent Bit uses tens of MiB instead of 837 MiB.

**Risks.** It's the largest change. `depends_on` chains, the README's smoke steps, the live-traffic packs
(which need the microservices) and the `scenario-*`/`tutorial-*` indices the debrief or tests may read. Find
every reader first: `grep -rn "tutorial-\|scenario-\*\|microservices-" --include=*.py --include=*.mjs --include=*.js`.

**Verify.** `docker compose up` without the profile, then the full test list in the README's "Verify
locally", and `docker compose --profile legacy up` still runs the legacy run.

## 11. Alert-triage readiness

**Measured.** `active-alert-triage` can't be prepared ahead (it has managed resources). It takes **14.9 s**
to `READY`, of which **7.4 s** is waiting for its 5 s alert rules to fire and for one to recover.

**Where.** `learning/scenarios/active-alert-triage/scenario.json`: `managed_resources[].interval: "5s"` and the
`readiness_validators` (`kibana_rule_ready` ×2, and an `es_count` on `.alerts-stack.alerts-default` for the
recovered alert). The rule body is built at `scenario-controller/controller.py:1548`.

**Change options.**
- Shorter interval (`"1s"`; Kibana only warns below its default minimum unless
  `xpack.alerting.rules.minimumScheduleInterval.enforce` is set, and the lab doesn't set it). Faster to `READY`, but three rules per run then run
  every second for as long as the run lives. Combine with #9, or lengthen the interval once the run is
  `READY` (update the rule).
- Trigger the first execution at once after creating each rule, keeping the 5 s interval. Kibana's
  "Run soon" is an internal API (`POST /internal/alerting/rule/<id>/_run_soon` in recent versions, with
  `x-elastic-internal-origin: kibana`). Confirm the path in 9.5.2 before relying on it, and fall back to
  the interval if it returns 404.

`_run_soon` is the better first try: it costs nothing after `READY`.

**Verify.** Time to `READY` for `active-alert-triage` over a few runs, and
`python tests/live_scenario_matrix.py --scenario active-alert-triage --replay`.

---

## Considered: a Go/Rust background-noise generator, or shared noise between scenarios

**Not worth it for speed.** Per run, generating the incident's events takes **0.06–0.09 s**. The ~1,000
background documents are generated and indexed in **0.3–0.4 s** on a separate thread, off the path to
`READY` (`seed_background`). The time to `READY` goes to Elasticsearch and Kibana setup work (index
creation, saved-object import, refresh waits), which no generator language changes.

**Sharing noise between scenarios would change the lessons.** Each pack's noise is part of what it teaches:
`noise_lead` keeps one value the most common, and the packs use service exclusions, distractors and
`everyday_failures`. The rare-error, log-pattern and ES|QL count steps count over the whole data view.
Grading queries only `lab-<run_id>`, while the learner sees the data view, so shared noise in the learner's
view can make the learner's answer differ from the graded one.

**If denser, more realistic logs are wanted:**
- Raise density inside the existing generator. It's cheap and already off the critical path.
- Or add a shared ambient index with its own services and vocabulary that no pack uses (only 2xx/INFO
  lines). Generate it at boot with timestamps around then (not at image build, or it would be stale). Let
  each pack opt in. Then run `python tests/live_scenario_matrix.py --all` to confirm no answer changes.

## Deferred from the security audit: framing (`frame-ancestors`)

Not a speed change, but deferred from the 2026-12-09 security work because it needs its own testing. Kibana
and the launcher can be framed by any site (clickjacking). Add a `Content-Security-Policy: frame-ancestors`
header in `kibana-gateway/nginx.conf`:
- `'self'` for Kibana's paths.
- `'self' https://labs.iximiuz.com` for the launcher (`/launcher/`, `/preparing`, and `:8090`), because
  iximiuz shows it in the playground pane.

Kibana sends its own CSP header. Check how nginx and Kibana's headers combine (two CSP headers are both
enforced). Test the iximiuz pane, the preparation tab's handoff, and the coach's injection on a playground
before shipping.
