from bisect import bisect_left
from hashlib import sha256


def digest(key):
    return sha256(key.encode()).digest()


class ConsistentHashRing:
    def __init__(self, nodes, vnodes=128):
        self.nodes = sorted(set(nodes))
        if not self.nodes or vnodes < 1:
            raise ValueError("empty ring")
        self.points = sorted((digest(f"{node}:{i}"), node)
                             for node in self.nodes for i in range(vnodes))

    def get_preference_list(self, key, N):
        if not 1 <= N <= len(self.nodes):
            raise ValueError("invalid replication factor")
        start = bisect_left(self.points, (digest(key),))
        owners = []
        for i in range(len(self.points)):
            node = self.points[(start + i) % len(self.points)][1]
            if node not in owners:
                owners.append(node)
                if len(owners) == N:
                    return owners
