#!/usr/bin/env bash
# Sweep R99Q1 x R99Q2 for mdriver99 (malloc-lab). Run from malloc-lab/: ./tools/sweep_r99q12.sh
set -euo pipefail
cd "$(dirname "$0")/.."
QS=(0 16 32 48 64 96)
OUT="${1:-/tmp/sweep_q1q2.txt}"
echo -e "Q1\tQ2\tt5\tt6\ttotal\tperf" >"$OUT"
for q1 in "${QS[@]}"; do
  for q2 in "${QS[@]}"; do
    make -s mdriver99 R99DIV=0 R99Q=64 R99Q1="$q1" R99Q2="$q2"
    line=$(./mdriver99 -v 2>&1)
    t5=$(echo "$line" | awk '/^ 5 /{gsub(/%/,"",$3); print $3}')
    t6=$(echo "$line" | awk '/^ 6 /{gsub(/%/,"",$3); print $3}')
    tot=$(echo "$line" | awk '/^Total/{gsub(/%/,"",$2); print $2}')
    perf=$(echo "$line" | grep 'Perf index' | sed 's/.*= //;s#/100##')
    echo -e "$q1\t$q2\t$t5\t$t6\t$tot\t$perf" >>"$OUT"
  done
done
echo "Wrote $OUT — top by perf:"
sort -t$'\t' -k6 -rn "$OUT" | head -15
