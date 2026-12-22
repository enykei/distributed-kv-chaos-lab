import asyncio
import json
from pathlib import Path
import aiohttp
from src.chaos_proxy.proxy import Schedule
from src.workload.load_generator import configure, run

WAVE = [(22, .05, .35)]
PART = ("node-3", 15, 40)
RAMP = (.007, 10)
EXP = (6, .065, 10)
CASES = [
    ("sine_traffic", dict(waves=WAVE)),
    ("step_partition", dict(partition=PART)),
    ("exp_latency", dict(exponential=EXP)),
    ("linear_loss", dict(ramp=RAMP)),
    ("periodic_gc", dict(pulse=(95, 10, 2))),
    ("sine_plus_partition", dict(waves=WAVE, partition=PART)),
    ("ramp_loss_plus_exp_latency", dict(ramp=RAMP, exponential=EXP)),
    ("dual_sine_traffic", dict(waves=[(18,.05,0),(11,.15,0)])),
    ("partition_plus_exp_recovery", dict(partition=PART, exponential=(130,-.16,40))),
    ("triple_compound", dict(waves=WAVE, ramp=RAMP, jump=(75,30)))
]


async def main(seconds=60):
    folder = Path("artifacts/telemetry")
    folder.mkdir(parents=True, exist_ok=True)
    secret = Path("artifacts/ground_truth_secret/scenarios_manifest.json")
    secret.parent.mkdir(parents=True, exist_ok=True)
    manifest = {}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3)) as session:
        try:
            for i,(name,params) in enumerate(CASES, 1):
                label = f"scenario_{i:02}"
                print(label, name, flush=True)
                schedule = Schedule(seed=300+i, **params)
                manifest[label] = dict(name=name, coefficients=schedule.model_dump(),
                    equations=dict(arrival="base + sum(A*sin(2*pi*f*t+phi))",
                        partition="start <= t < end", exponential="d*exp(k*(t-start)) for t>=start",
                        ramp="clip(m*(t-start),0,1)", pulse="height if t%period<width",
                        jump="height if t>=start"))
                await configure(session, schedule.model_dump())
                stats, buckets = await run(session, seconds, 3, 3, seed=schedule.seed,
                                            rate=lambda t: schedule.at(t)["arrival"])
                if not stats["throughput"]:
                    raise RuntimeError("no successful requests")
                buckets.to_csv(folder / f"{label}.csv", index=False)
        finally:
            await configure(session, {})
    secret.write_text(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
