#!/bin/sh
set -e
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/data/runs"
mkdir -p "$OUT"
cd "$ROOT"

yosys -Q -p "
  read_verilog -I rtl rtl/fifo_mem.v rtl/fifo_ptr.v rtl/fifo_flags.v rtl/sync_fifo.v
  hierarchy -check -top sync_fifo
  proc; opt; fsm; opt; memory; opt
  check -assert
  stat
" 2>&1 | tee "$OUT/synth.log"

if grep -E "\\$_DLATCH|\\$dlatch" "$OUT/synth.log" >/dev/null 2>&1; then
  echo "SYNTH_FAIL latch_markers_present" | tee -a "$OUT/synth.log"
  exit 1
fi

# Positive latch wording without an explicit zero-latch excuse.
if grep -Ei "inferred latch|latches were inferred" "$OUT/synth.log" >/dev/null 2>&1; then
  echo "SYNTH_FAIL inferred_latch_wording" | tee -a "$OUT/synth.log"
  exit 1
fi

echo "SYNTH_PASS no_latch_markers" | tee -a "$OUT/synth.log"

# ---- 毒丸纪律仪器（poison_fifo）也必须无锁存器 ----
yosys -Q -p "
  read_verilog -I rtl rtl/fifo_mem.v rtl/fifo_ptr.v rtl/fifo_flags.v rtl/sync_fifo.v rtl/poison_guard.v rtl/poison_fifo.v
  hierarchy -check -top poison_fifo
  proc; opt; fsm; opt; memory; opt
  check -assert
  stat
" 2>&1 | tee "$OUT/synth_poison.log"

if grep -E "\\$_DLATCH|\\$dlatch" "$OUT/synth_poison.log" >/dev/null 2>&1; then
  echo "SYNTH_POISON_FAIL latch_markers_present" | tee -a "$OUT/synth_poison.log"
  exit 1
fi
if grep -Ei "inferred latch|latches were inferred" "$OUT/synth_poison.log" >/dev/null 2>&1; then
  echo "SYNTH_POISON_FAIL inferred_latch_wording" | tee -a "$OUT/synth_poison.log"
  exit 1
fi

echo "SYNTH_POISON_PASS no_latch_markers" | tee -a "$OUT/synth_poison.log"
