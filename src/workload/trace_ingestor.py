import io
import json
import logging
import os
import urllib.request
import numpy as np
import pandas as pd
from src.analysis.report import path, plt, save
from src.storage_node.objects import client, ensure


def generate(seed=42, n=120000):
    rng = np.random.default_rng(seed)
    # Correlated blocks of intensity and a Pareto renewal process within a block.
    intensity = np.repeat(rng.lognormal(0,.85,(n+399)//400),400)[:n]
    timestamp = np.cumsum(.006*(1+rng.pareto(1.65,n))/intensity)
    ranks = np.arange(1,5001)
    prob = ranks**-1.12
    return pd.DataFrame(dict(timestamp=timestamp,
        key=rng.choice(ranks,n,p=prob/prob.sum()),
        op=np.where(rng.random(n)<.76+.12*np.sin(timestamp/150),"GET","PUT")))


def acquire():
    url = os.getenv("TRACE_URL")
    if url and url.startswith("https://"):
        try:
            with urllib.request.urlopen(url, timeout=12) as response:
                blob = response.read(64*1024**2)
            data = pd.read_csv(io.BytesIO(blob))
            if {"timestamp","key","op"} <= set(data):
                return blob, data, "public CSV"
        except (OSError, ValueError) as exc:
            logging.warning("offline fallback: %s", exc)
    data = generate()
    return data.to_csv(index=False).encode(), data, "synthetic Pareto/Zipf seed 42"


def analyze(data, source):
    t = data.timestamp.to_numpy()
    dt = np.sort(np.diff(t))
    counts = data.key.value_counts().to_numpy()
    rank = np.arange(1,len(counts)+1)
    mask = counts >= 10
    slope, intercept = np.polyfit(np.log(rank[mask]),np.log(counts[mask]),1)
    fig, axes = plt.subplots(2,2,figsize=(11,7))
    a,b,c,d = axes.flat
    a.loglog(dt,np.arange(len(dt),0,-1)/len(dt))
    a.set(title="Inter-arrival survival",xlabel="Gap (s)",ylabel="P(gap ≥ x)")
    ratio = (data.op=="GET").groupby((data.timestamp-t[0])//30).mean()
    b.stackplot(ratio.index*30,ratio,1-ratio,labels=["Read","Write"])
    b.set(title="Operation mix · 30 s bins",xlabel="Time (s)",ylabel="Fraction")
    b.legend()
    c.loglog(rank,counts,".",ms=2)
    c.loglog(rank,np.exp(intercept)*rank**slope,label=f"α = {-slope:.3f}")
    c.set(title="Key popularity",xlabel="Rank",ylabel="Requests")
    c.legend()
    fano = {}
    for window in [1,10,60]:
        bins = np.bincount(((t-t[0])/window).astype(int))[:-1]
        fano[str(window)] = float(bins.var()/bins.mean()) if bins.size and bins.mean() else 0
    d.bar(list(fano),list(fano.values()))
    d.set(title="Count dispersion",xlabel="Window (s)",ylabel="Variance / mean")
    save(fig,"01_trace_eda")
    report = dict(source=source, requests=len(t), read_share=float((data.op=="GET").mean()),
                  zipf_alpha=-slope, fano=fano, gap_p50_p99_seconds=np.percentile(dt,[50,99]).tolist(),
                  interpretation="Fano above one indicates excess count variance. Rank fit uses keys with at least ten hits.")
    path("results/trace_summary.json").write_text(json.dumps(report,indent=2))


def main():
    s3 = client()
    for bucket in ("cluster-traces","kv-snapshots"):
        ensure(s3,bucket)
    raw, data, source = acquire()
    data["timestamp"] = pd.to_numeric(data.timestamp,errors="coerce")
    clean = data.dropna().loc[lambda df: df.op.isin(["GET","PUT","DELETE"])].sort_values("timestamp")
    for name,body in [("raw.csv",raw),("clean.csv",clean.to_csv(index=False).encode())]:
        path("datasets/"+name).write_bytes(body)
        s3.put_object(Bucket="cluster-traces",Key=name,Body=body)
    analyze(clean,source)
    print(source, len(clean))


if __name__ == "__main__":
    main()
