import pytest
from src.common.hashing import ConsistentHashRing
from src.common.models import Record, reconcile, response, NODES
from src.common.vector_clock import VectorClock


def test_owners_and_remapping():
    old = ConsistentHashRing(NODES)
    new = ConsistentHashRing([*reversed(NODES),"six"])
    assert len(old.points)==640
    changed = 0
    for i in range(4000):
        owners = old.get_preference_list(str(i),3)
        assert len(set(owners))==3
        first = new.get_preference_list(str(i),1)[0]
        if first != owners[0]:
            assert first=="six"
            changed += 1
    assert 300 < changed < 1200
    with pytest.raises(ValueError):
        old.get_preference_list("key",6)


def test_clock_lattice():
    left = VectorClock().increment("a")
    right = VectorClock().increment("b")
    assert left.compare(right)=="CONCURRENT"
    joined = VectorClock(left).merge(right)
    assert left.compare(joined)=="BEFORE"
    assert joined.compare(right)=="AFTER"
    assert joined.compare({"b":1,"a":1})=="EQUAL"


def test_siblings_and_tombstone():
    a,b = [Record(value=id,uid=id,clock={id:1},stamp=10) for id in "ab"]
    result = response(reconcile([b,a,b]))
    assert result["value"]=="b" and result["conflicts"]==1
    deleted = Record(value=None,uid="c",clock={**result["context"],"c":1},stamp=8)
    assert reconcile([a,deleted,b])==[deleted]
