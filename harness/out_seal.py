# -*- coding: utf-8 -*-
"""输出截面表封口听边（policy pair 12-seal：out_sealed | out_torn_ok）。

本模块是“半截表对外听哪边”的唯一裁决入口，只用标准库，可被系统 python3
直接以冷进程方式调用（验证持久化与冷启贴边）。

两档语义（同一掐断夹具、同一判定标准，前后段掐断不翻口）：

* ``out_sealed``（半截不算成品）：未封口表不得当合法截面；截面页不得拿半截
  样点充完成品；帽内灯与通关并表灯随之熄灭，场次按失败态收口（不落半截表）。
* ``out_torn_ok``（前缀可当截面）：已写出的完整前缀行作为可读截面，参与帽内
  与并表；不得只因未封口就空读，帽内灯按前缀行的真实误差裁定。

完整封口表（根基准 / cold_west / alt_dual_spot / 双槽）在两档下都走原读口规矩，
必须始终绿色；本模块只写 ``data/runs/`` 下的裁决产物与 ``data/runs/out_seal.txt``，
绝不改写邻签槽的边壁表与截面。

听边选择优先级：显式参数 > 环境变量（HEATGRID_OUT_SEAL 等）>
``data/runs/out_seal.txt`` 持久状态 > 默认 ``out_sealed``。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(os.environ.get("HEATGRID_ROOT") or Path(__file__).resolve().parents[1])
FIX = ROOT / "data" / "fixtures"
RUNS = ROOT / "data" / "runs"
NORMAL_BIN = ROOT / "build" / "normal" / "heat_solve"
ASAN_BIN = ROOT / "build" / "asan" / "heat_solve"
MATRIX_SCRIPT = ROOT / "scripts" / "run_asan_matrix.sh"
DUAL_SCRIPT = ROOT / "scripts" / "run_dual_slot.sh"
ASAN_SCRIPT = ROOT / "scripts" / "run_asan.sh"

FACE_SEALED = "out_sealed"
FACE_TORN = "out_torn_ok"
FACES = (FACE_SEALED, FACE_TORN)
DEFAULT_FACE = FACE_SEALED

# 掐断两笔：前段掐断（靠前行）/ 后段掐断（靠后行），同一原则适用。
CUT_FIXTURES = ("out_cut_front", "out_cut_back")
# 完整封口对照：两档下都必须绿。
CONTROL_FIXTURES = ("", "cold_west", "alt_dual_spot", "slot_a_baseline", "slot_b_neighbor")

STATE_FILE = RUNS / "out_seal.txt"

_ENV_VARS = (
    "HEATGRID_OUT_SEAL",
    "HEATGRID_SEAL_FACE",
    "HEATGRID_OUT_POLICY",
    "HEATGRID_SEAL",
    "OUT_SEAL",
    "SEAL_FACE",
)

_ALIASES: dict[str, str] = {
    "out_sealed": FACE_SEALED, "sealed": FACE_SEALED, "sealed_only": FACE_SEALED,
    "seal": FACE_SEALED, "strict": FACE_SEALED, "closed": FACE_SEALED,
    "illegal": FACE_SEALED, "no_torn": FACE_SEALED, "no-torn": FACE_SEALED,
    "reject_torn": FACE_SEALED, "半截非法": FACE_SEALED, "非法": FACE_SEALED,
    "不算成品": FACE_SEALED, "未封口": FACE_SEALED, "不可读": FACE_SEALED, "0": FACE_SEALED,
    "out_torn_ok": FACE_TORN, "torn_ok": FACE_TORN, "torn-ok": FACE_TORN,
    "torn": FACE_TORN, "torn_read": FACE_TORN, "prefix": FACE_TORN,
    "prefix_ok": FACE_TORN, "readable": FACE_TORN, "read_torn": FACE_TORN,
    "可读": FACE_TORN, "前缀可读": FACE_TORN, "前缀": FACE_TORN,
    "半截可读": FACE_TORN, "可当截面": FACE_TORN, "1": FACE_TORN,
}

# --------------------------------------------------------------------------- #
# 听边状态（唯一真相来源）
# --------------------------------------------------------------------------- #


def normalize_face(raw: str | None) -> str | None:
    if raw is None:
        return None
    token = str(raw).strip()
    if not token:
        return None
    if token in FACES:
        return token
    return _ALIASES.get(token) or _ALIASES.get(token.lower())


def read_state_file() -> str:
    try:
        for line in STATE_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                return line
    except OSError:
        pass
    return ""


def get_face() -> str:
    """冷进程每次现读：环境变量 > 持久状态文件 > 保守默认 out_sealed。"""
    for name in _ENV_VARS:
        val = os.environ.get(name)
        if val:
            face = normalize_face(val)
            if face:
                return face
    return normalize_face(read_state_file()) or DEFAULT_FACE


def set_face(face: str) -> str:
    slug = normalize_face(face)
    if slug is None:
        raise ValueError(f"未知封口听边：{face!r}；可选 {', '.join(FACES)} 或其别名")
    RUNS.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_name(STATE_FILE.name + ".tmp")
    tmp.write_text(slug + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, STATE_FILE)
    return slug


# --------------------------------------------------------------------------- #
# 输出表独立探针（不依赖求解器自报）
# --------------------------------------------------------------------------- #


def probe_csv(path: Path, nx: int, ny: int) -> dict[str, Any]:
    """按格网尺寸独立判定封口态：行数/列数/末换行/可数值。"""
    out: dict[str, Any] = {
        "exists": path.exists(),
        "sealed": False,
        "torn": False,
        "complete_rows": 0,
        "total_rows": 0,
        "trailing_newline": False,
        "size": 0,
    }
    if not path.exists():
        return out
    raw = path.read_bytes()
    out["size"] = len(raw)
    out["trailing_newline"] = bool(raw) and raw.endswith(b"\n")
    text = raw.decode("utf-8", errors="replace")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    shape_ok = True
    for line in lines:
        t = line.strip()
        if not t or t.startswith("#"):
            continue
        out["total_rows"] += 1
        cells = [c.strip() for c in t.split(",")]
        numeric = True
        for c in cells:
            try:
                float(c)
            except ValueError:
                numeric = False
                break
        if numeric and len(cells) == nx:
            out["complete_rows"] += 1
        else:
            shape_ok = False
    out["sealed"] = (
        out["total_rows"] == ny
        and shape_ok
        and out["trailing_newline"]
        and out["complete_rows"] == ny
    )
    out["torn"] = out["exists"] and not out["sealed"]
    return out


# --------------------------------------------------------------------------- #
# 求解器标记解析
# --------------------------------------------------------------------------- #


def _parse_stdout(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok_marker": None,
        "max_abs_err": None,
        "err_cap": None,
        "summary": "",
        "seal_face": None,
        "seal_face_source": None,
        "seal_mode": None,
        "out_seal": None,
        "complete_rows": None,
        "total_rows": None,
        "truncated": None,
        "readable": None,
        "lines": [],
    }
    for ln in text.splitlines():
        if ln.startswith("OK="):
            out["ok_marker"] = ln.split("=", 1)[1].strip() == "1"
        elif ln.startswith("MAX_ABS_ERR="):
            try:
                out["max_abs_err"] = float(ln.split("=", 1)[1].strip())
            except ValueError:
                pass
        elif ln.startswith("ERR_CAP="):
            try:
                out["err_cap"] = float(ln.split("=", 1)[1].strip())
            except ValueError:
                pass
        elif ln.startswith("SUMMARY="):
            out["summary"] = ln.split("=", 1)[1].strip()
        elif ln.startswith("SEAL_FACE_SOURCE="):
            out["seal_face_source"] = ln.split("=", 1)[1].strip()
        elif ln.startswith("SEAL_FACE="):
            out["seal_face"] = ln.split("=", 1)[1].strip()
        elif ln.startswith("SEAL_MODE="):
            out["seal_mode"] = ln.split("=", 1)[1].strip()
        elif ln.startswith("OUT_SEAL_COMPLETE_ROWS="):
            try:
                out["complete_rows"] = int(ln.split("=", 1)[1].strip())
            except ValueError:
                pass
        elif ln.startswith("OUT_SEAL_TOTAL_ROWS="):
            try:
                out["total_rows"] = int(ln.split("=", 1)[1].strip())
            except ValueError:
                pass
        elif ln.startswith("OUT_SEAL_READABLE="):
            out["readable"] = ln.split("=", 1)[1].strip() == "1"
        elif ln.startswith("OUT_TRUNCATED="):
            out["truncated"] = ln.split("=", 1)[1].strip() == "1"
        elif ln.startswith("OUT_SEAL="):
            out["out_seal"] = ln.split("=", 1)[1].strip()
        elif ln.startswith("LINE="):
            out["lines"].append(ln.split("=", 1)[1].strip())
    return out


def _parse_grid(path: Path) -> dict[str, float]:
    spec: dict[str, float] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] in {"nx", "ny", "dx", "dy", "alpha", "dt", "steps"}:
            spec[parts[0]] = float(parts[1])
    return spec


# --------------------------------------------------------------------------- #
# 单场裁决（五盏互证灯：可读/帽内/并表/场次态/听边一致）
# --------------------------------------------------------------------------- #


def fixture_dir(name: str) -> Path:
    return FIX if name == "" else FIX / name


def run_one(
    name: str,
    face: str | None = None,
    bin_path: Path | str | None = None,
    out_dir: Path | str = RUNS / "out_seal",
    pass_face_arg: bool = True,
    pass_env: bool = True,
) -> dict[str, Any]:
    fdir = fixture_dir(name)
    label = name or "base"
    resolved_face = normalize_face(face) or get_face()
    binp = Path(bin_path) if bin_path else NORMAL_BIN
    spec = _parse_grid(fdir / "grid_spec.txt")
    nx, ny = int(spec["nx"]), int(spec["ny"])
    cap_raw = (fdir / "err_cap.txt").read_text(encoding="utf-8").strip() if (
        fdir / "err_cap.txt").exists() else "0.001"
    cap = float(cap_raw or "0.001")
    ref_path = fdir / "reference.csv"
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_csv = out_dir / f"{label}.csv"
    if out_csv.exists():
        out_csv.unlink()  # 终场有无由本次运行决定，不吃旧表

    state: dict[str, Any] = {
        "name": label,
        "fixture": str(fdir.relative_to(ROOT)),
        "face": resolved_face,
        "nx": nx,
        "ny": ny,
        "cap": cap,
        "returncode": None,
        "markers": {},
        "ok_marker": None,
        "max_abs_err": None,
        "out_seal": None,
        "complete_rows": None,
        "truncated": False,
        "profile_readable": False,   # 截面页判定：半截能否当合法截面
        "cap_lamp": False,           # 帽内灯：只在可读且真实过帽时亮
        "merge_lamp": False,         # 通关并表过灭：跟随同一判定
        "run_success": False,
        "failure_state": True,
        "cross_page_consistent": False,
        "file_probe": {},
        "matches_face": False,
        "detail": "",
        "stderr_tail": "",
    }

    if not binp.exists():
        state["detail"] = f"求解器不存在：{binp}（先跑 scripts/build_solver.sh）"
        return state
    if not ref_path.exists():
        state["detail"] = f"缺少 reference.csv：{ref_path}"
        return state

    env = os.environ.copy()
    env["HEATGRID_ROOT"] = str(ROOT)
    if pass_env:
        env["HEATGRID_OUT_SEAL"] = resolved_face
    cmd = [
        str(binp),
        str(fdir / "grid_spec.txt"),
        str(fdir / "boundary.txt"),
        str(fdir / "sources.txt"),
        str(ref_path),
        str(out_csv),
        cap_raw,
    ]
    if pass_face_arg:
        cmd.append(resolved_face)
    try:
        proc = subprocess.run(
            cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=240, env=env
        )
    except subprocess.TimeoutExpired:
        state["detail"] = "求解超时"
        return state

    parsed = _parse_stdout(proc.stdout)
    state["returncode"] = proc.returncode
    state["ok_marker"] = parsed["ok_marker"]
    state["max_abs_err"] = parsed["max_abs_err"]
    state["out_seal"] = parsed["out_seal"]
    state["complete_rows"] = parsed["complete_rows"]
    state["truncated"] = bool(parsed["truncated"])
    state["markers"] = {
        k: parsed[k]
        for k in ("seal_face", "seal_face_source", "seal_mode", "out_seal",
                  "complete_rows", "total_rows", "truncated", "readable", "summary")
    }
    if proc.stderr.strip():
        state["stderr_tail"] = "\n".join(proc.stderr.splitlines()[-6:])

    # 独立文件名探针，用于核对“截面页展示的半截到底封没封口”。
    file_probe = probe_csv(out_csv, nx, ny)
    state["file_probe"] = file_probe
    state["profile_readable"] = bool(
        parsed["out_seal"] == "sealed" or (parsed["readable"] is True)
    )
    state["cap_lamp"] = bool(
        state["profile_readable"]
        and parsed["ok_marker"] is True
        and parsed["max_abs_err"] is not None
        and parsed["max_abs_err"] <= cap
    )
    # 并表过灭取与帽内灯、截面判定同一档的合取——不许一处说可读另一处灭灯。
    state["merge_lamp"] = bool(state["profile_readable"] and state["cap_lamp"])
    state["run_success"] = bool(
        proc.returncode == 0 and state["merge_lamp"] and state["profile_readable"]
    )
    state["failure_state"] = bool(proc.returncode != 0 or parsed["ok_marker"] is False)
    state["cross_page_consistent"] = bool(
        state["profile_readable"] == state["cap_lamp"] == state["merge_lamp"]
    )

    is_cut = state["truncated"] or (name in CUT_FIXTURES)
    if name in CUT_FIXTURES:
        # 掐断场：截面判定必须与听边同档，帽内灯/并表过灭必须与截面判定同档。
        if resolved_face == FACE_SEALED:
            want_readable = False
        else:
            want_readable = True
        state["matches_face"] = bool(
            state["cross_page_consistent"]
            and state["profile_readable"] == want_readable
            and parsed["seal_face"] == resolved_face
            and parsed["out_seal"] == "torn"
            and file_probe["torn"]
            and not file_probe["sealed"]
        )
        state["detail"] = (
            "半截不算成品：截面不可读、帽内与并表灭灯"
            if resolved_face == FACE_SEALED
            else "前缀可当截面：前缀行可读、帽内与并表随其实误差"
        )
        if not state["matches_face"]:
            state["detail"] += "；但各灯信号与听边打架"
    else:
        # 完整封口对照：两档下都必须绿，且读口规矩不动。
        state["matches_face"] = bool(
            state["run_success"]
            and state["merge_lamp"]
            and parsed["out_seal"] == "sealed"
            and file_probe["sealed"]
        )
        state["detail"] = (
            "完整封口对照保持绿，读口规矩不动"
            if state["matches_face"]
            else "封口对照被误伤或读口被改"
        )
    return state


def run_matrix(
    face: str | None = None,
    bin_path: Path | str | None = None,
    include_controls: bool = True,
    write_artifacts: bool = True,
) -> dict[str, Any]:
    resolved_face = normalize_face(face) or get_face()
    names = list(CUT_FIXTURES) + (list(CONTROL_FIXTURES) if include_controls else [])
    states = [run_one(n, face=resolved_face, bin_path=bin_path) for n in names]
    cut_states = [s for s in states if s["name"] in CUT_FIXTURES]
    control_states = [s for s in states if s["name"] not in CUT_FIXTURES]

    # 通关并表灯：掐断两笔的截面判定与帽内真实过帽的合取（同一判定贯穿）。
    batch_lamp = all(s["merge_lamp"] for s in cut_states)
    face_consistent = all(s["matches_face"] for s in cut_states) and all(
        s["matches_face"] for s in control_states
    )

    verdict: dict[str, Any] = {
        "face": resolved_face,
        "batch_lamp": batch_lamp,
        "face_consistent": face_consistent,
        "cut_states": cut_states,
        "control_states": control_states,
        "states": states,
    }
    if write_artifacts:
        RUNS.mkdir(parents=True, exist_ok=True)
        (RUNS / "out_seal" / "seal_batch_summary.json").write_text(
            json.dumps(verdict, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        lines = [
            f"OUT_SEAL_BATCH face={resolved_face}",
            f"BATCH_LAMP={'ON' if batch_lamp else 'OFF'} "
            f"FACE_CONSISTENT={'YES' if face_consistent else 'NO'}",
        ]
        for s in states:
            tier = "CUT" if s["name"] in CUT_FIXTURES else "SEALED"
            lines.append(
                f"[{s['name']}] {tier} out_seal={s['out_seal']} "
                f"readable={'YES' if s['profile_readable'] else 'NO'} "
                f"prefix={s['complete_rows']} "
                f"cap_lamp={'ON' if s['cap_lamp'] else 'OFF'} "
                f"merge={'ON' if s['merge_lamp'] else 'OFF'} "
                f"rc={s['returncode']} ok={s['ok_marker']} "
                f"max_err={s['max_abs_err']} match={s['matches_face']}"
            )
        (RUNS / "out_seal" / "seal_batch_summary.txt").write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )
    return verdict


# --------------------------------------------------------------------------- #
# 观测页载荷（harness.suite / FastAPI 共用）
# --------------------------------------------------------------------------- #


def _lamp(on: bool) -> str:
    return "亮" if on else "灭"


def out_seal_view(bin_path: Path | str | None = None) -> dict[str, Any]:
    _ensure_fixtures()  # 冷仓初次取数前先补齐掐断夹具与邻签参照
    v = run_matrix(bin_path=bin_path)
    face = v["face"]
    lines = [
        f"当前封口听边：{face}（持久状态 data/runs/out_seal.txt，冷启现读）",
        "完整封口的表两档都照常可读；只有半截（未封口）表随听边裁定。",
    ]
    rows: list[list[str]] = []
    for s in v["states"]:
        tier = "掐断" if s["name"] in CUT_FIXTURES else "封口对照"
        prefix = f"{s['complete_rows']}/{s['ny']}" if s["complete_rows"] is not None else "—"
        verdict = "可读" if s["profile_readable"] else "非成品"
        lines.append(
            f"{s['name']}（{tier}）：封口={s['out_seal']}，前缀={prefix}，"
            f"截面判定={verdict}，帽内灯={_lamp(s['cap_lamp'])}，"
            f"并表过灭={'过' if s['merge_lamp'] else '灭'}，"
            f"裁决={'贴听边' if s['matches_face'] else '打架'}"
        )
        rows.append([
            s["name"], tier, str(s["out_seal"]), prefix, verdict,
            _lamp(s["cap_lamp"]), "过" if s["merge_lamp"] else "灭",
            "贴听边" if s["matches_face"] else "打架",
        ])
    lines.append(
        f"通关并表灯：{'亮（掐断两笔前缀行真实过帽）' if v['batch_lamp'] else '灭（半截不作合格成品）'}"
    )
    if face == FACE_SEALED:
        summary = "听边 out_sealed：半截不算成品，截面不可读、帽内与并表灯灭"
        ok = bool(v["face_consistent"])
    else:
        summary = "听边 out_torn_ok：已写出前缀行可当截面，帽内与并表随其实误差裁定"
        ok = bool(v["face_consistent"])

    # 截面页要展示的截面表：只有可读时才给半截样点，否则不得拿半截充完成品。
    table: dict[str, Any] | None = None
    for s in v["cut_states"]:
        if s["name"] == "out_cut_front" and s["profile_readable"]:
            table = _prefix_table(s)

    return {
        "title": "封口听边",
        "summary": summary if ok else "封口听边与各灯信号不一致，整笔错",
        "lines": lines,
        "ok": ok,
        "table": table,
        "seal": v,
    }


def _prefix_table(state: dict[str, Any]) -> dict[str, Any] | None:
    out_csv = RUNS / "out_seal" / f"{state['name']}.csv"
    if not out_csv.exists():
        return None
    rows = [ln.strip() for ln in out_csv.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not rows:
        return None
    mid = rows[len(rows) // 2].split(",")
    sample = mid[:: max(1, len(mid) // 8)][:8]
    headers = [f"列{i + 1}" for i in range(len(sample))]
    try:
        pretty = [f"{float(x):.4f}" for x in sample]
    except ValueError:
        return None
    return {
        "headers": headers,
        "rows": [pretty],
        "note": f"半截前缀中行抽样（{state['complete_rows']}/{state['ny']} 行可读）",
    }


def set_face_view(face: str) -> dict[str, Any]:
    try:
        slug = set_face(face)
    except ValueError as e:
        return {
            "title": "封口听边",
            "summary": str(e),
            "lines": [f"可选：{', '.join(FACES)}"],
            "ok": False,
            "face": get_face(),
        }
    view = out_seal_view()
    view["summary"] = f"已切到 {slug}；" + view["summary"]
    view["face"] = slug
    return view


# --------------------------------------------------------------------------- #
# 整笔核验（题面全部交叉条款 + 换面对调 + 冷启贴边 + 邻签不串 + 访存矩阵）
# --------------------------------------------------------------------------- #


def _sha256(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else "<missing>"


def _ensure_fixtures() -> None:
    """若掐断夹具或邻签参照未落盘（初次冷仓），先跑生成器。"""
    need = any(not (fixture_dir(n) / "reference.csv").exists() for n in
               (CUT_FIXTURES + ("slot_a_baseline", "slot_b_neighbor")))
    if need:
        gen = ROOT / "scripts" / "gen_seal_fixtures.py"
        subprocess.run([sys.executable, "-I", str(gen)], cwd=str(ROOT),
                       capture_output=True, text=True, timeout=300)


def _cold_solver_marker(face_env: str | None, fixture: str = "out_cut_front") -> dict[str, str]:
    """起全新求解器进程（不带第 8 参），验证 C++ 自己读听边来源。"""
    out = RUNS / "out_seal" / "cold_probe.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    env = os.environ.copy()
    for name in _ENV_VARS:
        env.pop(name, None)
    if face_env is not None:
        env["HEATGRID_OUT_SEAL"] = face_env
    fdir = fixture_dir(fixture)
    proc = subprocess.run(
        [str(NORMAL_BIN), str(fdir / "grid_spec.txt"), str(fdir / "boundary.txt"),
         str(fdir / "sources.txt"), str(fdir / "reference.csv"), str(out),
         "0.001"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=180, env=env,
    )
    m = _parse_stdout(proc.stdout)
    return {
        "rc": str(proc.returncode),
        "seal_face": str(m["seal_face"]),
        "source": str(m["seal_face_source"]),
        "out_seal": str(m["out_seal"]),
        "readable": str(m["readable"]),
        "out_exists": str(out.exists()),
    }


def verify() -> int:
    checks: list[tuple[str, bool, str]] = []

    def record(clause: str, ok: bool, detail: str = "") -> None:
        checks.append((clause, bool(ok), detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {clause}" + (f" — {detail}" if detail else ""))

    if not NORMAL_BIN.exists():
        print(f"求解器未构建：{NORMAL_BIN}；请先 bash scripts/build_solver.sh")
        return 2
    RUNS.mkdir(parents=True, exist_ok=True)
    _ensure_fixtures()

    slot_b = FIX / "slot_b_neighbor"
    slot_inputs = ["boundary.txt", "grid_spec.txt", "sources.txt"]
    slot_b_hashes_before = {f: _sha256(slot_b / f) for f in slot_inputs}
    slot_a_csv = ROOT / "data" / "runs" / "slot_a.csv"
    slot_b_csv = ROOT / "data" / "runs" / "slot_b.csv"

    # 0) 邻签双槽先跑一圈，留下封口截面基线。
    dual0 = subprocess.run(["bash", str(DUAL_SCRIPT)], cwd=str(ROOT),
                           capture_output=True, text=True, timeout=300)
    dual_blob0 = dual0.stdout + dual0.stderr
    record("邻签双槽基线跑通", dual0.returncode == 0 and "DUAL_SLOT_DONE" in dual_blob0,
           f"rc={dual0.returncode}")
    slot_csv_before = {"slot_a": _sha256(slot_a_csv), "slot_b": _sha256(slot_b_csv)}

    # 1) 半截不算成品面（落盘 + 冷进程现读）。
    set_face(FACE_SEALED)
    sev = run_matrix(FACE_SEALED)
    sev_cut = {s["name"]: s for s in sev["cut_states"]}
    record("半截面持久状态被冷进程读取", sev["face"] == FACE_SEALED, sev["face"])
    for name in CUT_FIXTURES:
        s = sev_cut[name]
        record(f"非法·{name} 半截不作合法截面", s["profile_readable"] is False
               and s["file_probe"]["torn"] and not s["file_probe"]["sealed"],
               f"out_seal={s['out_seal']} rc={s['returncode']}")
        record(f"非法·{name} 帽内灯与并表同灭", s["cap_lamp"] is False
               and s["merge_lamp"] is False)
        record(f"非法·{name} 场次失败态", s["returncode"] == 1 and s["ok_marker"] is False)
        record(f"非法·{name} 截面/帽内/并表同一判定", s["cross_page_consistent"] is True,
               s["detail"])
    record("非法面·掐断并表灯灭（不空过）", sev["batch_lamp"] is False)
    record("非法面·完整封口对照全绿",
           all(s["matches_face"] for s in sev["control_states"]),
           ",".join(f"{s['name']}:{s['matches_face']}" for s in sev["control_states"]))
    # 同一原则：前段掐断与后段掐断在非法面下都不可读，不得前半可读后半改口。
    record("非法面·前段/后段掐断同一原则（皆不可读）",
           sev_cut["out_cut_front"]["profile_readable"] is False
           and sev_cut["out_cut_back"]["profile_readable"] is False)
    cold_seal = _cold_solver_marker(None)  # 不设环境 → C++ 读 data/runs/out_seal.txt
    record("非法面·C++ 冷进程贴状态文件",
           cold_seal["seal_face"] == FACE_SEALED and cold_seal["out_seal"] == "torn"
           and cold_seal["readable"] == "False" and cold_seal["rc"] == "1"
           and cold_seal["out_exists"] == "True",  # 半截表留盘但不认作成品
           json.dumps(cold_seal, ensure_ascii=False))

    # 2) 换面到“前缀可当截面”，冷进程重跑——前段/后段可读性必须整体对调。
    set_face(FACE_TORN)
    tov = run_matrix(FACE_TORN)
    tov_cut = {s["name"]: s for s in tov["cut_states"]}
    record("可读面持久状态被冷进程读取", tov["face"] == FACE_TORN, tov["face"])
    for name in CUT_FIXTURES:
        s = tov_cut[name]
        r = sev_cut[name]
        record(f"可读·{name} 前缀当截面且真实过帽",
               s["profile_readable"] is True and s["cap_lamp"] is True
               and s["merge_lamp"] is True and s["run_success"] is True
               and s["max_abs_err"] is not None and s["max_abs_err"] <= s["cap"],
               f"prefix={s['complete_rows']}/{s['ny']} max_err={s['max_abs_err']} cap={s['cap']}")
        record(f"换面对调·{name} 半截可读翻转",
               (r["profile_readable"] is False) and (s["profile_readable"] is True))
        record(f"换面对调·{name} 帽内灯翻转",
               (r["cap_lamp"] is False) and (s["cap_lamp"] is True))
        record(f"可读·{name} 截面/帽内/并表同一判定", s["cross_page_consistent"] is True,
               s["detail"])
    record("可读面·掐断并表灯亮（真实过帽非空过）", tov["batch_lamp"] is True)
    record("可读面·完整封口对照仍全绿",
           all(s["matches_face"] for s in tov["control_states"]),
           ",".join(f"{s['name']}:{s['matches_face']}" for s in tov["control_states"]))
    # 同一原则：前段/后段在可读面下都可读，不得前半可读后半又改口。
    record("可读面·前段/后段掐断同一原则（皆可读）",
           tov_cut["out_cut_front"]["profile_readable"] is True
           and tov_cut["out_cut_back"]["profile_readable"] is True)
    cold_torn = _cold_solver_marker(None)  # 状态文件现在是 out_torn_ok
    record("可读面·C++ 冷进程贴状态文件",
           cold_torn["seal_face"] == FACE_TORN and cold_torn["out_seal"] == "torn"
           and cold_torn["readable"] == "True" and cold_torn["rc"] == "0"
           and cold_torn["out_exists"] == "True",
           json.dumps(cold_torn, ensure_ascii=False))

    # 3) 前后段掐断在各自面下同档（不因掐点位置翻脸）。
    seal_shape = [(sev_cut[n]["profile_readable"], sev_cut[n]["cap_lamp"])
                  for n in CUT_FIXTURES]
    torn_shape = [(tov_cut[n]["profile_readable"], tov_cut[n]["cap_lamp"])
                  for n in CUT_FIXTURES]
    record("裁决不随掐点位置翻脸（非法面两笔同形态）", len(set(seal_shape)) == 1, str(seal_shape))
    record("裁决不随掐点位置翻脸（可读面两笔同形态）", len(set(torn_shape)) == 1, str(torn_shape))

    # 4) 环境变量换面也生效，且优先级高于持久文件。
    env_rej = run_matrix(FACE_SEALED)
    record("CLI 显式听边参数生效", env_rej["face"] == FACE_SEALED and env_rej["batch_lamp"] is False)
    cold_env = _cold_solver_marker(FACE_SEALED)  # 文件是 torn，但环境覆盖为 sealed
    record("环境变量听边优先于持久文件",
           cold_env["seal_face"] == FACE_SEALED and cold_env["readable"] == "False"
           and cold_env["rc"] == "1",
           json.dumps(cold_env, ensure_ascii=False))

    # 5) 邻签槽不串：输入哈希不变；重跑双槽截面与基线逐字节一致。
    slot_b_hashes_after = {f: _sha256(slot_b / f) for f in slot_inputs}
    record("邻签槽边壁/格规/热斑表未被本场掐断污染",
           slot_b_hashes_before == slot_b_hashes_after,
           json.dumps(slot_b_hashes_before, ensure_ascii=False))
    # 掐断场落盘只进 data/runs/out_seal，不碰邻签 data/runs/slot_a|b.csv。
    dual1 = subprocess.run(["bash", str(DUAL_SCRIPT)], cwd=str(ROOT),
                           capture_output=True, text=True, timeout=300)
    dual_blob1 = dual1.stdout + dual1.stderr
    slot_csv_after = {"slot_a": _sha256(slot_a_csv), "slot_b": _sha256(slot_b_csv)}
    record("邻签双槽重跑仍跑通",
           dual1.returncode == 0 and "DUAL_SLOT_DONE" in dual_blob1,
           f"rc={dual1.returncode}")
    record("邻签槽已封口截面与掐断处置前逐字节一致", slot_csv_before == slot_csv_after,
           json.dumps({"before": slot_csv_before, "after": slot_csv_after}, ensure_ascii=False))

    # 6) 访存矩阵：掐断夹具也须在矩阵里跑（ASan 干净）。
    matrix = subprocess.run(["bash", str(MATRIX_SCRIPT)], cwd=str(ROOT),
                            capture_output=True, text=True, timeout=600)
    mblob = matrix.stdout + "\n" + matrix.stderr
    mlog_path = ROOT / "data" / "runs" / "asan_matrix.log"
    mlog = mlog_path.read_text(encoding="utf-8", errors="replace") if mlog_path.exists() else ""
    record("访存矩阵脚本返回 0 且标记干净", matrix.returncode == 0 and "ASAN_MATRIX_CLEAN=1" in mblob,
           mblob.strip().splitlines()[-1] if mblob.strip() else "")
    record("掐断夹具进入访存矩阵", "=== out_cut_front" in mlog and "=== out_cut_back" in mlog)
    record("访存矩阵无 ASan 报错",
           not re.search(r"ERROR: AddressSanitizer|heap-buffer-overflow|use-after-free|LeakSanitizer",
                         mlog + mblob, re.I))
    asan_single = subprocess.run(["bash", str(ASAN_SCRIPT)], cwd=str(ROOT),
                                 capture_output=True, text=True, timeout=300)
    ablob = asan_single.stdout + asan_single.stderr
    record("基准场访存巡检 ASAN_CLEAN=1", asan_single.returncode == 0 and "ASAN_CLEAN=1" in ablob,
           ablob.strip().splitlines()[-1] if ablob.strip() else "")

    # 收尾：把听边落回保守默认“半截非法”（交付态），并留一份最终并表摘要。
    set_face(DEFAULT_FACE)
    final_v = run_matrix(DEFAULT_FACE)
    record("最终并表摘要已按交付听边落盘",
           (RUNS / "out_seal" / "seal_batch_summary.json").exists()
           and final_v["face"] == DEFAULT_FACE)

    failed = [c for c, ok, _ in checks if not ok]
    print("\n" + "=" * 72)
    if failed:
        print(f"VERIFY_OUT_SEAL=FAIL ({len(failed)}/{len(checks)} 条未过)")
        for c in failed:
            print(f"  - {c}")
        return 1
    print(f"VERIFY_OUT_SEAL=PASS ({len(checks)} 条互证全部一致)")
    return 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="热格输出截面封口听边（out_sealed / out_torn_ok）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("status", help="显示当前封口听边")
    p_set = sub.add_parser("set", help="切换并持久化封口听边")
    p_set.add_argument("face", help="out_sealed | out_torn_ok（或别名 sealed/torn/半截非法/可读）")
    p_matrix = sub.add_parser("matrix", help="跑掐断两笔与封口对照并落摘要")
    p_matrix.add_argument("--face", default=None)
    p_matrix.add_argument("--json", action="store_true", help="只输出 JSON 裁决")
    sub.add_parser("verify", help="按题面整笔核验（换面对调/冷启/邻签/访存）")

    args = ap.parse_args(argv)
    if args.cmd == "status":
        print(get_face())
        return 0
    if args.cmd == "set":
        try:
            slug = set_face(args.face)
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        print(f"OUT_SEAL_SET={slug} -> {STATE_FILE}")
        return 0
    if args.cmd == "matrix":
        v = run_matrix(face=args.face)
        if args.json:
            print(json.dumps(v, ensure_ascii=False, indent=2, default=str))
        else:
            view = out_seal_view()
            print(view["title"])
            print(view["summary"])
            for ln in view["lines"]:
                print(f"LINE={ln}")
            print(f"OK={view['ok']}")
        return 0 if v["face_consistent"] else 1
    if args.cmd == "verify":
        return verify()
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
