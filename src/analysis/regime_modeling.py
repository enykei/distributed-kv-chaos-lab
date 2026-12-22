import asyncio
import json
import os
import aiohttp
import numpy as np
import pandas as pd
from scipy.optimize import curve_fit
from src.workload.load_generator import configure, run, ROUTER
from src.analysis.report import plt, save, path


def kingman(x, capacity, variability, floor):
    # tau = 1/capacity seconds, variability = (ca² + cs²)/2
    return floor + 1000*variability/capacity*x/(capacity-x)


def exponential(x, a, b, c):
    return a*np.exp(b*x)+c


def r2(y, predicted):
    return float(1-((y-predicted)**2).sum()/max(1e-12,((y-y.mean())**2).sum()))


def fit(data):
    fig, axes = plt.subplots(2,3,figsize=(14,7))
    results, lines = {}, ["# Queueing diagnostics", ""]
    for col,(label,frame) in enumerate(data.groupby("regime")):
        x = frame.throughput.to_numpy()
        grid = np.linspace(x.min(),x.max(),150)
        results[label] = {}
        for row,(field,func,params) in enumerate([
                ("mean_ms",kingman,["capacity_ops_s","variability","floor_ms"]),
                ("p99_ms",exponential,["a_ms","b_seconds","c_ms"])]):
            y = frame[field].to_numpy()
            high = x.max()
            if row == 0:
                initial = [high*1.1,1,y.min()/2]
                bounds = ([high*1.00001,0,0],[high*100,1e5,np.inf])
            else:
                initial = [1,1/high,y.min()/2]
                bounds = ([0,0,0],[np.inf,50/high,np.inf])
            coeff,_ = curve_fit(func,x,y,p0=initial,bounds=bounds,max_nfev=20000,x_scale="jac")
            score = r2(y,func(x,*coeff))
            estimate = dict(zip(params,coeff),r2=score)
            if row == 0:
                estimate.update(tau_ms=1000/coeff[0], peak_rho=high/coeff[0])
            results[label][func.__name__] = estimate
            axis = axes[row,col]
            axis.scatter(x,y)
            axis.plot(grid,func(grid,*coeff),color="#e76f51")
            axis.set(title=f"{label} · {func.__name__} · R² {score:.2f}",
                     xlabel="Successful ops/s",ylabel=field)
            lines.append(f"- {label} {field} spans {y.min():.2f}–{y.max():.2f} ms "
                         f"over {x.min():.1f}–{high:.1f} ops/s. {func.__name__} R² = {score:.3f}.")
    lines.extend(["", "Kingman fits an effective single bottleneck to end-to-end means. "
        "The service time follows from fitted capacity. The two squared coefficients of variation "
        "are identifiable only through their average. Little’s Law uses successful throughput "
        "and mean successful response time in seconds for estimated requests in service or waiting.",
        "", "Closed-loop concurrency can increase while completed throughput falls. "
        "A monotone curve then cannot follow both branches. WAL flushes and snapshot locks "
        "can introduce correlated stalls. TCP head-of-line delays and waiting for the second "
        "of three replicas amplify tails, especially when only two respond. These are candidate "
        "mechanisms. The fit alone cannot distinguish them."])
    path("results/regime_fits.json").write_text(json.dumps(results,indent=2))
    path("results/regimes.md").write_text("\n".join(lines),encoding="utf8")
    save(fig,"03_regime_models")


async def counters(session):
    async def read(url):
        async with session.get(url+"/health") as result:
            result.raise_for_status()
            return await result.json()
    router,*nodes = await asyncio.gather(read(ROUTER),*(read(f"http://127.0.0.1:{port}")
                                                       for port in range(9101,9106)))
    return dict(router,flush_ms=sum(n["flush_ms"] for n in nodes))


async def benchmark(session, duration):
    rows = []
    before = await counters(session)
    for zipf in (False,True):
        for w,r in [(1,3),(2,2),(3,1)]:
            print("benchmark",w,r,zipf,flush=True)
            stats,_ = await run(session,duration,w,r,zipf,concurrency=20)
            rows.append(dict(W=w,R=r,distribution="Zipf" if zipf else "Uniform",**stats))
    after = await counters(session)
    df = pd.DataFrame(rows)
    df.to_csv(path("benchmarks/quorum_benchmark.csv"),index=False)
    fig,axes = plt.subplots(2,2,figsize=(11,7))
    for ax,field in zip(axes.flat,["throughput","p50_ms","p99_ms","stale_read_rate"]):
        df.pivot(index="W",columns="distribution",values=field).plot.bar(ax=ax,rot=0)
        ax.set(title=field,xlabel="W (R = 4 − W)")
    save(fig,"02_quorum_benchmarks")
    path("results/bottlenecks.md").write_text(
        f"# Resource observations\n\nRouter peak scheduling lag since startup was "
        f"{after['max_loop_lag_ms']:.2f} ms. Large lag can indicate asyncio saturation or OS scheduling. "
        f"Summed WAL append time including thread dispatch and fsync was "
        f"{after['flush_ms']-before['flush_ms']:.1f} ms across five replicas. "
        f"Read repair added {after['repairs']-before['repairs']} RPCs beyond normal fan-out. "
        f"These extra writes contend for the same WAL lock. Peak p99 was {df.p99_ms.max():.2f} ms. "
        "Overlapping node times cannot be added to infer client latency.",encoding="utf8")


async def main():
    duration = int(os.getenv("BENCH_SECONDS","5"))
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3)) as session:
        await configure(session,{})
        await benchmark(session,duration)
        rows = []
        try:
            for label,levels in [("A",[10,20,35,50,65,80]),("B",[1,3,6,12,24,48,80]),
                                 ("C",[1,2,4,8,16,32,48])]:
                if label == "C":
                    await configure(session,dict(partition=["node-3",0,86400]))
                for level in levels:
                    print("regime",label,level,flush=True)
                    stats,_ = await run(session,duration,concurrency=level,
                        rate=(lambda t: level) if label=="A" else None,
                        writes=.95 if label=="B" else .25)
                    rows.append(dict(regime=label,level=level,
                        little_L=stats["throughput"]*stats["mean_ms"]/1000,**stats))
        finally:
            await configure(session,{})
    data = pd.DataFrame(rows)
    data.to_csv(path("benchmarks/regime_sweep.csv"),index=False)
    fit(data)


if __name__ == "__main__":
    asyncio.run(main())
