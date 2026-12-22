---
marp: true
theme: default
paginate: true
style: |
  section { font-family: 'Segoe UI', sans-serif; color: #14334b; font-size: 29px; padding: 55px 75px; }
  h1 { color: #105f74; font-size: 46px; }
  strong { color: #ae422b; }
  code { background: #eef5f6; }
  table { font-size: 24px; }
  section.lead { background: #10354a; color: white; }
  section.lead h1 { color: #67d6c0; font-size: 56px; }
---

<!-- _class: lead -->

# What happened inside the cluster?

Distributed key-value storage and chaos telemetry reconstruction

**Engineering walkthrough** · 17 minutes + 10 minutes for Q&A

<!-- Open by asking what a client could infer if all server logs disappeared. Return to that question on slide 15. -->

---

# 01 / Two contracts to test

**Storage** · An acknowledged mutation has reached durable storage on at least W distinct owners.

**Diagnosis** · Given only one-second client observations, estimate the type, timing and intensity of a fault.

One machine, five storage processes, a controlled fault path and an independent scoring stage.

<!-- Spend one minute separating durability, visibility and causal ordering. A timeout alone tells us very little about which replicas committed. -->

---

# 02 / Follow one request

```text
Python driver ──► stateless router ──► chaos proxy
                         │                 │
                    SHA-256 ring     delay / drop / isolate
                                           │
                                 three of five owners
                                   │       │       │
                                  WAL     WAL     WAL
                                   └───────┼───────┘
                                    local S3 tier
```

128 tokens per node · deterministic clockwise walk · skip repeated hosts

<!-- Trace a single key to three unique owners. Explain why a failed host keeps its position on the ring throughout an experiment. -->

---

# 03 / Establish the workload

![bg right:55% contain](artifacts/plots/01_trace_eda.png)

120,000 synthetic operations

- 77.2% reads
- Fitted popularity α ≈ 1.105
- Fano factor 40.6 at one second and 251.8 at one minute

A constant average rate hides bursts and hot keys.

<!-- Show how lognormal intensity blocks and Pareto gaps create overdispersion. These are generated observations, not a claim about a specific production fleet. -->

---

# 04 / Which replica sets must intersect?

| W | R | Critical path | One unavailable owner |
|---|---|---|---|
| 1 | 3 | First durable acknowledgement | Reads fail |
| 2 | 2 | Second response each way | Both can succeed |
| 3 | 1 | All writes, first read | Writes fail |

All three have **R + W > N** for N = 3.

Intersection helps a later reader observe a completed write. Concurrent mutations still need a conflict policy.

<!-- Draw two sets of two on three circles. Discuss why the fourth and fifth nodes are not substitute owners. -->

---

# 05 / Preserve both sides of a race

```text
             {a:1}  blue
             /          \
   {a:1,b:1} red     {a:1,c:1} green
             \          /
            {a:1,b:1,c:1,d:1} merged
```

Concurrent versions survive as siblings. Timestamp and ID choose a deterministic visible value.

A later mutation can carry the joined context. Read repair sends missing siblings to responsive owners.

<!-- Wall clocks may skew. Causality takes precedence over timestamps. A delete is a version carrying a null value. -->

---

# 06 / The crash boundary

1. Append CRC32 and a JSON frame, then flush and fsync.
2. Publish the in-memory version and acknowledge.
3. At the threshold, upload sorted state and its digest manifest.
4. Publish the latest pointer, then truncate the WAL.

**Crash after step 3** · The previous pointer and complete WAL still recover the state.

**Crash after pointer publication** · Replayed duplicates collapse by ID.

<!-- Explain the cost of holding the writer lock during snapshot upload. Show why a partial last frame is different from interior corruption. -->

---

# 07 / Six quorum measurements

![bg right:55% contain](artifacts/plots/02_quorum_benchmarks.png)

Uniform and Zipf α = 0.99

20 closed-loop workers

Per-key serialization gives the reader an exact acknowledged version to check.

Windows native run · 445–598 ops/s. Zero stale returns in 11,365 reads. Hot-key lock waiting is outside RPC latency.

<!-- Fast acknowledgements still leave background RPCs. Inspect the time spent in WAL appends, event-loop lag and additional repair RPCs. -->

---

# 08 / Three operating regimes

**A** · Offered load from 10 to 80 requests/s with balanced quorums

**B** · 95% writes, increasing from one to 80 workers

**C** · Node 3 isolated, two responses still required

Little’s Law estimates average successful requests in flight

$$L = \lambda_{success}\, E[T_{success}]$$

<!-- Compare the open-loop baseline with concurrency-controlled stress. Keep throughput and latency in consistent units. -->

---

# 09 / How well does a single queue fit?

![bg right:56% contain](artifacts/plots/03_regime_models.png)

$$T \approx d_0+\frac{\rho}{1-\rho}\frac{c_a^2+c_s^2}{2}\tau$$

$$p99 \approx a e^{b\lambda}+c$$

Kingman R² fell from **0.832** in A to **0.025** in B. Regime C reached **0.476**. Throughput can fall while backlog grows. Treat fitted capacity cautiously.

<!-- Look for multiple response times at the same throughput. Effective capacity is a regression parameter. A weak R squared is evidence against that approximation. -->

---

# 10 / Five isolated signals

| Run | Injection | Expected observation |
|---|---|---|
| 01 | Sine traffic | Narrow arrival peak |
| 02 | Node partition | Bounded timeout plateau |
| 03 | Exponential delay | Convex median latency |
| 04 | Linear replica loss | Nonlinear client error rate |
| 05 | Periodic pauses | Square pulses and harmonics |

60 seconds each · schedule ticks every 100 ms · one-second observations

<!-- Explain the deliberate move to all-three quorums. It makes an individual missing owner visible. The benchmark instead measures tolerance. -->

---

# 11 / Five overlapping signals

| Run | Composition | Identification challenge |
|---|---|---|
| 06 | Wave + partition | Moving sample size |
| 07 | Loss + exponential delay | Fewer successful latencies |
| 08 | Two traffic frequencies | Resolve harmonics |
| 09 | Partition + exponential recovery | Find the rejoin edge |
| 10 | Wave + loss + latency jump | Separate three channels |

The recovery delay in run 09 is injected. Its shape is known only to the generator and scorer.

<!-- Contrast an injected recovery law with the unmeasured internal repair workload. The latter cannot be established from a smooth curve. -->

---

# 12 / Infer before opening the manifest

1. FFT peaks propose frequencies. Fit sine and cosine weights.
2. Recursive CUSUM identifies candidate transitions.
3. Search step intervals and fit bounded exponential curves.
4. Penalize additional coefficients with BIC. Persist estimates.
5. A separate process opens the manifest and scores each signal.

For three independent required replies, per-replica loss is
$p = 1 - (1 - e)^{1/3}$ after accounting for timeout errors.

<!-- Describe the observer assumptions explicitly. Different retry policies or correlated losses change this inverse map. -->

---

# 13 / Where reconstruction succeeds

![bg right:43% contain](artifacts/plots/04_inverse_reconstruction_grid.png)

Each row is one experiment. Columns show arrivals, delay, loss and partition.

Median R² **0.980** on 15 changing channels. All three partition intervals matched. The estimator added a spurious harmonic to three single-wave traces.

One-second bins shift phase. Ownership changes the height of a partition plateau.

<!-- Zoom into the separate full-resolution PNG. Compare runs 07 and 09, then inspect missing parameters in the CSV. -->

---

<!-- _class: lead -->

# What can the client prove?

Repeated timing patterns and changes in availability are observable. Multiple internal causes can produce the same external trace.

Next experiment · perturb a second replica, vary the retry policy and repeat across independent machines.

## Q&A · 10 minutes

<!-- Invite discussion of conflict semantics, correlated failures, model selection and external validity. -->
