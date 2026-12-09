"""Beat-accurate reference model for the poison occupy / skip disciplines.

Single source of truth for the write-side integrity trajectory that
``tb/tb_poison_level.v`` drives and that ``harness/poison_check.py`` checks
against the two simulation logs. Pure standard library.

Model (one row = one clock edge at which write/read strobes are sampled, plus
the stable post-edge observation). Two disciplines, chosen by ``pol``:

* ``poison_occupy`` (pol=0, default): a bad byte is replaced by the fixed
  ``POISON_BYTE`` and enqueued; it occupies one depth slot (body/level +1) and
  the raw bad byte itself never enters the queue.
* ``poison_skip``   (pol=1): a bad byte is dropped; it does not enqueue, body
  /level stay flat, and one observable skip-counter tick is recorded.

Both modes share the SAME stimulus (same ``wr``/``bad``/``pop`` drive and same
data); they diverge only on how a bad byte is handled. Clean bytes are queued
identically in both modes.

Per-beat gating follows the RTL exactly:
* ``accept = wr & ~full`` (we keep peak <= DEPTH-1 so ``full`` never blocks,
  hence clean enqueues are identical across modes);
* ``enq = accept & (bad ? ~pol : 1)``;
* ``pfire = pop & ~empty_before`` (read gating uses the pre-edge body; a pop on
  an empty queue is a harmless no-op, which is why skip-mode's extra trailing
  pop costs nothing and both modes converge after the same beat count).
"""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "data" / "fixtures" / "poison_trajectory.txt"
PARAMS = ROOT / "rtl" / "fifo_params.vh"

POISON_BYTE = 0xEE
BAD_BYTE = 0xBD

POL_OCCUPY = "poison_occupy"
POL_SKIP = "poison_skip"
POLICIES = (POL_OCCUPY, POL_SKIP)

_MODE_ALIASES = {
    "poison_occupy": POL_OCCUPY, "occupy": POL_OCCUPY, "0": POL_OCCUPY,
    "poison_skip": POL_SKIP, "skip": POL_SKIP, "1": POL_SKIP,
    "占位": POL_OCCUPY, "占位毒丸": POL_OCCUPY, "跳槽": POL_SKIP, "跳槽不占": POL_SKIP,
}


def normalize_mode(name: str | None) -> str | None:
    if not name:
        return None
    s = name.strip()
    return _MODE_ALIASES.get(s.lower()) or _MODE_ALIASES.get(s)


def _param(name: str, fallback: int) -> int:
    if PARAMS.is_file():
        m = re.search(rf"`define\s+{name}\s+(\d+)", PARAMS.read_text(encoding="utf-8"))
        if m:
            return int(m.group(1))
    return fallback


DEPTH = _param("FIFO_DEPTH", 16)
AF_LEVEL = _param("FIFO_AF_LEVEL", 12)
AE_LEVEL = _param("FIFO_AE_LEVEL", 4)


def lamps(level: int) -> dict[str, int]:
    """Same truth function as rtl/fifo_flags.v and data/fixtures/level_truth.txt."""
    return {
        "empty": int(level == 0),
        "ae": int(level <= AE_LEVEL),
        "af": int(level >= AF_LEVEL),
        "full": int(level == DEPTH),
    }


def pol_id(pol: str) -> int:
    return 1 if pol == POL_SKIP else 0


@dataclass(frozen=True)
class Beat:
    mode: str
    q: str
    sc: int
    ord: int
    pol: int
    wr: int
    bad: int
    pop: int
    pfire: int
    enq: int
    enqd: int
    body: int
    lvl: int
    e: int
    ae: int
    af: int
    full: int
    poison: int
    skip: int
    skipcnt: int
    rd: int
    rdkind: int

    @property
    def lamp_tuple(self) -> tuple[int, int, int, int]:
        return (self.e, self.ae, self.af, self.full)

    def fixture_row(self) -> list[str]:
        return [
            self.mode, self.q, str(self.sc), str(self.ord),
            str(self.pol), str(self.wr), str(self.bad), str(self.pop),
            str(self.pfire), str(self.enq), f"0x{self.enqd:02x}",
            str(self.body), str(self.lvl),
            str(self.e), str(self.ae), str(self.af), str(self.full),
            str(self.poison), str(self.skip), str(self.skipcnt),
            f"0x{self.rd:02x}", str(self.rdkind),
        ]


# sc6 flip-and-repour: same bad byte poured while the discipline is flipped
# beat-by-beat. Schedule is fixed (independent of the run's global mode), which
# is exactly rule 2: flip -> poison presence and level ±1 swap on the same byte.
FLIP_SC = 6
FLIP_POL: dict[int, int] = {70: 0, 71: 1, 72: 1, 73: 1, 74: 0, 75: 0}


# Queue A master trajectory. Event tuple: (sc, ord, wr, bad, pop, data).
# Peak body <= 5 (DEPTH-1) throughout; every scenario收尾回到 body 0; no
# simultaneous push+pop on one beat (enq and pfire never co-fire).
def a_events() -> list[tuple[int, int, int, int, int, int]]:
    ev: list[tuple[int, int, int, int, int, int]] = []

    # sc1 clean-only write3 + drain3 (baseline, identical in both modes)
    for k in range(3):
        ev.append((1, 1 + k, 1, 0, 0, 0x10 + k))
    for o in (4, 5, 6):
        ev.append((1, o, 0, 0, 1, 0x00))

    # sc2 from empty: bad -> clean -> pop -> pop
    ev.append((2, 10, 1, 1, 0, BAD_BYTE))
    ev.append((2, 11, 1, 0, 0, 0x20))
    ev.append((2, 12, 0, 0, 1, 0x00))
    ev.append((2, 13, 0, 0, 1, 0x00))

    # sc3 clean/bad/clean -> pop 3
    ev.append((3, 20, 1, 0, 0, 0x30))
    ev.append((3, 21, 1, 1, 0, BAD_BYTE))
    ev.append((3, 22, 1, 0, 0, 0x31))
    for o in (23, 24, 25):
        ev.append((3, o, 0, 0, 1, 0x00))

    # sc4 fill 4 clean (AE=4 boundary) -> bad -> pop 5
    for k in range(4):
        ev.append((4, 30 + k, 1, 0, 0, 0x40 + k))
    ev.append((4, 34, 1, 1, 0, BAD_BYTE))
    for k in range(5):
        ev.append((4, 35 + k, 0, 0, 1, 0x00))

    # sc5 two consecutive clean/bad/clean brackets (each drains to 0)
    for base, dat in ((50, (0x50, 0x51)), (56, (0x52, 0x53))):
        ev.append((5, base, 1, 0, 0, dat[0]))
        ev.append((5, base + 1, 1, 1, 0, BAD_BYTE))
        ev.append((5, base + 2, 1, 0, 0, dat[1]))
        for o in (base + 3, base + 4, base + 5):
            ev.append((5, o, 0, 0, 1, 0x00))

    # sc6 flip-and-repour on the SAME bad byte (schedule fixed, see FLIP_POL)
    ev.append((6, 70, 1, 1, 0, BAD_BYTE))   # pol=0 -> poison enqueued (body 1)
    ev.append((6, 71, 0, 0, 1, 0x00))       # pop poison
    ev.append((6, 72, 1, 1, 0, BAD_BYTE))   # pol=1 -> dropped (no poison, no body)
    ev.append((6, 73, 1, 1, 0, BAD_BYTE))   # pol=1 -> dropped again
    ev.append((6, 74, 1, 1, 0, BAD_BYTE))   # pol=0 -> poison enqueued (body 1)
    ev.append((6, 75, 0, 0, 1, 0x00))       # pop poison

    return ev


# Queue B own clean trajectory: prefill 8, hold, then clean tail 8->9->8->0.
def b_events() -> list[tuple[int, int, int, int, int, int]]:
    ev: list[tuple[int, int, int, int, int, int]] = []
    for k in range(8):
        ev.append((8, 100 + k, 1, 0, 0, 0xA0 + k))
    ev.append((9, 200, 1, 0, 0, 0xB1))
    ev.append((9, 201, 0, 0, 1, 0x00))
    for k in range(8):
        ev.append((9, 202 + k, 0, 0, 1, 0x00))
    return ev


def simulate(q: str, mode: str, events: Iterable[tuple[int, int, int, int, int, int]]) -> list[Beat]:
    """Replay one queue. ``mode`` is the global discipline; sc6 beats use the
    fixed per-beat flip schedule (FLIP_POL) so the same byte visibly swaps."""
    body = 0
    skipcnt = 0
    queue: list[int] = []
    beats: list[Beat] = []
    for sc, ord_id, wr, bad, pop, data in events:
        pol = FLIP_POL[ord_id] if sc == FLIP_SC else pol_id(mode)
        # Head-of-queue is visible *before* the edge (TB samples rd_pre); this is
        # independent of whether a pop fires (TB derives rdkind from rd_pre).
        vis = queue[0] if queue else None
        rd = vis if vis is not None else 0
        rdkind = 2 if vis == POISON_BYTE else (3 if vis == BAD_BYTE else (1 if vis is not None else 0))

        accept = wr & (0 if body >= DEPTH else 1)
        drop_bad = 1 if (bad and pol) else 0
        enq = accept & (0 if drop_bad else 1)
        enqd = 0
        if enq:
            enqd = POISON_BYTE if bad else data
            queue.append(enqd)
        pfire = pop & (0 if body == 0 else 1)
        if pfire:
            queue.pop(0)
        body = body + enq - pfire
        poison = 1 if (bad and not pol and accept and enq) else 0
        skip = 1 if (bad and pol and accept) else 0
        skipcnt += skip
        lp = lamps(body)
        beats.append(Beat(mode, q, sc, ord_id, pol, wr, bad, pop, pfire, enq, enqd,
                          body, body, lp["empty"], lp["ae"], lp["af"], lp["full"],
                          poison, skip, skipcnt, rd, rdkind))
    return beats


def b_hold_beats(mode: str) -> list[Beat]:
    """Queue B parallel-hold sample on every A beat: no events, body stays 8."""
    out: list[Beat] = []
    lp = lamps(8)
    for sc, ord_id, *_ in a_events():
        pol = FLIP_POL[ord_id] if sc == FLIP_SC else pol_id(mode)
        out.append(Beat(mode, "B", 90, 1000 + ord_id, pol, 0, 0, 0, 0, 0, 0,
                        8, 8, lp["empty"], lp["ae"], lp["af"], lp["full"],
                        0, 0, 0, 0x00, 0))
    return out


def canonical_beats() -> dict[tuple[str, str, int], Beat]:
    """All reference beats keyed by (mode, queue, ord)."""
    beats: dict[tuple[str, str, int], Beat] = {}
    for mode in POLICIES:
        for b in simulate("A", mode, a_events()):
            beats[(mode, "A", b.ord)] = b
        for b in simulate("B", mode, b_events()):
            beats[(mode, "B", b.ord)] = b
        for b in b_hold_beats(mode):
            beats[(mode, "B", b.ord)] = b
    return beats


FIXTURE_HEADER = [
    "# poison_trajectory.txt — 写侧坏字节两档处置（占位毒丸 / 跳槽不占）节拍真值",
    "# 由 harness/poison_engine.py 生成，harness/poison_check.py 逐行对账。",
    "# 列：mode q sc ord pol wr bad pop pfire enq enqd body lvl e ae af full poison skip skipcnt rd rdkind",
    "# mode 为整段缺省纪律；sc6 的 pol 逐拍翻面（同一坏字原地占位<->跳槽）。",
    "# enqd/rd 为字节（十六进制）；poison=占位毒丸沿，skip=跳槽丢弃沿，skipcnt=跳槽累计。",
]
FIXTURE_COLUMNS = ("mode q sc ord pol wr bad pop pfire enq enqd body lvl "
                   "e ae af full poison skip skipcnt rd rdkind")


def write_fixture(path: Path | None = None) -> Path:
    path = path or FIXTURE
    beats = canonical_beats()
    lines = list(FIXTURE_HEADER) + ["# " + FIXTURE_COLUMNS]
    for key in sorted(beats, key=lambda k: (k[0], k[1], k[2])):
        lines.append(" ".join(beats[key].fixture_row()))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _int(tok: str) -> int:
    return int(tok, 16) if tok.lower().startswith("0x") else int(tok)


FIXTURE_KEYS = ["mode", "q", "sc", "ord", "pol", "wr", "bad", "pop", "pfire", "enq",
                "enqd", "body", "lvl", "e", "ae", "af", "full",
                "poison", "skip", "skipcnt", "rd", "rdkind"]


def load_fixture(path: Path | None = None) -> list[dict[str, int | str]]:
    path = path or FIXTURE
    rows: list[dict[str, int | str]] = []
    if not path.is_file():
        return rows
    for ln in path.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        p = ln.split()
        if len(p) != len(FIXTURE_KEYS):
            continue
        row: dict[str, int | str] = {}
        for k, v in zip(FIXTURE_KEYS, p):
            row[k] = v if k in ("mode", "q") else _int(v)
        rows.append(row)
    return rows


def invariant_summary() -> dict[str, object]:
    """Engine-level invariants proving the two modes are scoped opposites.

    Rule 1 / 3 (same fixture, exact opposite) is checked on sc1..sc5, where the
    run's global discipline applies. Rule 2 (flip-and-repour) lives in sc6 with
    a fixed per-beat schedule, so sc6 is *identical* in both runs and is proven
    on its own. Skip mode also pops fewer times than occupy (dropped bad bytes
    never occupy), so the opposites are compared as totals/laws, never as a
    naive per-beat body difference.
    """
    beats = canonical_beats()
    a_occ = sorted((b for b in beats.values() if b.mode == POL_OCCUPY and b.q == "A"), key=lambda b: b.ord)
    a_skp = sorted((b for b in beats.values() if b.mode == POL_SKIP and b.q == "A"), key=lambda b: b.ord)
    a_all = a_occ + a_skp

    # Per-beat law: poison flag iff bad accepted at pol=0; skip flag iff bad at pol=1.
    law_ok = True
    for b in a_all:
        want_poison = 1 if (b.bad and b.pol == 0 and b.enq) else 0
        want_skip = 1 if (b.bad and b.pol == 1) else 0
        if b.poison != want_poison or b.skip != want_skip:
            law_ok = False
    raw_bad_dq = sum(1 for b in a_all if b.rdkind == 3)
    no_raw = raw_bad_dq == 0

    # sc1..5 mode-level opposites
    def scoped(run: list[Beat], lo: int, hi: int) -> list[Beat]:
        return [b for b in run if lo <= b.sc <= hi]

    n6_occ = scoped(a_occ, 1, 5)
    n6_skp = scoped(a_skp, 1, 5)
    poison_n6_occ = sum(b.poison for b in n6_occ)
    poison_n6_skp = sum(b.poison for b in n6_skp)
    skip_n6_occ = sum(b.skip for b in n6_occ)
    skip_n6_skp = sum(b.skip for b in n6_skp)
    bad_n6 = sum(1 for b in n6_occ if b.bad and b.enq)          # accepted bad in occupy
    dq_poison_occ = sum(1 for b in n6_occ if b.rdkind == 2)
    dq_poison_skp = sum(1 for b in n6_skp if b.rdkind == 2)
    final_body_occ = max((b.body for b in n6_occ), default=-1)
    final_body_skp = max((b.body for b in n6_skp), default=-1)
    final_skipcnt_occ = n6_occ[-1].skipcnt if n6_occ else -1
    final_skipcnt_skp = n6_skp[-1].skipcnt if n6_skp else -1

    scoped_ok = (
        bad_n6 > 0
        # poison is *visible* at the head beyond the exact enqueue beat, so the
        # dequeue-visibility count is >= edges; it must be zero in skip mode.
        and poison_n6_occ == bad_n6 and dq_poison_occ >= bad_n6
        and poison_n6_skp == 0 and dq_poison_skp == 0
        and skip_n6_occ == 0 and skip_n6_skp == bad_n6
        and final_body_occ > final_body_skp
        and final_skipcnt_occ == 0 and final_skipcnt_skp == bad_n6
    )

    # sc6 flip proof: 70 (pol0, poison, body+1), 71 pop→0, 72/73 (pol1, skip,
    # body flat), 74 (pol0, poison, body+1), 75 pop→0 — identical in both runs.
    flip_src = [b for b in a_occ if b.sc == FLIP_SC]
    flip_ok = bool(flip_src)
    f = {b.ord: b for b in flip_src}
    expect = {
        70: dict(pol=0, poison=1, skip=0, enq=1, body=1),
        71: dict(pol=1, poison=0, skip=0, enq=0, body=0),
        72: dict(pol=1, poison=0, skip=1, enq=0, body=0),
        73: dict(pol=1, poison=0, skip=1, enq=0, body=0),
        74: dict(pol=0, poison=1, skip=0, enq=1, body=1),
        75: dict(pol=0, poison=0, skip=0, enq=0, body=0),
    }
    for o, want in expect.items():
        b = f.get(o)
        if b is None or any(getattr(b, k) != v for k, v in want.items()):
            flip_ok = False
    # sc6 must be identical in the skip run too (fixed schedule); the absolute
    # skipcnt carries each run's sc1..5 accumulation, so compare everything except
    # the run-level `mode` label and `skipcnt` (the sc6 *delta* is checked below).
    f2 = {b.ord: b for b in (b for b in a_skp if b.sc == FLIP_SC)}
    for o in expect:
        if o not in f2 or dataclasses.replace(f[o], mode=f2[o].mode, skipcnt=f2[o].skipcnt) != f2[o]:
            flip_ok = False
    # sc6 contributes exactly 2 skips in either run (the 72/73 drops).
    for run in (a_occ, a_skp):
        pre = max((b.skipcnt for b in run if b.sc <= 5), default=0)
        tail = max((b.skipcnt for b in run if b.sc == FLIP_SC), default=0)
        if tail - pre != 2:
            flip_ok = False
            flip_ok = False

    # Queue B isolation: clean in both runs, never poison/skip/raw-bad.
    b_ok = True
    for b in beats.values():
        if b.q == "B":
            if b.poison or b.skip or b.rdkind in (2, 3) or b.skipcnt != 0:
                b_ok = False

    all_final_zero = (
        a_occ and a_skp and a_occ[-1].body == 0 and a_skp[-1].body == 0
    )

    ok = bool(law_ok and no_raw and scoped_ok and flip_ok and b_ok and all_final_zero)
    return {
        "ok": ok,
        "law_ok": law_ok, "no_raw_bad": no_raw,
        "bad_shared_n6": bad_n6,
        "poison_edges_occupy_n6": poison_n6_occ, "poison_edges_skip_n6": poison_n6_skp,
        "skip_edges_occupy_n6": skip_n6_occ, "skip_edges_skip_n6": skip_n6_skp,
        "poison_dequeued_occupy_n6": dq_poison_occ, "poison_dequeued_skip_n6": dq_poison_skp,
        "peak_body_occupy": final_body_occ, "peak_body_skip": final_body_skp,
        "skipcnt_occupy_n6": final_skipcnt_occ, "skipcnt_skip_n6": final_skipcnt_skp,
        "flip_reproof_ok": flip_ok,
        "b_isolation_ok": b_ok,
        "both_drain_zero": bool(all_final_zero),
    }


if __name__ == "__main__":
    import json
    import sys

    if "--write-fixture" in sys.argv:
        print(f"wrote {write_fixture()}")
    else:
        rep = invariant_summary()
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        raise SystemExit(0 if rep["ok"] else 1)
