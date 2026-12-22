"""Local path-style S3 subset used by the lab."""
import asyncio
import os
import tempfile
from pathlib import Path
from aiohttp import web
from src.common.models import LOCAL

ROOT = Path(os.getenv("DATA", ".local/objects")).resolve()


def operation(method, name, body):
    target = (ROOT / name).resolve()
    if not target.is_relative_to(ROOT) or target == ROOT or ":" in name:
        raise web.HTTPForbidden()
    if method == "PUT":
        if "/" not in name.rstrip("/"):
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
            os.replace(f.name, target)
        return b""
    if target.is_dir() or name == "ready":
        return b""
    if not target.exists():
        raise web.HTTPNotFound(text="<Error><Code>NoSuchKey</Code></Error>")
    return target.read_bytes()


async def handle(request):
    body = await asyncio.to_thread(operation, request.method, request.match_info["name"],
                                   await request.read())
    return web.Response(body=body)


def app():
    service = web.Application(client_max_size=512*1024**2)
    service.router.add_get("/{name:.*}", handle)
    service.router.add_put("/{name:.*}", handle)
    return service


if __name__ == "__main__":
    web.run_app(app(), host="127.0.0.1" if LOCAL else "0.0.0.0", port=9000, access_log=None)

