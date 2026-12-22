import asyncio
import math
import random
import time
from urllib.parse import quote
import aiohttp
from aiohttp import web
from pydantic import BaseModel, ConfigDict, Field
from src.common.models import LOCAL, NODES


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    seed: int = 42
    base: float = Field(default=50, ge=1, le=5000)
    waves: list[tuple[float, float, float]] = []
    partition: tuple[str, float, float] | None = None
    exponential: tuple[float, float, float] | None = None
    ramp: tuple[float, float] | None = None
    pulse: tuple[float, float, float] | None = None
    jump: tuple[float, float] | None = None

    def at(self, t):
        arrival = self.base + sum(a*math.sin(2*math.pi*f*t+p) for a,f,p in self.waves)
        delay = loss = 0.
        blocked = None
        if self.partition:
            node, start, end = self.partition
            if start <= t < end:
                blocked = node
        if self.ramp:
            slope, start = self.ramp
            loss = min(1., max(0., slope*(t-start)))
        if self.exponential:
            d, k, start = self.exponential
            if t >= start:
                delay += d*math.exp(min(30, k*(t-start)))
        if self.pulse:
            height, period, width = self.pulse
            if period > 0 and t % period < width:
                delay += height
        if self.jump and t >= self.jump[1]:
            delay += self.jump[0]
        return dict(arrival=max(0, arrival), delay=min(5000, max(0, delay)),
                    loss=loss, blocked=blocked)


class Proxy:
    def __init__(self, targets=None):
        self.targets = targets or {node: f"http://127.0.0.1:{9101+i}" if LOCAL
                                   else f"http://{node}:8080" for i,node in enumerate(NODES)}
        self.reset(Schedule())

    def reset(self, schedule):
        self.start = time.monotonic()
        self.schedule = schedule
        self.random = random.Random(schedule.seed)
        self.state = schedule.at(0)

    async def poll(self):
        while True:
            elapsed = time.monotonic()-self.start
            tick = int(elapsed*10)
            self.state = self.schedule.at(tick/10)
            await asyncio.sleep((tick+1)/10-elapsed)

    async def lifecycle(self, app):
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=512),
                                         timeout=aiohttp.ClientTimeout(total=2)) as session:
            self.session = session
            task = asyncio.create_task(self.poll())
            yield
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def control(self, request):
        if request.method == "PUT":
            try:
                self.reset(Schedule.model_validate_json(await request.read()))
            except ValueError as exc:
                raise web.HTTPBadRequest(text=str(exc))
        return web.json_response(self.state)

    async def forward(self, request):
        node = request.match_info["node"]
        if node not in self.targets:
            raise web.HTTPNotFound()
        state = self.state
        if state["blocked"] == node:
            raise web.HTTPGatewayTimeout()
        if self.random.random() < state["loss"]:
            raise web.HTTPServiceUnavailable()
        if state["delay"]:
            await asyncio.sleep(state["delay"]/1000)
        key = request.match_info["key"]
        url = self.targets[node] + "/kv/" + quote(key, safe="")
        try:
            async with self.session.request(request.method, url, data=await request.read(),
                                            allow_redirects=False) as res:
                return web.Response(status=res.status, body=await res.read(),
                                    content_type=res.content_type)
        except (aiohttp.ClientError, asyncio.TimeoutError):
            raise web.HTTPBadGateway()

    def app(self):
        app = web.Application(client_max_size=8*1024**2)
        app.cleanup_ctx.append(self.lifecycle)
        app.router.add_get("/schedule", self.control)
        app.router.add_put("/schedule", self.control)
        app.router.add_route("*", "/{node}/kv/{key}", self.forward)
        return app


if __name__ == "__main__":
    web.run_app(Proxy().app(), host="127.0.0.1" if LOCAL else "0.0.0.0",
                port=8081, access_log=None)
