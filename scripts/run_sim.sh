#!/bin/sh
set -e
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/data/runs"
mkdir -p "$OUT"
cd "$ROOT"

RTL="rtl/fifo_mem.v rtl/fifo_ptr.v rtl/fifo_flags.v rtl/sync_fifo.v"

iverilog -g2012 -I rtl -o "$OUT/tb_sync_fifo.vvp" \
  $RTL tb/tb_sync_fifo.v
vvp "$OUT/tb_sync_fifo.vvp" | tee "$OUT/sim.log"
grep -q "TB_PASS" "$OUT/sim.log"

iverilog -g2012 -I rtl -o "$OUT/tb_level_marks.vvp" \
  $RTL tb/tb_level_marks.v
vvp "$OUT/tb_level_marks.vvp" | tee "$OUT/marks.log"
grep -q "MARKS_PASS" "$OUT/marks.log"

# 毒丸纪律仪器：两档各跑一遍并逐拍对账（写侧完整性处置）。
sh "$ROOT/scripts/run_poison.sh" both > "$OUT/poison_trace.log" 2>&1
grep -q "POISON_CHECK_PASS" "$OUT/poison_trace.log"
grep -q "POISON_RUN_OK poison_occupy" "$OUT/poison_occupy.log"
grep -q "POISON_RUN_OK poison_skip" "$OUT/poison_skip.log"
grep "POISON_CHECK_PASS" "$OUT/poison_trace.log" | tee -a "$OUT/sim.log"

echo "SIM_SUITE_PASS" | tee -a "$OUT/sim.log"
