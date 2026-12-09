"""Multi-goal gate: wave sim pass AND synth latch-free AND scoreboard/lamps agree."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import List

from harness import level_table, synth_parse, wave_parse
from harness import poison_check, poison_policy

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "data" / "runs"


def _run(script: str) -> tuple[bool, str]:
    path = ROOT / "scripts" / script
    RUNS.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["sh", str(path)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    )
    text = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return proc.returncode == 0, text


def run_simulation() -> dict:
    ok, log = _run("run_sim.sh")
    lines = [ln for ln in log.splitlines() if ln.strip()][-14:]
    return {
        "title": "波形节选",
        "summary": "六组激励、水位刻度激励与毒丸两档均通过" if ok else "波形节选未通过",
        "lines": lines or ["（无输出）"],
        "table": {
            "headers": ["项", "结果"],
            "rows": [
                ["主激励", "通过" if "TB_PASS" in log else "失败"],
                ["水位刻度激励", "通过" if "MARKS_PASS" in log else "失败"],
                ["毒丸两档对账", "通过" if "POISON_CHECK_PASS" in log else "失败"],
                ["标记", wave_parse.sim_banner()],
            ],
        },
        "ok": ok,
        "log": log,
    }


def run_synth() -> dict:
    ok, log = _run("run_synth.sh")
    status = synth_parse.synth_status()
    # Prefer live log when just ran
    latch_hit = synth_parse.latch_hit(log) if log else status["latch_hit"]
    ok = ok and (not latch_hit) and ("SYNTH_PASS" in log) and ("SYNTH_POISON_PASS" in log)
    lines = [ln for ln in log.splitlines() if ln.strip()][-12:] or status["lines"]
    return {
        "title": "综合体检",
        "summary": "未发现锁存器痕迹（含毒丸仪器）" if ok else "综合体检未通过",
        "lines": lines or ["（无输出）"],
        "table": {
            "headers": ["项", "结果"],
            "rows": [
                ["综合脚本", "通过" if ok else "失败"],
                ["锁存器痕迹", "有" if latch_hit else "无"],
                ["毒丸仪器综合", "通过" if "SYNTH_POISON_PASS" in log else "失败"],
            ],
        },
        "ok": ok,
        "log": log,
    }


def scoreboard_view() -> dict:
    rows = wave_parse.scenario_rows()
    ok = all(r[2] == "过" for r in rows) if rows else False
    banner = wave_parse.sim_banner()
    return {
        "title": "读写对拍",
        "summary": "激励与期望队列对齐" if ok else "尚未通过对拍（请先跑波形节选）",
        "lines": [
            "对拍内容覆盖顺序灌排、交替读写、空读满写、中途复位、阈值灯位与同拍读写。",
            f"最近仿真标记：{banner}",
        ],
        "table": {"headers": ["序号", "用例", "状态"], "rows": rows},
        "ok": ok,
    }


def flags_view() -> dict:
    ok = level_table.marks_ok()
    return {
        "title": "满空灯位",
        "summary": "满/空/将满/将空与水位自洽" if ok else "灯位尚未由仿真确认",
        "lines": [
            "满灯：水位到顶时应亮，不能再写入。",
            "空灯：水位归零时应亮，不能再读出。",
            "将满/将空：按阈值点亮，主激励与刻度激励都会走一遍。",
        ],
        "table": {
            "headers": ["灯位", "含义"],
            "rows": [
                ["满", "不能再写入"],
                ["空", "不能再读出"],
                ["将满", "水位高于或等于阈值"],
                ["将空", "水位低于或等于阈值"],
            ],
        },
        "ok": ok,
    }


def level_view() -> dict:
    rows = level_table.truth_rows()
    ok = level_table.marks_ok() and bool(rows)
    return {
        "title": "水位刻度",
        "summary": f"对照表共 {len(rows)} 档水位" if rows else "缺少水位对照表",
        "lines": [
            "刻度从空到满逐档列出空灯、将空、将满、满灯的期望。",
            "跑完波形节选后，刻度激励会核对这些期望。",
        ],
        "table": {
            "headers": ["水位", "空", "将空", "将满", "满"],
            "rows": rows,
        },
        "ok": ok,
    }


def catalog_view() -> dict:
    rtl = sorted((ROOT / "rtl").glob("*.v"))
    hdr = sorted((ROOT / "rtl").glob("*.vh"))
    tb = sorted((ROOT / "tb").glob("*.v"))
    rows = (
        [[p.name, "器件"] for p in rtl]
        + [[p.name, "参数头"] for p in hdr]
        + [[p.name, "激励"] for p in tb]
    )
    return {
        "title": "器件一览",
        "summary": f"共 {len(rtl)} 个器件、{len(hdr)} 个参数头、{len(tb)} 套激励",
        "lines": [f"{name}（{kind}）" for name, kind in rows],
        "table": {"headers": ["文件", "类别"], "rows": rows},
        "ok": len(rtl) >= 4 and len(tb) >= 2,
    }


def contrast_view() -> dict:
    return {
        "title": "对照说明",
        "summary": "仿真过不等于综合过；两边都要绿才算多项总评完成",
        "lines": [
            "只跑波形、不跑综合：锁存器问题不会暴露。",
            "只跑综合、不跑波形：读写对拍与满空灯位无法核。",
            "多项总评要求：波形节选、综合体检、读写对拍、满空灯位同时通过。",
        ],
        "table": {
            "headers": ["只做一半", "后果"],
            "rows": [
                ["只仿真", "可能漏掉锁存器"],
                ["只综合", "可能漏掉功能对拍"],
                ["不看水位刻度", "阈值灯位可能漂"],
            ],
        },
        "ok": True,
    }


def poison_view() -> dict:
    """毒丸纪律 observation surface: run the checker and present its tables."""
    rep = poison_check.verify()
    active = poison_policy.active_policy()
    return {
        "title": "毒丸纪律",
        "summary": rep["summary"],
        "lines": rep["lines"] + [f"当前页面纪律：{active}"],
        "table": rep["table"],
        "tables": _poison_extra_tables(rep),
        "active_policy": active,
        "swap_ok": bool(rep["detail"]["invariant"].get("flip_reproof_ok")),
        "ok": rep["ok"],
        "report": "\n".join(rep["lines"]),
    }


def _poison_extra_tables(rep: dict) -> list[dict]:
    inv = rep["detail"]["invariant"]
    return [
        {
            "caption": "两档相反（sc1..sc5 同一坏字夹具）",
            "headers": ["指标", "占位毒丸", "跳槽不占"],
            "rows": [
                ["毒丸入队沿", str(inv["poison_edges_occupy_n6"]), str(inv["poison_edges_skip_n6"])],
                ["跳槽丢弃沿", str(inv["skip_edges_occupy_n6"]), str(inv["skip_edges_skip_n6"])],
                ["峰值水位", str(inv["peak_body_occupy"]), str(inv["peak_body_skip"])],
                ["跳槽计数", str(inv["skipcnt_occupy_n6"]), str(inv["skipcnt_skip_n6"])],
                ["原始坏字出队", "0" if inv["no_raw_bad"] else "违规", "0" if inv["no_raw_bad"] else "违规"],
            ],
        },
        {
            "caption": "翻面再灌（sc6 同一坏字原地翻面）",
            "headers": ["节拍", "纪律", "毒丸", "跳槽", "水位增减"],
            "rows": [
                ["70 坏字", "占位", "有", "无", "+1"],
                ["72/73 坏字", "跳槽", "无", "有", "+0"],
                ["74 坏字", "占位", "有", "无", "+1"],
            ],
        },
    ]


def poison_policy_view() -> dict:
    active = poison_policy.active_policy()
    return {
        "title": "毒丸纪律翻面",
        "summary": f"当前生效：{active}",
        "lines": [
            "占位毒丸：坏字节换毒丸入队，占一深度、水位 +1，对拍须见毒丸。",
            "跳槽不占：坏字节直接丢弃，水位 +0，对拍不得见毒丸或原始坏字，只计一次跳槽。",
            "翻面只改处置纪律，不改激励；两档在同一坏字夹具上完全相反。",
        ],
        "table": {
            "headers": ["纪律", "坏字处置", "水位", "对拍可见"],
            "rows": [
                ["poison_occupy 占位", "换毒丸入队", "+1", "只见毒丸"],
                ["poison_skip 跳槽", "丢弃不入队", "+0", "毒丸/坏字皆无"],
            ],
        },
        "active_policy": active,
        "ok": True,
    }


def set_active_policy(policy: str) -> dict:
    """Persist the flippable discipline, then report what was set."""
    got = poison_policy.set_active(policy)
    return {
        "title": "毒丸纪律翻面",
        "summary": f"已切换为 {got}",
        "lines": [f"写侧坏字节处置纪律已切换为 {got}。"],
        "table": {
            "headers": ["项", "值"],
            "rows": [["生效纪律", got], ["落点", "harness/policies/active"]],
        },
        "active_policy": got,
        "ok": True,
    }


def run_suite() -> dict:
    sim = run_simulation()
    syn = run_synth()
    board = scoreboard_view()
    flags = flags_view()
    levels = level_view()
    poison = poison_view()
    parts: List[str] = [
        f"波形节选：{'过' if sim['ok'] else '否'}",
        f"综合体检：{'过' if syn['ok'] else '否'}",
        f"读写对拍：{'过' if board['ok'] else '否'}",
        f"满空灯位：{'过' if flags['ok'] else '否'}",
        f"水位刻度：{'过' if levels['ok'] else '否'}",
        f"毒丸纪律：{'过' if poison['ok'] else '否'}",
    ]
    ok = bool(sim["ok"] and syn["ok"] and board["ok"] and flags["ok"]
              and levels["ok"] and poison["ok"])
    return {
        "title": "合取总评",
        "summary": "全部通过" if ok else "未全部通过",
        "lines": parts,
        "report": "多项总评报告\n" + "\n".join(parts) + ("\n总评：通过" if ok else "\n总评：未通过"),
        "table": {
            "headers": ["门禁", "结果"],
            "rows": [[a.split("：")[0], a.split("：")[1]] for a in parts],
        },
        "tables": poison["tables"],
        "active_policy": poison["active_policy"],
        "swap_ok": poison["swap_ok"],
        "ok": ok,
    }
