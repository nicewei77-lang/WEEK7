#!/usr/bin/env python3
"""
Analyze malloc-lab traces for breakthrough diagnostics (random-bal, random2-bal).
- ADJ_SIZE matches mm.c: MAX(3*DSIZE, ALIGN(size+WSIZE)), DSIZE=8, WSIZE=4.
"""
from __future__ import annotations

import sys
from collections import Counter


def align8(x: int) -> int:
    return (x + 7) & ~7


def adj_size(s: int) -> int:
    return max(24, align8(s + 4))


def parse_trace(path: str) -> list[tuple[str, int, int]]:
    """Return list of (op, index, size) where size is only for a/r."""
    ops: list[tuple[str, int, int]] = []
    with open(path, encoding="ascii", errors="replace") as f:
        lines = f.readlines()
    body = lines[4:]
    for line in body:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        op = parts[0]
        if op == "a":
            ops.append(("a", int(parts[1]), int(parts[2])))
        elif op == "f":
            ops.append(("f", int(parts[1]), 0))
        elif op == "r":
            ops.append(("r", int(parts[1]), int(parts[2])))
        else:
            raise ValueError(line)
    return ops


def mod8_distribution_alloc_sizes(ops: list[tuple[str, int, int]]) -> Counter[int]:
    """All 'a' request sizes (initial alloc per id for random traces)."""
    c: Counter[int] = Counter()
    for op, _idx, sz in ops:
        if op == "a":
            c[sz % 8] += 1
    return c


def adj_effective_buckets(ops: list[tuple[str, int, int]]) -> tuple[int, int]:
    """
    Count how many allocs get 8B smaller block vs old ALIGN+DSIZE (header+footer).
    Old ≈ ALIGN(size) + 8; new = ADJ_SIZE(size).
    """
    saves8 = 0
    same = 0
    for op, _idx, sz in ops:
        if op != "a":
            continue
        old = align8(sz) + 8
        new = adj_size(sz)
        if new < old:
            saves8 += 1
        else:
            same += 1
    return saves8, same


def peak_live_payload_and_adj(ops: list[tuple[str, int, int]]):
    live: dict[int, int] = {}
    payload_sum = 0
    max_payload = 0
    snapshot: list[int] = []

    for op, idx, sz in ops:
        if op == "a":
            live[idx] = sz
            payload_sum += sz
        elif op == "f":
            payload_sum -= live.pop(idx)
        elif op == "r":
            old = live[idx]
            live[idx] = sz
            payload_sum += sz - old
        else:
            raise ValueError(op)

        if payload_sum > max_payload:
            max_payload = payload_sum
            snapshot = list(live.values())

    sum_adj = sum(adj_size(s) for s in snapshot)
    sum_payload = sum(snapshot)
    overhead_a = sum_adj - sum_payload
    return max_payload, snapshot, sum_adj, overhead_a


def main() -> int:
    traces = [
        ("random-bal.rep", 5),
        ("random2-bal.rep", 6),
    ]
    base = "traces/"
    for name, tid in traces:
        path = base + name
        ops = parse_trace(path)
        print(f"=== {name} (driver trace index {tid}) ===")
        dist = mod8_distribution_alloc_sizes(ops)
        print("alloc count by payload % 8:", dict(sorted(dist.items())))
        total_a = sum(dist.values())
        eff = {k: dist[k] for k in (1, 2, 3, 4)}
        print(
            "  fraction with footer-remove benefit (mod 8 in {1,2,3,4}):",
            sum(eff.values()) / total_a if total_a else 0,
        )
        s8, sm = adj_effective_buckets(ops)
        print(f"  allocs where ADJ_SIZE < ALIGN+DSIZE (8B saved): {s8} / {s8 + sm}")

        mp, snap, sum_adj, ovh = peak_live_payload_and_adj(ops)
        print(f"  peak live blocks: {len(snap)}")
        print(f"  max_payload (sim): {mp}")
        print(f"  sum(ADJ_SIZE) at peak: {sum_adj}")
        print(f"  overhead A = sum_adj - sum_payload: {ovh}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
