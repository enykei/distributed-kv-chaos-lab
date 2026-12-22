import asyncio
import hashlib
import json
import logging
import time
from botocore.exceptions import ClientError
from src.common.models import CONFIG, Entry, reconcile
from src.storage_node.objects import ensure
from src.storage_node.wal import WAL

BUCKET = "kv-snapshots"


class Engine:
    def __init__(self, node, folder, s3, config=CONFIG):
        folder.mkdir(exist_ok=True, parents=True)
        self.node, self.s3, self.config = node, s3, config
        self.wal = WAL(folder / "active.log")
        self.lock = asyncio.Lock()
        self.table, self.dirty = {}, set()
        self.entries = self.flush_ms = self.conflicts = 0
        self.job = None
        self.pointer = f"{node}/latest.json"

    def restore(self):
        ensure(self.s3, BUCKET)
        try:
            manifest = json.loads(self.get(self.pointer))
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in ("NoSuchKey", "404"):
                raise
        else:
            data = self.get(manifest["key"])
            if hashlib.sha256(data).hexdigest() != manifest["sha256"]:
                raise RuntimeError("snapshot digest mismatch")
            for row in json.loads(data):
                entry = Entry.model_validate(row)
                self.table[entry.key] = entry.versions
        for entry in self.wal.recover():
            self.apply(entry)
        logging.info("%s restored %d keys", self.node, len(self.table))

    def get(self, key):
        return self.s3.get_object(Bucket=BUCKET, Key=key)["Body"].read()

    def apply(self, entry):
        versions = reconcile(self.table.get(entry.key, []) + entry.versions)
        self.table[entry.key] = versions
        self.dirty.add(entry.key)
        self.entries += 1
        self.conflicts += int(len(versions) > 1)
        return versions

    async def write(self, entry):
        async with self.lock:
            current = self.table.get(entry.key, [])
            if reconcile(current + entry.versions) == current:
                return current
            start = time.perf_counter()
            await asyncio.to_thread(self.wal.append, entry)
            self.flush_ms += 1000 * (time.perf_counter() - start)
            result = self.apply(entry)
            if (len(self.dirty) >= self.config["snapshot_keys"] or
                    self.entries >= self.config["wal_entries"]) and (
                    self.job is None or self.job.done()):
                self.job = asyncio.create_task(self.compact())
            return result

    def snapshot(self):
        rows = [Entry(key=k, versions=self.table[k]).model_dump() for k in sorted(self.table)]
        body = json.dumps(rows, separators=(",", ":")).encode()
        digest = hashlib.sha256(body).hexdigest()
        key = f"{self.node}/{digest}.json"
        manifest = json.dumps(dict(key=key, sha256=digest, count=len(rows))).encode()
        for name, blob in [(key, body), (key+".manifest", manifest), (self.pointer, manifest)]:
            self.s3.put_object(Bucket=BUCKET, Key=name, Body=blob)
        self.wal.reset()

    async def compact(self):
        async with self.lock:
            try:
                await asyncio.to_thread(self.snapshot)
            except Exception:
                logging.exception("snapshot failed, retaining WAL")
                return
            self.entries = 0
            self.dirty.clear()
            logging.info("snapshot committed for %s", self.node)
