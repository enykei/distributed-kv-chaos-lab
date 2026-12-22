import asyncio
from contextlib import AsyncExitStack
import numpy as np
import pandas as pd
import pytest
from aiohttp.test_utils import TestServer, TestClient
from src.common.models import NODES
from src.storage_node.storage_engine import Engine
from src.storage_node import server,mock,objects
from src.coordinator.router import Router
from src.chaos_proxy.proxy import Proxy, Schedule
from src.analysis.inverse_inference import estimate, select
from src.analysis.chaos_scenarios import CASES
from src.analysis.regime_modeling import kingman, exponential, r2
from src.workload.load_generator import summarize
from src.workload.trace_ingestor import generate


def test_live_partition_repair_and_delete(tmp_path,monkeypatch):
    async def check():
        async with AsyncExitStack() as stack:
            async def host(app):
                site = await stack.enter_async_context(TestServer(app))
                return str(site.make_url("/")).rstrip("/")
            monkeypatch.setattr(mock,"ROOT",tmp_path/"objects")
            monkeypatch.setenv("S3_URL",await host(mock.app()))
            engines = {n:Engine(n,tmp_path/n,objects.client()) for n in NODES}
            proxy = Proxy({n:await host(server.app(e)) for n,e in engines.items()})
            router = Router(await host(proxy.app()))
            http = await stack.enter_async_context(TestClient(TestServer(router.app())))
            key = "document"
            missing = router.ring.get_preference_list(key,3)[0]
            proxy.reset(Schedule(partition=(missing,0,120)))
            url = "/kv/"+key
            assert (await http.put(url,json={"value":"first"})).status==200
            assert key not in engines[missing].table
            assert (await http.get(url+"?R=3")).status==504
            proxy.reset(Schedule())
            assert (await (await http.get(url)).json())["value"]=="first"
            for _ in range(100):
                if key in engines[missing].table:
                    break
                await asyncio.sleep(.01)
            assert engines[missing].table[key][0].value=="first"
            assert router.repairs>=1
            result = await (await http.put(url+"?W=3",json={"value":"second","context":{}})).json()
            assert result["conflicts"]==1
            assert (await http.delete(url+"?W=3")).status==200
            deleted = await (await http.get(url+"?R=3")).json()
            assert deleted["value"] is None and deleted["conflicts"]==0
            assert (await http.get(url+"?R=4")).status==400
            proxy.reset(Schedule(ramp=(1,-1)))
            assert (await http.get(url)).status==503
    asyncio.run(check())


def test_signal_recovery_without_manifest(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    t = np.arange(60)
    y = 60+15*np.sin(2*np.pi*t/10+.4)+8*np.sin(2*np.pi*t/20)
    loss = .006*np.maximum(t-7,0)
    frame = pd.DataFrame(dict(timestamp=t,arrival_rate=y,error_rate=1-(1-loss)**3,
        timeout_rate=np.zeros(60),p50_ms=8+4*np.exp(.06*(t-9))*(t>=9)))
    models = estimate(frame)
    assert models["arrival"]["model"]=="dual_sine"
    assert models["arrival"]["parameters"]["waves"][0]["phi"]==pytest.approx(.4)
    assert models["loss"]["parameters"]["m"]==pytest.approx(.006)
    assert models["delay"]["parameters"]["k"]==pytest.approx(.06,abs=.005)
    box = select(((t>=8)&(t<37))*.6,"partition")
    assert box["parameters"]["start"]==8 and box["parameters"]["end"]==37


def test_schedules_and_curves():
    assert len(CASES)==10
    for name,params in CASES:
        schedule = Schedule(**params)
        for tick in range(600):
            state = schedule.at(tick/10)
            assert 0<=state["loss"]<=1 and state["arrival"]>0
    x = np.arange(1,100)
    for curve in [kingman(x,101,1,0),exponential(x,1,.01,2)]:
        assert np.all(np.diff(curve)>0) and r2(curve,curve)==1
    assert generate(n=100).equals(generate(n=100))
    summary = summarize([(0,1,200,True),(0,5,200,False),(0,10,504,None)],1)
    assert summary["stale_read_rate"]==.5 and summary["timeout_rate"]==1/3

