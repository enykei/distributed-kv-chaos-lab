from enum import StrEnum


class Order(StrEnum):
    BEFORE = "BEFORE"
    AFTER = "AFTER"
    EQUAL = "EQUAL"
    CONCURRENT = "CONCURRENT"


class VectorClock(dict):
    def increment(self, actor):
        self[actor] = self.get(actor, 0) + 1
        return self

    def merge(self, other):
        for actor, tick in other.items():
            self[actor] = max(self.get(actor, 0), tick)
        return self

    def compare(self, other):
        differences = [self.get(k, 0) - other.get(k, 0) for k in self.keys() | other.keys()]
        less = any(d < 0 for d in differences)
        more = any(d > 0 for d in differences)
        if less and more:
            return Order.CONCURRENT
        return Order.BEFORE if less else Order.AFTER if more else Order.EQUAL
