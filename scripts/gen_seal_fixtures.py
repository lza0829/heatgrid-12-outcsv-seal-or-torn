# -*- coding: utf-8 -*-
"""为 12-seal 封口听边任务落盘夹具。

* 邻签双槽（slot_a_baseline / slot_b_neighbor）：输入表保持出厂字节不动，
  只按既有合法格规与热源补 reference.csv，供双槽脚本对帽。
* 掐断两笔（out_cut_front / out_cut_back）：沿用根基准的格规/边壁/热斑/参照，
  仅在夹具旁写 truncate.txt 指定掐断点（更靠前行 vs 更靠后行），
  推进纪律与 solver/src/main_solve.cpp 完全相同。

推进纪律与 C++ 求解器严格同序（step → source → boundary → swap），
故正常封口表对参照在 1e-10 量级内，稳过 0.001 帽；半截表此前缀行同理。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FIX = ROOT / "data" / "fixtures"

SLOT_FIXTURES = ("slot_a_baseline", "slot_b_neighbor")

# 掐断两笔：rows = 已完整写出的行数，cols = 掐点当行写出的列数（< nx）。
# 前段掐断（靠前行，前缀短）/ 后段掐断（靠后行，前缀长），同一原则适用。
CUT_FIXTURES = {
    "out_cut_front": (8, 6),    # 更靠前行：8/24 完整行，当行只写 6 列
    "out_cut_back": (20, 10),   # 更靠后行：20/24 完整行，当行只写 10 列
}


def parse_spec(path: Path) -> dict[str, float]:
    spec: dict[str, float] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] in {"nx", "ny", "dx", "dy", "alpha", "dt", "steps"}:
            spec[parts[0]] = float(parts[1])
    return spec


def parse_sources(path: Path) -> list[tuple[int, int, float]]:
    out: list[tuple[int, int, float]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if not parts or parts[0].startswith("#") or len(parts) < 3:
            continue
        out.append((int(parts[0]), int(parts[1]), float(parts[2])))
    return out


def step_explicit(cur, nxt, nx, ny, alpha, dx, dy, dt):
    rx = alpha * dt / (dx * dx)
    ry = alpha * dt / (dy * dy)
    for j in range(1, ny - 1):
        for i in range(1, nx - 1):
            c = cur[j][i]
            nxt[j][i] = c + rx * (cur[j][i + 1] - 2.0 * c + cur[j][i - 1]) + ry * (
                cur[j + 1][i] - 2.0 * c + cur[j - 1][i]
            )
    for j in range(ny):
        nxt[j][0] = cur[j][0]
        nxt[j][nx - 1] = cur[j][nx - 1]
    for i in range(nx):
        nxt[0][i] = cur[0][i]
        nxt[ny - 1][i] = cur[ny - 1][i]


def apply_sources(field, sources, dt):
    for i, j, power in sources:
        field[j][i] += power * dt


def apply_boundary(field, nx, ny):
    for j in range(ny):
        field[j][0] = 1.0
        field[j][nx - 1] = 0.0
    for i in range(nx):
        field[0][i] = field[1][i]
        field[ny - 1][i] = field[ny - 2][i]


def run_case(nx, ny, dx, dy, alpha, dt, steps, sources):
    cur = [[0.0 for _ in range(nx)] for _ in range(ny)]
    apply_boundary(cur, nx, ny)
    nxt = [row[:] for row in cur]
    for _ in range(steps):
        step_explicit(cur, nxt, nx, ny, alpha, dx, dy, dt)
        apply_sources(nxt, sources, dt)
        apply_boundary(nxt, nx, ny)
        cur, nxt = nxt, cur
    return cur


def write_csv(path: Path, field) -> None:
    lines = [",".join(f"{v:.10f}" for v in row) for row in field]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    # 1) 邻签双槽：只补 reference.csv，不动输入表。
    for name in SLOT_FIXTURES:
        d = FIX / name
        spec = parse_spec(d / "grid_spec.txt")
        sources = parse_sources(d / "sources.txt")
        field = run_case(
            int(spec["nx"]), int(spec["ny"]), spec["dx"], spec["dy"],
            spec["alpha"], spec["dt"], int(spec["steps"]), sources,
        )
        write_csv(d / "reference.csv", field)
        print(f"[slot] {name}: reference.csv rows={len(field)} sources={len(sources)}")

    # 2) 掐断两笔：沿用根基准输入与参照，仅写 truncate.txt。
    root = FIX
    for name, (rows, cols) in CUT_FIXTURES.items():
        d = FIX / name
        d.mkdir(parents=True, exist_ok=True)
        for fn in ("grid_spec.txt", "boundary.txt", "sources.txt", "err_cap.txt",
                   "reference.csv"):
            dst = d / fn
            dst.write_bytes((root / fn).read_bytes())
        ny = int(parse_spec(d / "grid_spec.txt")["ny"])
        assert 0 <= rows < ny, (name, "rows must be within field")
        (d / "truncate.txt").write_text(
            f"# rows=完整前缀行数 cols=掐点当行列数\nrows {rows}\ncols {cols}\n",
            encoding="utf-8", newline="\n",
        )
        print(f"[cut] {name}: rows={rows}/{ny} cols={cols}")

    print("gen_seal_fixtures done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
