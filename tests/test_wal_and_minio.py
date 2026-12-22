import asyncio
import json
import pytest
from aiohttp.test_utils import TestServer
from src.common.models import Entry,Record
from src.storage_node.wal import WAL
from src.storage_node import mock, objects
from src.storage_node.storage_engine import Engine, BUCKET


def row(key):
    return Entry(key=key,versions=[Record(uid=key,value=key,stamp=1,clock={key:1})])


def test_wal_truncated_and_crc(tmp_path):
    file = tmp_path/"wal"
    wal = WAL(file)
    wal.append(row("a"))
    good = file.read_bytes()
    for bad in [b"partial",b"00000000 {}\n"]:
        file.write_bytes(good+bad)
        assert list(wal.recover())==[row("a")]
        assert file.read_bytes()==good
    file.write_bytes(b"bad\n"+good)
    with pytest.raises(RuntimeError):
        list(wal.recover())


def test_snapshot_replay_and_failure(tmp_path,monkeypatch):
    async def check():
        monkeypatch.setattr(mock,"ROOT",tmp_path/"mock")
        async with TestServer(mock.app()) as service:
            monkeypatch.setenv("S3_URL",str(service.make_url("/")).rstrip("/"))
            s3 = objects.client()
            engine = Engine("node",tmp_path,s3,dict(snapshot_keys=2,wal_entries=10))
            await asyncio.to_thread(engine.restore)
            await engine.write(row("z"))
            await engine.write(row("a"))
            await engine.job
            assert engine.wal.path.stat().st_size==0
            manifest = json.loads(await asyncio.to_thread(engine.get,engine.pointer))
            rows = json.loads(await asyncio.to_thread(engine.get,manifest["key"]))
            assert [r["key"] for r in rows]==["a","z"]
            await engine.write(row("b"))
            with monkeypatch.context() as m:
                def unavailable(**kwargs):
                    raise OSError("offline")
                m.setattr(s3,"put_object",unavailable)
                await engine.compact()
                assert engine.wal.path.stat().st_size>0
            restored = Engine("node",tmp_path,s3)
            await asyncio.to_thread(restored.restore)
            assert restored.table==engine.table
            (mock.ROOT/BUCKET/manifest["key"]).write_bytes(b"corrupt")
            with pytest.raises(RuntimeError,match="digest"):
                await asyncio.to_thread(Engine("node",tmp_path,s3).restore)
    asyncio.run(check())
