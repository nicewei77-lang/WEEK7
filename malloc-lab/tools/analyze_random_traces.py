#!/usr/bin/env python3
"""
Analyze malloc-lab traces for breakthrough diagnostics (random-bal, random2-bal).
- ADJ_SIZE matches mm.c: MAX(3*DSIZE, ALIGN(size+WSIZE)), DSIZE=8, WSIZE=4.
- Temporal: alloc_op vs free_op correlation, permutation null, partial r (size),
  lifetime by alloc quartile, LIFO/FIFO vs random-victim E[1/k].
"""
from __future__ import annotations

import math
import random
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


def r99_sc_round_up(asz: int, n: int) -> int:
    """
    Mirror mm_99to100.c r99_sc_round_up: doubling-range subdivisions, 8B-aligned step.
    """
    if asz <= 128:
        return asz
    if n <= 0:
        return asz
    msb = asz.bit_length() - 1
    base = 1 << msb
    step = base // n
    step &= ~7
    if step < 8:
        step = 8
    return ((asz + step - 1) // step) * step


def simulate_sc_internal_frag_at_peak(snapshot: list[int], n: int) -> tuple[int, int, float]:
    """
    At peak live set: sum adj_size, sum r99_sc_round_up(adj_size, n), return
    (sum_adj, sum_sc, avg_frag_ratio) where frag = (sum_sc - sum_adj) / sum_adj.
    """
    sum_adj = 0
    sum_sc = 0
    for s in snapshot:
        a = adj_size(s)
        sum_adj += a
        sum_sc += r99_sc_round_up(a, n)
    ratio = (sum_sc - sum_adj) / sum_adj if sum_adj else 0.0
    return sum_adj, sum_sc, ratio


def adj_size_histogram(snapshot: list[int], width: int = 64) -> Counter[int]:
    """Histogram of ADJ_SIZE values rounded down to width-aligned bins (for overview)."""
    c: Counter[int] = Counter()
    for s in snapshot:
        a = adj_size(s)
        c[(a // width) * width] += 1
    return c


def pearson_r(xs: list[float], ys: list[float]) -> float:
    """Pearson correlation; empty or constant → 0.0."""
    n = len(xs)
    if n < 2 or n != len(ys):
        return 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    denx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    deny = math.sqrt(sum((y - my) ** 2 for y in ys))
    if denx < 1e-30 or deny < 1e-30:
        return 0.0
    return num / (denx * deny)


def spearman_r(xs: list[float], ys: list[float]) -> float:
    """Spearman via rank-average ties, then Pearson on ranks."""

    def ranks(vals: list[float]) -> list[float]:
        indexed = sorted(enumerate(vals), key=lambda t: t[1])
        r = [0.0] * len(vals)
        i = 0
        while i < len(indexed):
            j = i
            while j + 1 < len(indexed) and indexed[j + 1][1] == indexed[i][1]:
                j += 1
            avg = (i + j) / 2.0 + 1.0  # 1-based mid rank
            for k in range(i, j + 1):
                r[indexed[k][0]] = avg
            i = j + 1
        return r

    return pearson_r(ranks(xs), ranks(ys))


def _extract_alloc_free_vectors(
    ops: list[tuple[str, int, int]],
) -> tuple[list[int], dict[int, int], dict[int, int], dict[int, int]]:
    """first_a_op, first_alloc map, free_op map, first payload size on first 'a'."""
    first_alloc: dict[int, int] = {}
    first_size: dict[int, int] = {}
    free_idx: dict[int, int] = {}
    for op_i, (op, idx, sz) in enumerate(ops):
        if op == "a":
            if idx not in first_alloc:
                first_alloc[idx] = op_i
                first_size[idx] = sz
        elif op == "f":
            free_idx[idx] = op_i
    return sorted(set(first_alloc) & set(free_idx)), first_alloc, free_idx, first_size


def permutation_correlation_pvalues(
    alloc_t: list[float],
    free_t: list[float],
    *,
    n_perm: int = 4000,
    seed: int = 1,
) -> tuple[float, float, float, float]:
    """
    Null: permute free times among blocks (marginals fixed, pairing broken).
    Two-sided p for |Pearson| and |Spearman| vs observed.
    Returns (p_pearson, p_spearman, obs_pearson, obs_spearman).
    """
    n = len(alloc_t)
    if n < 3:
        return 1.0, 1.0, 0.0, 0.0
    obs_p = pearson_r(alloc_t, free_t)
    obs_s = spearman_r(alloc_t, free_t)
    rng = random.Random(seed)
    cp = 0
    cs = 0
    for _ in range(n_perm):
        ft = list(free_t)
        rng.shuffle(ft)
        rp = pearson_r(alloc_t, ft)
        rs = spearman_r(alloc_t, ft)
        if abs(rp) >= abs(obs_p):
            cp += 1
        if abs(rs) >= abs(obs_s):
            cs += 1
    return (cp + 1) / (n_perm + 1), (cs + 1) / (n_perm + 1), obs_p, obs_s


def youngest_oldest_free_stats(
    ops: list[tuple[str, int, int]],
    first_alloc: dict[int, int],
) -> tuple[int, int, int, float, float]:
    """
    At each free: k = |live| before pop; under uniform random victim among live,
    P(youngest)=P(oldest)=1/k. Return (youngest_hits, oldest_hits, free_events,
    expected_hits_sum_1_over_k, mean_inv_k).
    """
    live_alloc_time: dict[int, int] = {}
    youngest_hits = 0
    oldest_hits = 0
    free_events = 0
    sum_inv_k = 0.0
    for _op_i, (op, idx, _sz) in enumerate(ops):
        if op == "a":
            live_alloc_time[idx] = first_alloc[idx]
        elif op == "f":
            free_events += 1
            k = len(live_alloc_time)
            if k > 0:
                sum_inv_k += 1.0 / k
                tvals = list(live_alloc_time.values())
                mn, mx = min(tvals), max(tvals)
                ta = live_alloc_time.get(idx, -1)
                if ta == mx:
                    youngest_hits += 1
                if ta == mn:
                    oldest_hits += 1
            live_alloc_time.pop(idx, None)
        elif op == "r":
            pass
    mean_inv = sum_inv_k / free_events if free_events else 0.0
    return youngest_hits, oldest_hits, free_events, sum_inv_k, mean_inv


def lifetime_by_alloc_quartile(alloc_t: list[float], life: list[float]) -> None:
    """Mean/median lifetime for quartiles of alloc_op_index (temporal cohorts)."""
    n = len(alloc_t)
    if n < 8:
        return
    order = sorted(range(n), key=lambda i: alloc_t[i])
    q = n // 4
    print("    lifetime by alloc_op quartile (later quartile = later first 'a'):")
    for qi in range(4):
        lo = qi * q
        hi = (qi + 1) * q if qi < 3 else n
        chunk = [life[order[j]] for j in range(lo, hi)]
        chunk.sort()
        med = chunk[len(chunk) // 2]
        mean = sum(chunk) / len(chunk)
        print(
            f"      Q{qi + 1}: n={len(chunk)} mean_life={mean:.1f} median_life={med:.0f} "
            f"(alloc_ix range ~{alloc_t[order[lo]]:.0f}–{alloc_t[order[hi - 1]]:.0f})"
        )


def partial_pearson_3(
    x: list[float], y: list[float], z: list[float]
) -> float:
    """Partial correlation of x,y controlling z: r_xy - r_xz*r_yz over sqrt(...)."""
    rxy = pearson_r(x, y)
    rxz = pearson_r(x, z)
    ryz = pearson_r(y, z)
    den = math.sqrt(max(0.0, 1.0 - rxz * rxz) * max(0.0, 1.0 - ryz * ryz))
    if den < 1e-30:
        return 0.0
    return (rxy - rxz * ryz) / den


def alloc_free_lifetime_stats(
    ops: list[tuple[str, int, int]],
    *,
    n_perm: int = 2000,
    perm_seed: int = 1,
) -> None:
    """
    Per id: first 'a' op index, 'f' op index, lifetime = free - alloc.
    LIFO/FIFO proxies vs random-victim baseline; permutation null for correlations.
    """
    ids, first_alloc, free_idx, first_size = _extract_alloc_free_vectors(ops)
    alloc_t = [float(first_alloc[i]) for i in ids]
    free_t = [float(free_idx[i]) for i in ids]
    life = [free_t[j] - alloc_t[j] for j in range(len(ids))]
    sizes = [float(first_size[i]) for i in ids]

    print("  --- alloc/free timing (per block id, first a → f) ---")
    print(f"    blocks with both a and f: {len(ids)}")
    if len(ids) >= 2:
        rp = pearson_r(alloc_t, free_t)
        rs = spearman_r(alloc_t, free_t)
        print(f"    Pearson r(alloc_op_index, free_op_index):  {rp:+.4f}")
        print(f"    Spearman r(alloc_op_index, free_op_index): {rs:+.4f}")
        print(f"    Pearson r(alloc_op_index, lifetime):       {pearson_r(alloc_t, life):+.4f}")
        print(f"    Spearman r(alloc_op_index, lifetime):      {spearman_r(alloc_t, life):+.4f}")
        pp, ps, _op, _os = permutation_correlation_pvalues(
            alloc_t, free_t, n_perm=n_perm, seed=perm_seed
        )
        print(
            f"    permutation null (shuffle free_op among ids, n={n_perm}): "
            f"p(|Pearson|)≈{pp:.4f}  p(|Spearman|)≈{ps:.4f}"
        )
        rpc = partial_pearson_3(alloc_t, free_t, sizes)
        rlc = partial_pearson_3(alloc_t, life, sizes)
        print(
            f"    partial Pearson alloc↔free controlling log1p(size): "
            f"{partial_pearson_3(alloc_t, free_t, [math.log1p(s) for s in sizes]):+.4f}"
        )
        print(f"    partial Pearson alloc↔free controlling size:        {rpc:+.4f}")
        print(f"    partial Pearson alloc↔lifetime controlling size:    {rlc:+.4f}")
        print(
            f"    lifetime stats (ops): min={min(life):.0f} max={max(life):.0f} "
            f"mean={sum(life)/len(life):.1f} median={sorted(life)[len(life)//2]:.0f}"
        )
        lifetime_by_alloc_quartile(alloc_t, life)

    y_hit, o_hit, free_events, exp_sum_inv, mean_inv_k = youngest_oldest_free_stats(
        ops, first_alloc
    )
    if free_events:
        print(
            f"    LIFO proxy: free is youngest live (by first_a): "
            f"{y_hit}/{free_events} = {100.0 * y_hit / free_events:.2f}%"
        )
        print(
            f"    FIFO proxy: free is oldest live (by first_a):  "
            f"{o_hit}/{free_events} = {100.0 * o_hit / free_events:.2f}%"
        )
        print(
            f"    random-victim baseline: E[hits] = sum(1/k) = {exp_sum_inv:.2f} "
            f"→ rate {100.0 * exp_sum_inv / free_events:.2f}% "
            f"(mean 1/k at each free = {mean_inv_k:.4f})"
        )
    print(
        "    (r ≈ +1 alloc↔free: late alloc tends late free; "
        "r(alloc, lifetime) < 0: young allocs die sooner → LIFO-ish)"
    )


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
    import argparse

    ap = argparse.ArgumentParser(description="Diagnose random-bal / random2-bal traces.")
    ap.add_argument(
        "--perm",
        type=int,
        default=2000,
        metavar="N",
        help="permutation iterations for alloc↔free correlation null (default: 2000)",
    )
    ap.add_argument(
        "--seed",
        type=int,
        default=1,
        help="RNG seed for permutation null (default: 1)",
    )
    args = ap.parse_args()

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

        # ADJ_SIZE at peak: top bins (64B-aligned keys, top 12 by count)
        hist64 = adj_size_histogram(snap, width=64)
        top = hist64.most_common(12)
        print(f"  ADJ_SIZE histogram (64B bins, top 12): {top}")

        # Theoretical internal fragmentation if only size-class rounding applied (no allocator)
        print("  size-class round-up at peak (theoretical internal frag vs raw ADJ_SIZE):")
        for n in (4, 8, 12, 16, 20, 24, 32):
            _sa, ssc, ratio = simulate_sc_internal_frag_at_peak(snap, n)
            extra = ssc - sum_adj
            print(f"    N={n:2d}: sum_sc={ssc:8d}  extra={extra:6d}B  (+{ratio * 100:.2f}% vs sum_adj)")

        alloc_free_lifetime_stats(ops, n_perm=args.perm, perm_seed=args.seed)
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
