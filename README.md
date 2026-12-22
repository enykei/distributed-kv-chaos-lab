# Distributed KV chaos lab

A five-replica-host experiment for tracing an acknowledged write to disk and reconstructing injected faults from client observations. Python 3.11+, local storage, no cloud account. The lab runs on a trusted workstation. It has no authentication, external durability guarantee or multi-host failover.

## Measured on this workstation

The included evidence comes from Python 3.13 on Windows with eight native services and the Python object store. Docker and MinIO were unavailable for this run. The measurements are a single local trial.

- Across six configurations, successful throughput ranged from 445 to 598 ops/s. There were zero stale returns in 11,365 successful reads. Latency starts after per-key client locking, so Zipf results exclude waiting for a hot key. Throughput includes that wait.
- Kingman mean-latency R² was 0.832 in A, 0.025 in B and 0.476 in C. The fitted baseline capacity hit its upper bound. In B, p99 reached 654 ms while the exponential fit explained almost none of the variance. Neither capacity nor implied utilization is trustworthy for those fits.
- The ten minutes of telemetry yielded median curve R² of 0.980 on 15 changing channels. Three partition intervals matched the injected seconds exactly. Exponential onset error reached four seconds. The scorer leaves R² undefined for the other 25 flat channels.
- The estimator selected a second harmonic on three single-wave runs and detected varying baseline latency in all five runs with no injected delay. These false positives show why the curve score alone is insufficient. No fault identity is inferred from a timeout alone.

Run `python -m src.analysis.validate` to check the archived evidence. The all target runs these checks before packaging.

## Run on Windows

From the repository root with Python and Docker Desktop in Linux container mode, run

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\run.ps1 all
.\run.ps1 down
```

If script execution is disabled, use `.\.venv\Scripts\python lab.py all`. With an activated environment, `make all` runs the same workflow. The first Docker build needs public Python wheels and a free Python base image. No cloud credentials are used. To work offline after Python dependencies are installed, run `.\run.ps1 all -Native`. This launches eight processes on loopback and stops them on exit. The full run automatically selects native mode if Docker is absent. Native service logs, WALs and objects persist in `.local/`. Keep native and Compose runs separate because their ports overlap.

| Target | What it does |
|---|---|
| up | Build the Python image and start eight Compose services |
| down | Stop Compose while preserving named volumes |
| ingest | Generate or fetch a trace, upload both versions and plot distributions |
| benchmark | Run six quorum comparisons and 20 regime points |
| chaos | Run ten real 60-second scenarios sequentially |
| infer | Estimate from CSV in one process, then score in another |
| test | Run pytest with isolated temporary stores and live loopback RPCs |
| package | Create and CRC-check Name_Surname_Distributed_Storage.zip |
| all | Test, start, ingest, benchmark, inject, infer and package |

For individual network stages, start Compose first or append `-Native` to the runner. Use `python lab.py benchmark --native` on other platforms. Set `BENCH_SECONDS` to change each five-second benchmark window. Allow at least 13 minutes for the complete run. Do not run two traffic drivers at once. A schedule controls the whole cluster.

The first Compose start attempts `cgr.dev/chainguard/minio:latest` with local credentials `minioadmin` / `minioadmin`. On pull failure, the runner applies `compose.mock.yml` to run a filesystem-backed Python service implementing the path-style S3 bucket creation and PUT/GET/HEAD operations used here. The selected backend is recorded in `.local/store` so the next run sees the same snapshot tier. Keep this file with the volumes. Switching tiers without migrating snapshots loses the compacted prefix of each WAL.

## Data path

```text
async clients ──► router :8080 ──► proxy :8081 ──► 3 distinct owners of 5
                       │                    ▲                 │
                 SHA-256 ring         100 ms schedule         ├─ local WAL
                 128 vnodes/host                             └─ snapshot bucket :9000
trace ingestor ──────────────────────────────────────────────► trace bucket :9000
```

The router accepts GET, PUT and DELETE on a single path segment. Node ports 9101 through 9105 expose replica RPCs and health counters. POST on the replica key path performs replication. The proxy drops individual replica requests with HTTP 503 and represents a partition by immediately returning HTTP 504. The client controls offered rate at the same 100 ms cadence. The proxy handles application traffic only.

```powershell
$uri = 'http://127.0.0.1:8080/kv/example?W=2&R=2'
Invoke-RestMethod -Method Put -Uri $uri -ContentType application/json -Body '{"value":"blue"}'
Invoke-RestMethod -Uri $uri
Invoke-RestMethod -Method Delete -Uri $uri
Invoke-RestMethod -Uri http://127.0.0.1:8080/health
```

- Without a context, mutation first reads R replicas. Submit a previous response's `context` to write causally in one round. An explicit empty context creates a blind write. A serialized client can reuse a unique `writer` ID to bound clock growth. Rotate that ID after ambiguous failures. Anonymous writes allocate a fresh actor. GET returns 200 with a null value on absence or deletion. Tombstones retain causal history.
- The router returns after W or R successes. Outstanding writes continue. A read also gathers late replies and repairs reachable stale replicas asynchronously. A failed write may have reached some replicas. Retry semantics are therefore ambiguous.
- Causally dominated records disappear. Concurrent siblings remain visible. The greatest wall-clock timestamp wins the projection with a unique ID breaking ties. The merged context supersedes all observed siblings on a subsequent write. The ring and quorum defaults live in `config/cluster_config.yaml`, expressed in the JSON subset of YAML.
- CRC32 protects each JSONL frame. A torn tail is truncated and interior corruption fails recovery. Every new record is synced before acknowledgement. A background task serializes a full sorted snapshot under the node write lock at 500 dirty keys or 1,500 logged mutations. It publishes content-addressed data, immutable metadata and a latest pointer before truncation. Recovery verifies the SHA-256 digest and replays the suffix idempotently. Reads continue during snapshot upload.
- A quorum intersection is a visibility condition under fixed ownership. There is no consensus, membership transition protocol or guarantee of linearizability. Repairs require a later read. Tombstones, old snapshots, unique clock dimensions and resident keys need retention policies before long-running deployment. Cluster traffic and local test credentials should stay on loopback.

## Reading the experiments

The default offline trace uses Pareto gaps, lognormal intensity blocks, a time-varying read mix and finite Zipf popularity. Set `TRACE_URL` to a public HTTPS CSV with numeric timestamp in seconds, key and op (GET, PUT or DELETE) to ingest a real trace. The generator is a controlled workload model. No claim of production provenance is made for it.

The benchmark uses fresh keys, serializes operations per key and checks each successful read against every component of its last acknowledged write clock. Unwritten keys have an empty expectation. The stale fraction is exact for this client and acknowledged history. Failed writes can still be visible. Different runs use random namespaces to avoid old data and seeded choices for operations, ranks and drops. Wall time, RPC ordering and observed latency vary.

Chaos uses W=R=3 to expose missing owners. One-second cohorts use request start time and count successful completions for that cohort. Percentiles cover successes only. Timeout rate is a subset of error rate. Independent per-replica loss maps to client failure probability 1 − (1 − p)³. The estimator removes timeout failures before inversion. Coincident timeout and loss mechanisms would require a separate observation model.

The estimator uses FFT peaks, least-squares sine coefficients, recursive CUSUM, discrete step searches and bounded nonlinear regression. Selection uses BIC with a channel noise variance added to residual variance. Frequency resolution is 1/60 Hz. One-second aggregation shifts sine phase and smooths edges. Partition height depends on ownership. A timeout trace alone cannot uniquely identify the missing node. The grid scales partition observations by fitted height and removes the fitted latency baseline. Negative R² indicates a fit worse than the hidden mean. Flat reference series have undefined R². Missing coefficient errors mean a parameter was absent from the selected family or inapplicable.

## Outputs

| Directory under artifacts | Evidence |
|---|---|
| datasets, plots | Raw and cleaned CSV, trace EDA, quorum panels, queue curves, 10 × 4 reconstruction grid |
| benchmarks | Quorum comparison and empirical regime sweeps including Little’s Law |
| telemetry | Ten one-second client time series |
| ground_truth_secret | Generator manifest, opened only by evaluation after estimation |
| results | Trace summary, bottleneck observations, regime coefficients, estimates and CSV/JSON scorecards |

See [the technical talk](presentation_deck.md) for the experiment walkthrough. The archive includes the manifest for reproducible evaluation. Keep it separate from the telemetry when conducting a blind study.
