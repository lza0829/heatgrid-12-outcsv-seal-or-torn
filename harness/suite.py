# -*- coding: utf-8 -*-
"""热格观测合取：编译求解、误差对照、内存体检，只产出可展示字段。"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(os.environ.get("HEATGRID_ROOT", "/app"))
FIX = ROOT / "data" / "fixtures"
RUNS = ROOT / "data" / "runs"
SCRIPTS = ROOT / "scripts"
BUILD = ROOT / "build"


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _err_cap() -> float:
    raw = _read_text(FIX / "err_cap.txt").strip() or "0.001"
    return float(raw)


def _ensure_built() -> dict[str, Any]:
    normal = BUILD / "normal" / "heat_solve"
    asan = BUILD / "asan" / "heat_solve"
    if normal.exists() and asan.exists():
        return {"ok": True, "summary": "求解器已就绪", "lines": [str(normal), str(asan)]}
    script = SCRIPTS / "build_solver.sh"
    proc = subprocess.run(
        ["bash", str(script)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=600,
    )
    lines = [ln for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()][-12:]
    ok = proc.returncode == 0 and normal.exists() and asan.exists()
    return {
        "ok": ok,
        "summary": "编译完成" if ok else "编译未通过",
        "lines": lines or ["无编译输出"],
    }


def _parse_solve_stdout(text: str) -> dict[str, Any]:
    ok = None
    max_err = None
    cap = None
    summary = ""
    lines: list[str] = []
    seal_face = None
    out_seal = None
    seal_readable = None
    for ln in text.splitlines():
        if ln.startswith("OK="):
            ok = ln.split("=", 1)[1].strip() == "1"
        elif ln.startswith("MAX_ABS_ERR="):
            try:
                max_err = float(ln.split("=", 1)[1].strip())
            except ValueError:
                pass
        elif ln.startswith("ERR_CAP="):
            try:
                cap = float(ln.split("=", 1)[1].strip())
            except ValueError:
                pass
        elif ln.startswith("SUMMARY="):
            summary = ln.split("=", 1)[1].strip()
        elif ln.startswith("SEAL_FACE="):
            seal_face = ln.split("=", 1)[1].strip()
        elif ln.startswith("OUT_SEAL_READABLE="):
            seal_readable = ln.split("=", 1)[1].strip() == "1"
        elif ln.startswith("OUT_SEAL="):
            out_seal = ln.split("=", 1)[1].strip()
        elif ln.startswith("LINE="):
            lines.append(ln.split("=", 1)[1].strip())
    return {
        "ok": ok,
        "max_abs_err": max_err,
        "err_cap": cap,
        "summary": summary,
        "lines": lines,
        "seal_face": seal_face,
        "out_seal": out_seal,
        "seal_readable": seal_readable,
    }


def _seal_module():
    try:
        from harness import out_seal as osm  # type: ignore
    except ImportError:
        from . import out_seal as osm  # type: ignore
    return osm


def _seal_face() -> str:
    try:
        return _seal_module().get_face()
    except Exception:
        return "out_sealed"


def _half_state(face: str) -> dict[str, Any] | None:
    """跑一笔前段掐断样张，取与听边同档的“半截是否成品”判定，供截面/帽内页贴边。"""
    try:
        osm = _seal_module()
        if not (FIX / "out_cut_front" / "reference.csv").exists():
            osm._ensure_fixtures()  # 冷仓初次取数前补齐掐断夹具
        if not (FIX / "out_cut_front" / "reference.csv").exists():
            return None
        return osm.run_one("out_cut_front", face=face)
    except Exception:
        return None


def run_solve(bin_path: Path | None = None, fixture: str | None = None) -> dict[str, Any]:
    """推进并读截面。fixture 为空时读根基准；给夹具名（如 out_cut_front）时
    直接推进该夹具，用于让截面页当场展示“半截是否成品”的听边判定。"""
    RUNS.mkdir(parents=True, exist_ok=True)
    build = _ensure_built()
    if not build["ok"]:
        return {
            "title": "截面读数",
            "summary": "求解器未就绪，无法推进",
            "lines": build["lines"],
            "ok": False,
        }
    bin_path = bin_path or (BUILD / "normal" / "heat_solve")
    fdir = FIX if not fixture else FIX / fixture
    if fixture and not (fdir / "reference.csv").exists():
        try:
            _seal_module()._ensure_fixtures()
        except Exception:
            pass
    out_csv = RUNS / (f"{fixture or 'out'}.csv" if fixture else "out.csv")
    cap_raw = _read_text(fdir / "err_cap.txt").strip() or "0.001"
    cap = float(cap_raw)
    face = _seal_face()
    proc = subprocess.run(
        [
            str(bin_path),
            str(fdir / "grid_spec.txt"),
            str(fdir / "boundary.txt"),
            str(fdir / "sources.txt"),
            str(fdir / "reference.csv"),
            str(out_csv),
            str(cap),
            face,
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "HEATGRID_ROOT": str(ROOT)},
    )
    parsed = _parse_solve_stdout(proc.stdout)
    lines = list(parsed["lines"])
    if proc.stderr.strip():
        lines.extend([ln for ln in proc.stderr.splitlines() if ln.strip()][-6:])
    # 截面页的判定跟听边：完整封口表恒可读；半截表只在“前缀可读”档可当截面。
    readable = bool(parsed.get("seal_readable")) or parsed.get("out_seal") == "sealed"
    if parsed["ok"] is None:
        ok = proc.returncode == 0
    else:
        ok = bool(parsed["ok"]) and proc.returncode in (0, 1)
    ok = ok and readable
    summary = parsed["summary"] or ("推进完成" if ok else "推进失败")
    # 根基准截面页贴一笔前段掐断样张的同一判定，明示“半截是否成品”跟听边。
    half = None if fixture else _half_state(parsed.get("seal_face") or face)
    half_lines: list[str] = []
    if half is not None:
        verdict = "可读（前缀当截面）" if half["profile_readable"] else "非成品（半截不作合法截面）"
        half_lines.append(
            f"半截样张（前段掐断 {half.get('complete_rows', '?')}/{half.get('ny', '?')} 行）：{verdict}，"
            f"帽内灯={'亮' if half['cap_lamp'] else '灭'}，并表={'过' if half['merge_lamp'] else '灭'}"
        )
    if fixture:
        seal_note = (
            f"本页按 {fixture} 推进：封口={parsed.get('out_seal')}，"
            f"截面判定={'可读' if readable else '非成品'}，与帽内/并表同档"
        )
        half_lines.append(seal_note)
    return {
        "title": "截面读数",
        "summary": summary,
        "lines": (lines + half_lines)
        or [
            f"退出码 {proc.returncode}",
            f"输出表 {out_csv.name}" if out_csv.exists() else "未见输出表",
        ],
        "ok": ok,
        "max_abs_err": parsed.get("max_abs_err"),
        "err_cap": parsed.get("err_cap") or cap,
        # 半截不作成品时不给样点表，避免截面页拿半截样点充完成品。
        "table": _profile_table(out_csv) if readable else None,
        "seal_face": parsed.get("seal_face") or face,
        "out_seal": parsed.get("out_seal"),
        "seal_readable": readable,
        "fixture": fixture or "",
        "half": half,
    }


def _profile_table(csv_path: Path) -> dict[str, Any] | None:
    if not csv_path.exists():
        return None
    rows_raw = [ln.strip() for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not rows_raw:
        return None
    # Mid-row sample for display (not a raw dump of whole field)
    mid = rows_raw[len(rows_raw) // 2].split(",")
    sample = mid[:: max(1, len(mid) // 8)][:8]
    headers = [f"列{i + 1}" for i in range(len(sample))]
    pretty = [f"{float(x):.4f}" for x in sample]
    return {"headers": headers, "rows": [pretty]}


def catalog_view() -> dict[str, Any]:
    names = [ln.strip() for ln in _read_text(FIX / "scenario_names.txt").splitlines() if ln.strip()]
    spec = _read_text(FIX / "grid_spec.txt").strip().splitlines()
    lines = names or ["基准场景"]
    lines.extend(spec[:6])
    return {
        "title": "场次装载",
        "summary": "当前装载基准热斑场次与格网尺寸",
        "lines": lines,
        "ok": True,
        "table": {
            "headers": ["项", "值"],
            "rows": [[k, v] for ln in spec if " " in ln for k, v in [ln.split(None, 1)]],
        },
    }


def error_view() -> dict[str, Any]:
    result = run_solve()
    max_err = result.get("max_abs_err")
    cap = result.get("err_cap") or _err_cap()
    ok = bool(result.get("ok")) and max_err is not None and max_err <= float(cap)
    half = result.get("half") or {}
    half_ok = bool(half.get("cap_lamp")) if half else None
    lines = [
        f"最大绝对误差 {max_err if max_err is not None else '未知'}",
        f"误差帽 {cap}",
    ]
    if half:
        verdict = "可读" if half.get("profile_readable") else "非成品"
        # 帽内灯对半截的过灭与截面页同一判定，同一行明示，避免两页打架。
        lines.append(
            f"半截样张帽内灯={'亮' if half_ok else '灭'}（截面判定：{verdict}，同听边）"
        )
    lines.extend(result.get("lines") or [])
    return {
        "title": "帽内校核",
        "summary": "误差压在帽内" if ok else "误差超帽或求解未完成",
        "lines": lines[:12],
        "ok": ok,
        "cap_lamp": half_ok,
        "half": half,
    }


def boundary_view() -> dict[str, Any]:
    rows = []
    for ln in _read_text(FIX / "boundary.txt").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        parts = ln.split()
        if len(parts) >= 2:
            edge, mode = parts[0], parts[1]
            val = parts[2] if len(parts) > 2 else "—"
            edge_cn = {"west": "西", "east": "东", "south": "南", "north": "北"}.get(edge, edge)
            mode_cn = {"fixed": "定值", "insulate": "绝热"}.get(mode, mode)
            rows.append([edge_cn, mode_cn, val])
    return {
        "title": "边壁设定",
        "summary": "四边壁条件已装载",
        "lines": [f"{a}边 · {b} · {c}" for a, b, c in rows],
        "ok": len(rows) >= 4,
        "table": {"headers": ["边", "方式", "值"], "rows": rows},
    }


def sources_view() -> dict[str, Any]:
    rows = []
    for ln in _read_text(FIX / "sources.txt").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        parts = ln.split(None, 3)
        if len(parts) >= 3:
            name = parts[3] if len(parts) > 3 else "热源"
            rows.append([parts[0], parts[1], parts[2], name])
    return {
        "title": "热斑清单",
        "summary": f"已登记 {len(rows)} 处热斑" if rows else "无显式热斑",
        "lines": [f"({r[0]},{r[1]}) 功率 {r[2]} · {r[3]}" for r in rows] or ["本场次无点热斑"],
        "ok": True,
        "table": {"headers": ["列", "行", "功率", "名称"], "rows": rows} if rows else None,
    }


def asan_view() -> dict[str, Any]:
    build = _ensure_built()
    if not build["ok"]:
        return {
            "title": "访存巡检",
            "summary": "求解器未编译，无法巡检",
            "lines": build["lines"],
            "ok": False,
        }
    RUNS.mkdir(parents=True, exist_ok=True)
    log = RUNS / "asan.log"
    script = SCRIPTS / "run_asan.sh"
    proc = subprocess.run(
        ["bash", str(script)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    )
    blob = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if log.exists():
        blob += "\n" + log.read_text(encoding="utf-8", errors="replace")
    dirty = bool(
        re.search(
            r"ERROR: AddressSanitizer|heap-buffer-overflow|use-after-free|LeakSanitizer",
            blob,
            re.I,
        )
    )
    clean_mark = "ASAN_CLEAN=1" in (proc.stdout or "")
    ok = (not dirty) and (proc.returncode == 0 or clean_mark)
    lines = [ln for ln in blob.splitlines() if ln.strip()][-10:]
    if clean_mark:
        lines.append("内存体检标记：干净")
    return {
        "title": "访存巡检",
        "summary": "访存巡检通过" if ok else "访存巡检未通过",
        "lines": lines or ["无巡检输出"],
        "ok": ok,
    }


def dual_slot_view() -> dict[str, Any]:
    """邻签双槽：槽甲/槽乙各跑一圈，供对外不串互证。"""
    try:
        from harness import dual_slot as ds
    except ImportError:
        from . import dual_slot as ds  # type: ignore

    a = FIX / "slot_a_baseline"
    b = FIX / "slot_b_neighbor"
    if not a.exists() or not b.exists():
        return {
            "title": "邻签双槽",
            "summary": "双槽夹具未齐",
            "lines": [str(a), str(b)],
            "ok": False,
        }
    return ds.run_dual(a, b)


def out_seal_view() -> dict[str, Any]:
    """12-seal 输出截面封口听边（out_sealed | out_torn_ok）。

    复用 harness.out_seal 的同一套冷进程可验证逻辑：掐断两笔 + 完整封口对照。
    该视图的 ok 表示“截面判定与帽内灯、并表过灭严格同档且贴听边”；掐断
    并表灯本身在载荷 seal.batch_lamp 与 lines 中如实亮灭。
    """
    try:
        return _seal_module().out_seal_view()
    except Exception as e:  # 缺构建/夹具时给出可读失败页而非崩页
        return {
            "title": "封口听边",
            "summary": f"封口听边不可用：{e}",
            "lines": [str(e)],
            "ok": False,
        }


def set_seal_face_view(face: str) -> dict[str, Any]:
    try:
        return _seal_module().set_face_view(face)
    except Exception as e:
        return {
            "title": "封口听边",
            "summary": f"切换失败：{e}",
            "lines": [str(e)],
            "ok": False,
        }


def batch_fields_view() -> dict[str, Any]:
    script = SCRIPTS / "run_batch_fields.sh"
    target = FIX / "batch_two_good_one_bad"
    proc = subprocess.run(
        ["bash", str(script), str(target)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=600,
    )
    lines = [ln for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if ln.strip()][-14:]
    return {
        "title": "多场次批跑",
        "summary": "批跑已落摘要" if proc.returncode == 0 else "批跑未完成",
        "lines": lines or ["无批跑输出"],
        "ok": proc.returncode == 0,
    }


def suite_view() -> dict[str, Any]:
    grid = catalog_view()
    profile = run_solve()
    err = error_view()
    bc = boundary_view()
    src = sources_view()
    mem = asan_view()
    seal = out_seal_view()
    seal_ok = bool(seal.get("ok"))
    seal_payload = seal.get("seal") or {}
    seal_batch = bool(seal_payload.get("batch_lamp"))
    seal_face = seal_payload.get("face", "?")
    profile_readable = bool(profile.get("seal_readable"))
    half = profile.get("half") or {}
    # 帽内灯与通关并表过灭跟同一判定：半截样张在截面页/帽内页必须给出同一结论。
    if half:
        half_readable = bool(half.get("profile_readable"))
        half_cap = bool(half.get("cap_lamp"))
        half_merge = bool(half.get("merge_lamp"))
        profile_err_align = (half_readable == half_cap == half_merge)
    else:
        profile_err_align = bool(profile.get("ok")) == bool(err.get("ok"))
    checks = [
        ("场次装载", bool(grid.get("ok"))),
        ("截面读数", bool(profile.get("ok"))),
        ("帽内校核", bool(err.get("ok"))),
        ("边壁设定", bool(bc.get("ok"))),
        ("热斑清单", bool(src.get("ok"))),
        ("访存巡检", bool(mem.get("ok"))),
        ("封口听边", seal_ok),
        ("截面与帽内同判定", profile_err_align),
    ]
    ok = all(v for _, v in checks)
    lines = [f"{name} · {'过关' if v else '未过'}" for name, v in checks]
    # 听边专项事实贴进并表页：当前面、掐断并表灯与两笔掐断形态，确保并表页本身贴边。
    lines.append(
        f"封口听边={seal_face}；掐断并表灯={'亮' if seal_batch else '灭'}"
        "（随听边切换：可读面须前缀行真实过帽才亮，非法面半截不作成品即灭）"
    )
    lines.append(
        f"截面可读={'是' if profile_readable else '否'}，与帽内灯同判定"
        f"（{'一致' if profile_err_align else '不一致'}）"
    )
    for ln in (seal.get("lines") or []):
        if ln.startswith(("out_cut_front", "out_cut_back", "通关并表灯")):
            lines.append(f"[听边] {ln}")
    return {
        "title": "通关并表",
        "summary": "各步并表均过关" if ok else "并表未齐，尚有未过项",
        "lines": lines,
        "ok": ok,
        "table": {
            "headers": ["步骤", "结果"],
            "rows": [[n, "过关" if v else "未过"] for n, v in checks],
        },
        "report": (
            "误差压在帽内、访存巡检干净，边壁与热斑页与并表一致；"
            f"输出封口听边={seal_face}，前段/后段掐断两笔同形态且与听边互证，"
            "截面判定与帽内灯、并表过灭同档，"
            f"掐断并表灯{'亮' if seal_batch else '灭'}。"
            if ok
            else "帽内校核、访存巡检、边壁与热斑、封口听边须同时一致，缺一则并表未齐。"
        ),
        "seal": seal,
    }


def guide_view() -> dict[str, Any]:
    return {
        "title": "使用须知",
        "summary": "沿顶栏步骤从场次装载走到通关并表；页面只给结论、编号事实与表，不甩原始结构包。",
        "lines": [
            "场次装载确认尺寸与场次名",
            "截面读数看中行抽样",
            "帽内校核确认误差压在帽内",
            "边壁设定与热斑清单对照装载表",
            "封口听边确认半截表对外听哪边（截面判定与帽内/并表同档）",
            "访存巡检须干净",
            "通关并表须全部过关",
        ],
        "ok": True,
    }
