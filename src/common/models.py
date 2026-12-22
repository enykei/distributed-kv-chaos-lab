import json
import os
from pathlib import Path
from pydantic import BaseModel, Field, PositiveInt, ConfigDict
from src.common.vector_clock import VectorClock

CONFIG = json.loads(Path("config/cluster_config.yaml").read_text())
NODES = [f"node-{i}" for i in range(1, 6)]
LOCAL = os.getenv("LAB_NATIVE") == "1"


class Mutation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str | None = None
    context: dict[str, PositiveInt] | None = None
    writer: str | None = Field(default=None, min_length=1, max_length=128)


class Record(BaseModel):
    value: str | None
    clock: dict[str, PositiveInt] = Field(min_length=1)
    stamp: PositiveInt
    uid: str


class Entry(BaseModel):
    key: str = Field(min_length=1, max_length=512)
    versions: list[Record] = Field(min_length=1)


def reconcile(records):
    unique = {r.uid: r for r in records}.values()
    return sorted((r for r in unique if not any(
        VectorClock(r.clock).compare(s.clock) == "BEFORE" for s in unique)),
        key=lambda r: (r.stamp, r.uid))


def response(records):
    context = VectorClock()
    for r in records:
        context.merge(r.clock)
    return dict(value=records[-1].value if records else None, context=context,
                siblings=[r.model_dump() for r in records], conflicts=max(0, len(records)-1))
