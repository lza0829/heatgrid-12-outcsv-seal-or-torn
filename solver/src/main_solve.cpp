#include "heatgrid/boundary.hpp"
#include "heatgrid/error_metric.hpp"
#include "heatgrid/grid.hpp"
#include "heatgrid/io_seal.hpp"
#include "heatgrid/source_term.hpp"
#include "heatgrid/stepper.hpp"

#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>

using namespace heatgrid;

static GridSpec load_spec(const std::string& path) {
  GridSpec s;
  std::ifstream in(path);
  if (!in) throw std::runtime_error("cannot open spec: " + path);
  std::string key;
  while (in >> key) {
    if (key == "nx") in >> s.nx;
    else if (key == "ny") in >> s.ny;
    else if (key == "dx") in >> s.dx;
    else if (key == "dy") in >> s.dy;
    else if (key == "alpha") in >> s.alpha;
    else if (key == "dt") in >> s.dt;
    else if (key == "steps") in >> s.steps;
  }
  return s;
}

int main(int argc, char** argv) {
  try {
    if (argc < 6) {
      std::cerr << "usage: heat_solve <spec> <boundary> <sources> <reference.csv> <out.csv> "
                   "[err_cap] [seal_face] [truncate_rows] [truncate_cols]\n";
      return 2;
    }
    const std::string spec_path = argv[1];
    const std::string bc_path = argv[2];
    const std::string src_path = argv[3];
    const std::string ref_path = argv[4];
    const std::string out_path = argv[5];
    const double err_cap = argc >= 7 ? std::stod(argv[6]) : 1e-3;

    // 第 8 参为可选封口听边覆盖（out_sealed | out_torn_ok 及别名）；缺省走环境/状态文件。
    const std::string face_override = argc >= 8 ? std::string(argv[7]) : std::string();
    // 第 9/10 参为可选掐断模拟（完整行数 / 当行写出列数）；缺省走环境/夹具 truncate.txt。
    const std::string trunc_rows_arg = argc >= 9 ? std::string(argv[8]) : std::string();
    const std::string trunc_cols_arg = argc >= 10 ? std::string(argv[9]) : std::string();

    GridSpec spec = load_spec(spec_path);
    BoundarySpec bc = load_boundary(bc_path);
    auto sources = load_sources(src_path);

    const SealPolicy seal = resolve_seal_policy(face_override);
    std::cout << "SEAL_FACE=" << seal.slug << "\n";
    std::cout << "SEAL_FACE_SOURCE=" << seal.source << "\n";
    std::cout << "SEAL_MODE=" << seal.accept_torn_mode << "\n";

    // 掐断点：argv > 环境变量 > 夹具 truncate.txt；<=0 行或 >=ny 视为不掐断。
    int trunc_rows = -1;
    if (!trunc_rows_arg.empty()) {
      try { trunc_rows = std::stoi(trunc_rows_arg); } catch (...) { trunc_rows = -1; }
    } else {
      trunc_rows = resolve_truncate_rows(spec_path, spec.ny);
    }
    int trunc_cols = -1;
    if (!trunc_cols_arg.empty()) {
      try { trunc_cols = std::stoi(trunc_cols_arg); } catch (...) { trunc_cols = -1; }
    } else {
      trunc_cols = resolve_truncate_cols(spec_path, spec.nx, trunc_rows);
    }
    const bool cut = (trunc_rows >= 0 && trunc_rows < spec.ny);
    if (cut) {
      if (trunc_cols < 0) trunc_cols = spec.nx / 2;
      if (trunc_cols > spec.nx) trunc_cols = spec.nx;
    }

    Field cur = make_uniform(spec, 0.0);
    apply_boundary(cur, bc);
    Field nxt = cur;

    for (int t = 0; t < spec.steps; ++t) {
      step_explicit(cur, nxt, spec);
      apply_sources(nxt, sources, spec.dt);
      apply_boundary(nxt, bc);
      cur.data.swap(nxt.data);
    }

    // 落盘：正常封口整表；掐断时写出完整前缀行 + 当行半截，留下未封口的半截表。
    std::remove(out_path.c_str());  // 不吃旧表：终场有/无由本次运行决定
    if (cut) {
      save_csv_field_cut(cur, out_path, trunc_rows, trunc_cols);
    } else {
      save_csv_field(cur, out_path);
    }

    // 读口只认文件本身：按格网尺寸核对行数/列数/末换行，判封口态。
    SealProbe probe = probe_output_seal(out_path, spec.nx, spec.ny);
    std::cout << "OUT_SEAL=" << seal_state_name(probe.state) << "\n";
    std::cout << "OUT_SEAL_COMPLETE_ROWS=" << probe.complete_rows << "\n";
    std::cout << "OUT_SEAL_TOTAL_ROWS=" << probe.total_lines << "\n";
    std::cout << "OUT_TRUNCATED=" << (cut ? 1 : 0) << "\n";

    // 同一判定贯穿截面页与帽内/并表灯：半截能否当合法截面只由听边这一处决定。
    bool readable = false;
    if (probe.state == SealState::Sealed) {
      readable = true;  // 完整封口表两档都照常可读
    } else if (probe.state == SealState::Torn) {
      readable = accept_torn_as_profile(probe.state, seal.accept_torn_mode) &&
                 probe.complete_rows > 0;
    }
    std::cout << "OUT_SEAL_READABLE=" << (readable ? 1 : 0) << "\n";

    const int acc_rows = readable
                             ? (probe.state == SealState::Sealed ? spec.ny
                                                                 : probe.complete_rows)
                             : 0;

    if (acc_rows <= 0) {
      // 半截不算成品：未封口表不得当合法截面。半截表本身留在盘上（可复核其封口态），
      // 但不认作成品：截面页不得展示其样点，帽内灯与通关并表灯随之熄灭，场次失败态收口。
      std::cout << "OK=0\n";
      std::cout << "ERR_CAP=" << err_cap << "\n";
      std::cout << "SUMMARY=输出表未封口（"
                << seal_state_name(probe.state) << "），听边 " << seal.slug
                << " 裁定不作合法截面\n";
      std::cout << "LINE=封口状态 " << seal_state_name(probe.state)
                << "（完整前缀行 " << probe.complete_rows << "/" << spec.ny
                << "），不当作成品\n";
      std::cout << "LINE=帽内灯与通关并表灯随该判定熄灭；截面页不得展示半截样点\n";
      return 1;
    }

    // 可读截面：整表（封口）或完整前缀行（半截且听边可读），一律按同一帽内规矩对参照。
    Field ref = load_csv_field(ref_path, spec.nx, spec.ny);
    Field got_part(spec.nx, acc_rows, 0.0);
    Field ref_part(spec.nx, acc_rows, 0.0);
    for (int j = 0; j < acc_rows; ++j) {
      for (int i = 0; i < spec.nx; ++i) {
        got_part.at(i, j) = cur.at(i, j);
        ref_part.at(i, j) = ref.at(i, j);
      }
    }
    SolveReport rep = compare_to_reference(got_part, ref_part, err_cap);

    std::cout << "OK=" << (rep.ok ? 1 : 0) << "\n";
    std::cout << "MAX_ABS_ERR=" << rep.max_abs_err << "\n";
    std::cout << "ERR_CAP=" << rep.err_cap << "\n";
    if (probe.state != SealState::Sealed) {
      std::cout << "SUMMARY=半截前缀可读（" << acc_rows << "/" << spec.ny
                << " 行）· " << rep.summary << "\n";
      std::cout << "LINE=听边 " << seal.slug << " 认已写出前缀行为可读截面，帽内与并表随该前缀裁定\n";
    } else {
      std::cout << "SUMMARY=" << rep.summary << "\n";
    }
    for (const auto& line : rep.lines) {
      std::cout << "LINE=" << line << "\n";
    }
    return rep.ok ? 0 : 1;
  } catch (const std::exception& e) {
    std::cerr << "error: " << e.what() << "\n";
    return 3;
  }
}
