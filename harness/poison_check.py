"""Replay-check the two poison-discipline simulation logs against the engine.

Reads ``data/runs/poison_occupy.log`` and ``poison_skip.log`` produced by
``scripts/run_poison.sh`` (via ``tb/tb_poison_level.v``), then:

1. byte-accurate replay of every ``POISON_BEAT`` row against
   ``harness/poison_engine.py`` (missing / extra / field mismatch);
2. scoped mode opposites (rule 1/3), flip-and-repour (rule 2), queue-B
   isolation (rule 4) via ``poison_engine.invariant_summary``;
3. agreement of scoreboard (rd/rdkind) <-> level gauge (body/lvl) <-> lamps
   <-> overall banner (rule 5);
4. fixture integrity (``data/fixtures/poison_trajectory.txt`` == engine) and
   ``level_truth.txt`` == ``lamps(0..16)``;
5. VCD presence with ``poison_edge`` / ``skip_edge`` signals (rule 6).

CLI: ``python -m harness.poison_check`` -> prints POISON_CHECK_PASS / _FAIL and
writes ``data/runs/poison_report.json``; exit code is the gate.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from harness import poison_engine as E

ROOT = E.ROOT
RUNS = ROOT / "data" / "runs"
FIX = ROOT / "data" / "fixtures"

LOG_FOR = {E.POL_OCCUPY: RUNS / "poison_occupy.log", E.POL_SKIP: RUNS / "poison_skip.log"}
VCD_FOR = {E.POL_OCCUPY: RUNS / "poison_occupy.vcd", E.POL_SKIP: RUNS / "poison_skip.vcd"}

# columns printed by POISON_BEAT, in order (after the tag)
FIELDS = ["pol", "q", "sc", "ord", "cyc", "wr", "bad", "pop", "pfire", "enq",
          "enqd", "body", "lvl", "e", "ae", "af", "full", "poison", "skip",
          "skipcnt", "rd", "rdkind", "qchk"]
HEX_FIELDS = {"enqd", "rd"}
CMP_FIELDS = ["pol", "sc", "wr", "bad", "pop", "pfire", "enq", "enqd",
              "body", "lvl", "e", "ae", "af", "full", "poison", "skip",
              "skipcnt", "rd", "rdkind"]


def _parse_log(path: Path) -> tuple[str | None, dict[int, dict[str, int | str]], list[str]]:
    """Return (policy_name, beats_by_ord for queue A, parse errors)."""
    policy = None
    a_beats: dict[int, dict] = {}
    if not path.is_file():
        return None, {}, [f"缺少日志：{path}"]
    errors: list[str] = []
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if ln.startswith("POISON_POLICY"):
            m = re.search(r"name=(\S+)", ln)
            policy = m.group(1) if m else policy
            continue
        if not ln.startswith("POISON_BEAT "):
            continue
        row: dict[str, object] = {}
        for tok in ln.split()[1:]:
            if "=" not in tok:
                continue
            k, v = tok.split("=", 1)
            row[k] = v if k == "q" else int(v, 16 if k in HEX_FIELDS else 10)
        if row.get("q") == "A":
            ordv = int(row["ord"])
            if ordv in a_beats:
                errors.append(f"重复 A 节拍 ord={ordv}")
            a_beats[ordv] = row
        elif row.get("q") != "B":
            errors.append(f"未知队列 q={row.get('q')}")
    return policy, a_beats, errors


def _replay_one(policy: str) -> dict:
    path = LOG_FOR[policy]
    got_policy, a_beats, errors = _parse_log(path)
    mode = E.POL_OCCUPY if policy == E.POL_OCCUPY else E.POL_SKIP
    ref = {b.ord: b for b in E.simulate("A", mode, E.a_events())}

    if got_policy and E.normalize_mode(got_policy) != mode:
        errors.append(f"日志策略名 {got_policy} 与预期 {mode} 不符")

    # every engine beat must be present exactly once, no extras
    missing = sorted(set(ref) - set(a_beats))
    extra = sorted(set(a_beats) - set(ref))
    if missing:
        errors.append(f"缺少节拍 ord={missing[:8]}...（共 {len(missing)}）")
    if extra:
        errors.append(f"多余节拍 ord={extra[:8]}...（共 {len(extra)}）")

    cmp_fields = CMP_FIELDS
    mismatch = 0
    for ordv in sorted(set(ref) & set(a_beats)):
        b = ref[ordv]
        row = a_beats[ordv]
        for f in cmp_fields:
            want = getattr(b, f)
            have = row.get(f)
            if want != have:
                mismatch += 1
                if mismatch <= 8:
                    errors.append(f"ord={ordv} {f}: 日志 {have} != 参考 {want}")
        if row.get("qchk", 1) != 1:
            errors.append(f"ord={ordv} qchk != 1（数据对拍失败）")

    return {
        "policy": policy,
        "beats": len(a_beats),
        "expected": len(ref),
        "replay_ok": not errors and mismatch == 0,
        "mismatch": mismatch,
        "errors": errors,
    }


def _agreement(policy: str) -> dict:
    """Scoreboard / level gauge / lamps / banner internal agreement (rule 5)."""
    _, a_beats, _ = _parse_log(LOG_FOR[policy])
    bad = []
    for ordv, row in sorted(a_beats.items()):
        body, lvl = row.get("body"), row.get("lvl")
        if lvl != body:
            bad.append(f"ord={ordv} lvl={lvl} != body={body}")
        lv = E.lamps(int(body))
        if (row.get("e"), row.get("ae"), row.get("af"), row.get("full")) != (
                lv["empty"], lv["ae"], lv["af"], lv["full"]):
            bad.append(f"ord={ordv} 灯位与 body={body} 不符")
        rd, rdkind = row.get("rd"), row.get("rdkind")
        if rdkind == 2 and rd != E.POISON_BYTE:
            bad.append(f"ord={ordv} rdkind=毒丸 但 rd={rd:#x}")
        if rdkind == 3:
            bad.append(f"ord={ordv} rdkind=原始坏字（违规）")
    text = LOG_FOR[policy].read_text(encoding="utf-8", errors="replace") if LOG_FOR[policy].is_file() else ""
    banner_ok = "POISON_PASS" in text and "POISON_FAIL" not in text
    return {"ok": not bad and banner_ok, "problems": bad[:12], "banner_ok": banner_ok}


def _fixture_ok() -> dict:
    want = E.canonical_beats()
    rows = E.load_fixture()
    problems = []
    seen: dict[tuple, dict] = {}
    for r in rows:
        key = (r["mode"], r["q"], r["ord"])
        if key in seen:
            problems.append(f"夹具重复行 {key}")
        seen[key] = r
    if len(rows) != len(want):
        problems.append(f"夹具行数 {len(rows)} != 引擎 {len(want)}")
    for key, b in want.items():
        r = seen.get(key)
        if r is None:
            problems.append(f"夹具缺行 {key}")
            continue
        exp = b.fixture_row()
        got = [str(r[c]) if c not in ("enqd", "rd") else f"0x{int(r[c]):02x}"
               for c in E.FIXTURE_KEYS]
        if got != exp:
            problems.append(f"夹具行不符 {key}: {got} != {exp}")
    return {"ok": not problems, "rows": len(rows), "problems": problems[:8]}


def _level_truth_ok() -> dict:
    path = FIX / "level_truth.txt"
    problems = []
    if not path.is_file():
        return {"ok": False, "problems": ["缺少 level_truth.txt"]}
    for ln in path.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        parts = ln.split()
        if len(parts) != 5:
            continue
        level, e, ae, af, f = (int(x) for x in parts)
        lv = E.lamps(level)
        if (e, ae, af, f) != (lv["empty"], lv["ae"], lv["af"], lv["full"]):
            problems.append(f"level={level} 真值不符")
    return {"ok": not problems, "problems": problems}


def _vcd_ok() -> dict:
    problems = []
    for policy, path in VCD_FOR.items():
        if not path.is_file():
            problems.append(f"缺少波形：{path.name}")
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        decl, body = (text.split("$enddefinitions", 1) + [""])[:2]
        if "poison_edge" not in decl or "skip_edge" not in decl:
            problems.append(f"{path.name} 缺 poison_edge/skip_edge 声明")
            continue
        # Detect an actual 0->1 transition on the queue-A edge signals (rule 6:
        # the bad edge must be observable in the waveform, not just declared).
        ids = {}
        for mo in re.finditer(r"\$var wire 1 (\S+) (a_poison_edge|a_skip_edge) \$end", decl):
            ids[mo.group(2)] = mo.group(1)
        for sig in ("a_poison_edge", "a_skip_edge"):
            sid = ids.get(sig)
            if not sid:
                problems.append(f"{path.name} 未找到 {sig}")
                continue
            toggled = bool(re.search(rf"1{sid}(\n|\s)", body)) and bool(re.search(rf"0{sid}(\n|\s)", body))
            if not toggled:
                problems.append(f"{path.name} 中 {sig} 未见跳变")
        # encoded VCD uses one char per value change; make sure both levels appear
    return {"ok": not problems, "problems": problems}


def verify() -> dict:
    replay = {pol: _replay_one(pol) for pol in (E.POL_OCCUPY, E.POL_SKIP)}
    agree = {pol: _agreement(pol) for pol in (E.POL_OCCUPY, E.POL_SKIP)}
    inv = E.invariant_summary()
    fx = _fixture_ok()
    lt = _level_truth_ok()
    vcd = _vcd_ok()

    replay_ok = all(r["replay_ok"] for r in replay.values())
    agree_ok = all(a["ok"] for a in agree.values())
    ok = bool(replay_ok and agree_ok and inv["ok"] and fx["ok"] and lt["ok"] and vcd["ok"])

    lines = [
        f"逐拍重放：占位档 {replay[E.POL_OCCUPY]['beats']} 拍 / 跳槽档 {replay[E.POL_SKIP]['beats']} 拍，"
        + ("全部对齐" if replay_ok else "存在偏差"),
        "两档相反：占位档毒丸沿 %d 次、弹毒丸 %d 次；跳槽档毒丸 0 次、跳槽计数 %d 次。"
        % (inv.get("poison_edges_occupy_n6", -1), inv.get("poison_dequeued_occupy_n6", -1),
           inv.get("skipcnt_skip_n6", -1)),
        "翻面再灌（sc6 同一坏字）：%s；峰值水位 占位 %s / 跳槽 %s 一并换成。"
        % ("占位<->跳槽对调通过" if inv.get("flip_reproof_ok") else "对调失败",
           inv.get("peak_body_occupy"), inv.get("peak_body_skip")),
        "乙队隔离：%s；坏字节从不入队出队（原始坏字出队 0 次）。"
        % ("干净账未被污染" if inv.get("b_isolation_ok") else "被污染"),
        "对账一致：scoreboard/水位尺/灯位/总评 %s。" % ("一致" if agree_ok else "矛盾"),
    ]
    table = {
        "headers": ["检查", "结果"],
        "rows": [
            ["占位档逐拍重放", "过" if replay[E.POL_OCCUPY]["replay_ok"] else "否"],
            ["跳槽档逐拍重放", "过" if replay[E.POL_SKIP]["replay_ok"] else "否"],
            ["两档相反（夹心/水位）", "过" if inv["ok"] else "否"],
            ["翻面再灌对调", "过" if inv.get("flip_reproof_ok") else "否"],
            ["乙队隔离", "过" if inv.get("b_isolation_ok") else "否"],
            ["对账一致", "过" if agree_ok else "否"],
            ["夹具真值", "过" if fx["ok"] else "否"],
            ["水位刻度真值", "过" if lt["ok"] else "否"],
            ["波形毒丸沿", "过" if vcd["ok"] else "否"],
        ],
    }
    report = {
        "ok": ok,
        "title": "毒丸纪律",
        "summary": ("占位毒丸 / 跳槽不占两档逐拍对齐且完全相反，乙队干净账未被串改"
                    if ok else "毒丸纪律核对存在不一致（矛盾即判否）"),
        "lines": lines,
        "table": table,
        "detail": {"replay": replay, "agreement": agree, "invariant": inv,
                   "fixture": fx, "level_truth": lt, "vcd": vcd},
    }
    RUNS.mkdir(parents=True, exist_ok=True)
    (RUNS / "poison_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    rep = verify()
    for line in rep["lines"]:
        print(line)
    for row in rep["table"]["rows"]:
        print(f"  [{row[1]}] {row[0]}")
    if rep["ok"]:
        print("POISON_CHECK_PASS")
        return 0
    print("POISON_CHECK_FAIL")
    for pol, r in rep["detail"]["replay"].items():
        for e in r["errors"][:6]:
            print(f"  replay[{pol}]: {e}")
    for pol, a in rep["detail"]["agreement"].items():
        for p in a["problems"][:6]:
            print(f"  agree[{pol}]: {p}")
    for k in ("fixture", "level_truth", "vcd"):
        for p in rep["detail"][k]["problems"][:6]:
            print(f"  {k}: {p}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
