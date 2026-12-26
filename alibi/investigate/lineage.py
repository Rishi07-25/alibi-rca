"""Lineage graph: walk upstream from the symptom, measure downstream blast radius."""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field

_NORM = re.compile(r"[^a-z0-9]+")


def norm(name: str | None) -> str:
    return _NORM.sub("_", (name or "").lower()).strip("_")


@dataclass
class Lineage:
    up: dict[str, set[str]] = field(default_factory=dict)
    down: dict[str, set[str]] = field(default_factory=dict)
    evidence: dict[tuple[str, str], str] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)

    @classmethod
    def build(cls, edges: list[tuple[str, str, str]]) -> Lineage:
        g = cls()
        for u, d, eid in edges:
            nu, nd = norm(u), norm(d)
            if not nu or not nd or nu == nd:
                continue
            g.names.setdefault(nu, u)
            g.names.setdefault(nd, d)
            g.down.setdefault(nu, set()).add(nd)
            g.up.setdefault(nd, set()).add(nu)
            g.evidence[(nu, nd)] = eid
        return g

    @property
    def empty(self) -> bool:
        return not self.names

    def resolve(self, name: str | None) -> str | None:
        """Map a component name from any source onto a lineage node (exact, then prefix/containment)."""
        n = norm(name)
        if not n:
            return None
        if n in self.names:
            return n
        tails = [k for k, shown in self.names.items() if norm(shown.rsplit(".", 1)[-1]) == n]
        if len(tails) == 1:  # orders -> staging.orders
            return tails[0]
        candidates = [k for k in self.names if min(len(k), len(n)) >= 4 and (k in n or n in k)]
        if not candidates:
            return None
        return max(candidates, key=len)

    def upstream(self, node: str) -> list[tuple[str, int]]:
        """Nodes upstream of ``node`` with their distance, nearest first. The node itself is distance 0."""
        return self._walk(node, self.up)

    def downstream(self, node: str) -> list[tuple[str, int]]:
        return [(n, d) for n, d in self._walk(node, self.down) if d > 0]

    def _walk(self, node: str, adj: dict[str, set[str]]) -> list[tuple[str, int]]:
        if node not in self.names:
            return []
        seen = {node: 0}
        q: deque[str] = deque([node])
        while q:
            cur = q.popleft()
            for nxt in sorted(adj.get(cur, ())):
                if nxt not in seen:
                    seen[nxt] = seen[cur] + 1
                    q.append(nxt)
        return sorted(seen.items(), key=lambda kv: (kv[1], kv[0]))

    def path(self, upstream_node: str, node: str) -> list[str]:
        """Nodes on one shortest path from ``upstream_node`` down to ``node``, both included. Empty if none."""
        prev: dict[str, str] = {}
        q: deque[str] = deque([upstream_node])
        seen = {upstream_node}
        while q:
            cur = q.popleft()
            if cur == node:
                break
            for nxt in sorted(self.down.get(cur, ())):
                if nxt not in seen:
                    seen.add(nxt)
                    prev[nxt] = cur
                    q.append(nxt)
        if node not in seen:
            return []
        nodes = [node]
        while nodes[-1] != upstream_node:
            nodes.append(prev[nodes[-1]])
        return nodes[::-1]

    def path_evidence(self, upstream_node: str, node: str) -> list[str]:
        """Evidence IDs of edges on one shortest path from ``upstream_node`` down to ``node``."""
        nodes = self.path(upstream_node, node)
        return sorted({self.evidence[edge] for edge in zip(nodes, nodes[1:], strict=False)})

    def display(self, node: str | None) -> str | None:
        return self.names.get(node, node) if node else None
