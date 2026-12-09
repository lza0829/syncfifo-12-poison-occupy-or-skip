#!/bin/sh
# 毒丸纪律：编译一次 TB，用 plusarg 在两档纪律下各跑一遍，再逐拍对账。
#   run_poison.sh [both|occupy|skip|active|all|check]   (缺省 both)
#   both/all 两者都跑并复核；occupy/skip 只跑一档；active 跑 active 标记档并复核。
set -e
ROOT="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/data/runs"
mkdir -p "$OUT"
cd "$ROOT"

RTL="rtl/fifo_mem.v rtl/fifo_ptr.v rtl/fifo_flags.v rtl/sync_fifo.v rtl/poison_guard.v rtl/poison_fifo.v"
VVP="$OUT/tb_poison.vvp"

compile() {
  iverilog -g2012 -I rtl -o "$VVP" $RTL tb/tb_poison_level.v
}

run_mode() {  # $1 = occ|skip 两档规范名
  case "$1" in
    occ|occupy|poison_occupy|0) name=poison_occupy ; pol=0 ;;
    skip|poison_skip|1)         name=poison_skip   ; pol=1 ;;
    *) echo "未知档：$1" >&2 ; exit 2 ;;
  esac
  vvp "$VVP" +POL="$name" +VCD="$OUT/$name.vcd" | tee "$OUT/$name.log"
  grep -q "POISON_PASS pol=$pol" "$OUT/$name.log"
  echo "POISON_RUN_OK $name" | tee -a "$OUT/$name.log"
}

check() {
  PYTHONPATH="$ROOT" python3 -m harness.poison_check
}

mode="${1:-both}"
case "$mode" in
  both|all)
    compile; run_mode occ; run_mode skip; check ;;
  occupy|occ|0|poison_occupy)
    compile; run_mode occ ;;
  skip|1|poison_skip)
    compile; run_mode skip ;;
  active)
    compile
    pol="$(PYTHONPATH="$ROOT" python3 -c 'from harness import poison_policy as P; print(P.active_policy())')"
    run_mode "$pol"
    check ;;
  check)
    check ;;
  *)
    echo "用法：run_poison.sh [both|occupy|skip|active|all|check]" >&2 ; exit 2 ;;
esac
