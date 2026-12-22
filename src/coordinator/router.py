import asyncio
import logging
import time
import uuid
from urllib.parse import quote
import aiohttp
from aiohttp import web
from src.common.hashing import ConsistentHashRing
from src.common.models import CONFIG, NODES, LOCAL, Mutation, Entry, Record, reconcile, response
from src.common.vector_clock import VectorClock

PROXY = "http://127.0.0.1:8081" if LOCAL else "http://proxy:8081"


class Router:
    def __init__(self, proxy=PROXY):
        self.proxy = proxy
        self.ring = ConsistentHashRing(NODES, CONFIG["vnodes"])
        self.tasks = set()
        self.repairs = self.failures = self.conflicts = 0
        self.lag = 0

    def spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def rpc(self, node, key, entry=None, method="GET"):
        url = f"{self.proxy}/{node}/kv/{quote(key, safe='')}"
        try:
            async with self.session.request(method, url, json=entry and entry.model_dump(),
                                            allow_redirects=False) as result:
                if result.status == 200:
                    return node, [Record(**r) for r in (await result.json())["siblings"]]
                status = result.status
        except asyncio.TimeoutError:
            status = 504
        except (aiohttp.ClientError, ValueError, KeyError):
            status = 503
        self.failures += 1
        return node, status

    async def finish_read(self, key, replies):
        states = {node: data for node, data in await asyncio.gather(*replies)
                  if isinstance(data, list)}
        merged = reconcile([r for state in states.values() for r in state])
        for owner, versions in states.items():
            if versions != merged:
                self.repairs += 1
                self.spawn(self.rpc(owner, key, Entry(key=key, versions=merged), "POST"))

    async def quorum(self, key, required, entry=None, method="GET"):
        jobs = [self.spawn(self.rpc(owner, key, entry, method))
                for owner in self.ring.get_preference_list(key, CONFIG["N"])]
        if not entry:
            self.spawn(self.finish_read(key, jobs))
        records, successes, timed_out = [], 0, False
        for reply in asyncio.as_completed(jobs):
            _, data = await reply
            if isinstance(data, list):
                successes += 1
                records.extend(data)
                if successes >= required:
                    merged = reconcile(records)
                    self.conflicts += int(len(merged) > 1)
                    return response(merged)
            else:
                timed_out |= data == 504
        raise web.HTTPGatewayTimeout() if timed_out else web.HTTPServiceUnavailable()

    async def handle(self, request):
        key = request.match_info["key"]
        try:
            r, w = [int(request.query.get(k, CONFIG[k])) for k in ("R", "W")]
            if min(r, w) < 1 or max(r, w) > CONFIG["N"] or len(key) > 512 or key in (".", ".."):
                raise ValueError("invalid quorum or key")
            if request.method == "GET":
                return web.json_response(await self.quorum(key, r))
            mutation = Mutation.model_validate_json(await request.read() or b"{}")
            if request.method == "PUT" and mutation.value is None:
                raise ValueError("PUT requires value")
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc))
        context = mutation.context
        if context is None:
            context = (await self.quorum(key, r))["context"]
        uid = uuid.uuid4().hex
        # Serialized clients can reuse an actor. Anonymous writes need distinct dots.
        clock = VectorClock(context).increment(mutation.writer or uid)
        record = Record(value=mutation.value if request.method == "PUT" else None,
                        clock=clock, stamp=time.time_ns(), uid=uid)
        entry = Entry(key=key, versions=[record])
        result = await self.quorum(key, w, entry, request.method)
        return web.json_response(dict(result, written=record.model_dump()))

    async def monitor(self):
        while True:
            start = time.monotonic()
            await asyncio.sleep(.05)
            self.lag = max(self.lag, (time.monotonic()-start-.05)*1000)

    async def lifecycle(self, service):
        timeout = aiohttp.ClientTimeout(total=CONFIG["rpc_seconds"])
        async with aiohttp.ClientSession(timeout=timeout, connector=aiohttp.TCPConnector(limit=512)) as session:
            self.session = session
            timer = asyncio.create_task(self.monitor())
            yield
            timer.cancel()
            await asyncio.gather(timer, return_exceptions=True)
            while self.tasks:
                await asyncio.gather(*list(self.tasks), return_exceptions=True)

    async def health(self, request):
        return web.json_response(dict(repairs=self.repairs, failures=self.failures,
                                      conflicts=self.conflicts, max_loop_lag_ms=self.lag))

    def app(self):
        service = web.Application()
        service.cleanup_ctx.append(self.lifecycle)
        service.router.add_get("/health", self.health)
        for method in ("PUT", "GET", "DELETE"):
            service.router.add_route(method, "/kv/{key}", self.handle)
        return service


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    web.run_app(Router().app(), host="127.0.0.1" if LOCAL else "0.0.0.0",
                port=8080, access_log=None)
