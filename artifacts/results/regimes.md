# Queueing diagnostics

- A mean_ms spans 6.78–15.50 ms over 10.0–79.8 ops/s. kingman R² = 0.840.
- A p99_ms spans 18.20–39.64 ms over 10.0–79.8 ops/s. exponential R² = 0.712.
- B mean_ms spans 3.94–194.81 ms over 251.7–431.1 ops/s. kingman R² = 0.046.
- B p99_ms spans 6.16–376.84 ms over 251.7–431.1 ops/s. exponential R² = 0.036.
- C mean_ms spans 4.14–86.92 ms over 239.1–573.1 ops/s. kingman R² = 0.372.
- C p99_ms spans 10.94–159.66 ms over 239.1–573.1 ops/s. exponential R² = 0.545.

Kingman fits an effective single bottleneck to end-to-end means. The service time follows from fitted capacity. The two squared coefficients of variation are identifiable only through their average. Little’s Law uses successful throughput and mean successful response time in seconds for estimated requests in service or waiting.

Closed-loop concurrency can increase while completed throughput falls. A monotone curve then cannot follow both branches. WAL flushes and snapshot locks can introduce correlated stalls. TCP head-of-line delays and waiting for the second of three replicas amplify tails, especially when only two respond. These are candidate mechanisms. The fit alone cannot distinguish them.