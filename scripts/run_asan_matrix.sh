#!/usr/bin/env bash
set -euo pipefail
# 多夹具访存巡检矩阵
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BIN="$ROOT/build/asan/heat_solve"
LOG="$ROOT/data/runs/asan_matrix.log"
mkdir -p "$ROOT/data/runs"
: > "$LOG"
# 封口听边两档都进矩阵：默认取 out_sealed，可用环境变量覆盖换面。
SEAL_FACE="${HEATGRID_OUT_SEAL:-out_sealed}"
for d in "$ROOT/data/fixtures"/slot_* "$ROOT/data/fixtures"/oob_* "$ROOT/data/fixtures"/midrst_* "$ROOT/data/fixtures"/out_cut_*; do
  [[ -d "$d" ]] || continue
  [[ -f "$d/reference.csv" ]] || continue
  echo "=== $(basename "$d") ===" >>"$LOG"
  set +e
  ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 \
    "$BIN" "$d/grid_spec.txt" "$d/boundary.txt" "$d/sources.txt" \
    "$d/reference.csv" "$ROOT/data/runs/asan_$(basename "$d").csv" \
    "$(tr -d '[:space:]' < "$d/err_cap.txt")" "$SEAL_FACE" >>"$LOG" 2>&1
  echo "code=$?" >>"$LOG"
  set -e
done
if grep -Eiq "ERROR: AddressSanitizer|heap-buffer-overflow|use-after-free" "$LOG"; then
  echo "ASAN_MATRIX_CLEAN=0"; exit 1
fi
echo "ASAN_MATRIX_CLEAN=1"
