import asyncio
import time
import uuid
from collections import defaultdict
import aiohttp
import numpy as np
import pandas as pd

ROUTER = "http://127.0.0.1:8080"
CONTROL = "http://127.0.0.1:8081/schedule"


async def configure(session, schedule):
    async with session.put(CONTROL, json=schedule) as result:
        result.raise_for_status()


def summarize(rows, duration):
    ok = [row for row in rows if row[2] == 200]
    latency = [row[1] for row in ok]
    p = np.percentile(latency, [50,95,99]) if latency else [np.nan]*3
    reads = [row[3] for row in ok if row[3] is not None]
    return dict(arrival_rate=len(rows)/duration, throughput=len(ok)/duration,
                p50_ms=p[0], p95_ms=p[1], p99_ms=p[2],
                error_rate=1-len(ok)/max(1,len(rows)),
                timeout_rate=sum(row[2]==504 for row in rows)/max(1,len(rows)),
                stale_read_rate=sum(reads)/len(reads) if reads else np.nan,
                mean_ms=np.mean(latency) if latency else np.nan,
                checked_reads=len(reads))


async def run(session, seconds, w=2, r=2, zipf=False, writes=.25, rate=None,
              seed=42, concurrency=24, keys=1000):
    rng = np.random.default_rng(seed)
    weights = np.arange(1, keys+1)**(-.99 if zipf else 0.)
    cdf = np.cumsum(weights/weights.sum())
    prefix = uuid.uuid4().hex[:12]
    locks = defaultdict(asyncio.Lock)
    actors = {}
    truth, rows, pending = {}, [], set()
    start = time.perf_counter()
    sequence = 0

    async def issue(index, key, write):
        async with locks[key]:
            now = time.perf_counter()
            expected = truth.get(key, {})
            stale = None
            payload = dict(value=str(index), context=expected, writer=actors.get(key,prefix) if rate is None else None) if write else None
            try:
                async with session.request("PUT" if write else "GET",
                        f"{ROUTER}/kv/{prefix}-{key}?W={w}&R={r}", json=payload) as res:
                    status = res.status
                    if status == 200:
                        data = await res.json()
                        if write:
                            truth[key] = data["written"]["clock"]
                        else:
                            winner = data["siblings"][-1]["clock"] if data["siblings"] else {}
                            stale = any(winner.get(k,0)<v for k,v in expected.items())
                    else:
                        await res.read()
            except asyncio.TimeoutError:
                status = 504
            except aiohttp.ClientError:
                status = 503
            if write and status != 200:
                # The old actor's last tick may have committed without an acknowledgement.
                actors[key] = uuid.uuid4().hex
            rows.append((int(now-start), (time.perf_counter()-now)*1000, status, stale))

    def next_op():
        nonlocal sequence
        sequence += 1
        return issue(sequence, int(cdf.searchsorted(rng.random())), rng.random()<writes)

    async def worker():
        while time.perf_counter()-start < seconds:
            await next_op()

    if rate is None:
        await asyncio.gather(*(worker() for _ in range(concurrency)))
    else:
        credits = 0.
        for tick in range(seconds*10):
            await asyncio.sleep(max(0, start+tick/10-time.perf_counter()))
            credits += rate(tick/10)/10
            while credits >= 1:
                credits -= 1
                task = asyncio.create_task(next_op())
                pending.add(task)
                task.add_done_callback(pending.discard)
        await asyncio.sleep(max(0, start+seconds-time.perf_counter()))
        await asyncio.gather(*pending)
    elapsed = time.perf_counter()-start
    buckets = pd.DataFrame([dict(timestamp=i, **summarize([x for x in rows if x[0]==i],1))
                            for i in range(seconds)])
    return summarize(rows, elapsed), buckets

