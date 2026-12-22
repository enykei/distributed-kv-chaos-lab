import json
import numpy as np
import pandas as pd
from src.analysis import evaluate, inverse_inference, regime_modeling
from src.workload import trace_ingestor


def test_estimate_then_score(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "artifacts"
    (folder / "telemetry").mkdir(parents=True)
    t = np.arange(60)
    data = pd.DataFrame(dict(timestamp=t,arrival_rate=50+10*np.sin(2*np.pi*t/12),
        error_rate=0.,timeout_rate=0.,p50_ms=5.))
    data.to_csv(folder / "telemetry/scenario_01.csv",index=False)
    inverse_inference.main()
    assert (folder / "results/estimates.json").exists()
    manifest = {"scenario_01":{"coefficients":{"waves":[[10,1/12,0]]}}}
    (folder / "ground_truth_secret").mkdir()
    (folder / "ground_truth_secret/scenarios_manifest.json").write_text(json.dumps(manifest))
    evaluate.main()
    score = pd.read_csv(folder / "results/inverse_inference_scorecard.csv")
    assert score.rmse.max()<1e-8
    assert score.r2.iloc[0]>.999


def test_fit_and_trace_reports(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    trace_ingestor.analyze(trace_ingestor.generate(n=12000),"test")
    x = np.linspace(10,150,10)
    data = pd.DataFrame(dict(regime="A",throughput=x,
        mean_ms=regime_modeling.kingman(x,180,2,5),
        p99_ms=regime_modeling.exponential(x,4,.02,8)))
    regime_modeling.fit(pd.concat([data.assign(regime=label) for label in "ABC"]))
    results = json.loads((tmp_path / "artifacts/results/regime_fits.json").read_text())
    assert results["B"]["kingman"]["r2"]>.999
    assert results["C"]["exponential"]["r2"]>.999
