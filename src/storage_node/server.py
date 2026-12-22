import asyncio
import logging
import os
from pathlib import Path
from aiohttp import web
from pydantic import ValidationError
from src.common.models import Entry, LOCAL, NODES, response
from src.storage_node.objects import client
from src.storage_node.storage_engine import Engine


def app(engine):
    async def handle(request):
        key = request.match_info["key"]
        if request.method == "GET":
            records = engine.table.get(key, [])
        else:
            try:
                entry = Entry.model_validate_json(await request.read())
            except ValidationError as exc:
                raise web.HTTPBadRequest(text=str(exc))
            if key != entry.key or (request.method == "DELETE" and
                                    any(r.value is not None for r in entry.versions)):
                raise web.HTTPBadRequest()
            records = await engine.write(entry)
        return web.json_response(response(records))

    async def health(request):
        return web.json_response(dict(node=engine.node, keys=len(engine.table),
                                      conflicts=engine.conflicts, flush_ms=engine.flush_ms))

    async def start(service):
        await asyncio.to_thread(engine.restore)

    async def stop(service):
        if engine.job:
            await engine.job

    service = web.Application(client_max_size=8*1024**2)
    service.on_startup.append(start)
    service.on_cleanup.append(stop)
    service.router.add_get("/health", health)
    for method in ("GET", "PUT", "DELETE", "POST", "REPLICATE"):
        service.router.add_route(method, "/kv/{key}", handle)
    return service


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    node = os.environ["NODE"]
    storage = Engine(node, Path(os.getenv("DATA", f".local/{node}")), client())
    web.run_app(app(storage), host="127.0.0.1" if LOCAL else "0.0.0.0",
                port=9101+NODES.index(node) if LOCAL else 8080, access_log=None)
