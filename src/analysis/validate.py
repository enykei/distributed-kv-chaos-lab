"""Check the output contract independently of the telemetry estimators."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from matplotlib.image import imread


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(root=Path("artifacts")):
    for name in ("raw", "clean"):
        require((root / "datasets" / f"{name}.csv").stat().st_size > 0, name)
    for name in ("01_trace_eda", "02_quorum_benchmarks", "03_regime_models",
                 "04_inverse_reconstruction_grid"):
        pixels = imread(root / "plots" / f"{name}.png")
        require(pixels.shape[0] > 500 and pixels.std() > .01, name)
    scenarios = {f"scenario_{i:02}" for i in range(1, 11)}
    for name in scenarios:
        frame = pd.read_csv(root / "telemetry" / f"{name}.csv")
        require(np.array_equal(frame.timestamp, np.arange(60)), name)
        require((frame.throughput <= frame.arrival_rate).all(), name)
        require((frame.timeout_rate <= frame.error_rate + 1e-10).all(), name)
        require(frame.throughput.sum() > 0, name)
    benchmark = pd.read_csv(root / "benchmarks/quorum_benchmark.csv")
    matrix = {(w, 4-w, kind) for w in (1, 2, 3) for kind in ("Uniform", "Zipf")}
    require(set(zip(benchmark.W, benchmark.R, benchmark.distribution)) == matrix, "quorum matrix")
    require(benchmark.checked_reads.min() > 0, "no reads")
    regimes = pd.read_csv(root / "benchmarks/regime_sweep.csv")
    require(len(regimes) == 20 and regimes.throughput.min() > 0, "regime sweep")
    require(np.allclose(regimes.little_L, regimes.throughput*regimes.mean_ms/1000), "units")
    fits = json.loads((root / "results/regime_fits.json").read_text())
    for regime in "ABC":
        for model in ("kingman", "exponential"):
            require(np.isfinite(fits[regime][model]["r2"]), regime)
    score = pd.read_csv(root / "results/inverse_inference_scorecard.csv")
    require(set(score.scenario) == scenarios and len(score) == 40, "scenario coverage")
    require(np.isfinite(score.rmse).all(), "invalid reconstruction")
    print("Verified datasets, four plots, 600 telemetry buckets, six quorum settings, "
          "20 sweep points and 40 reconstruction scores.")


if __name__ == "__main__":
    validate()
