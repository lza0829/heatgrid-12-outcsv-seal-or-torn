#include "heatgrid/io_seal.hpp"

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <sstream>
#include <string>
#include <vector>
#include <unistd.h>  // readlink

namespace heatgrid {

namespace {

std::string trim_copy(const std::string& s) {
  std::size_t a = 0;
  while (a < s.size() && std::isspace(static_cast<unsigned char>(s[a]))) ++a;
  std::size_t b = s.size();
  while (b > a && std::isspace(static_cast<unsigned char>(s[b - 1]))) --b;
  return s.substr(a, b - a);
}

std::string lower_ascii(std::string s) {
  std::transform(s.begin(), s.end(), s.begin(),
                 [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
  return s;
}

bool parse_double(const std::string& raw) {
  std::string t = trim_copy(raw);
  if (t.empty()) return false;
  try {
    std::size_t used = 0;
    const double v = std::stod(t, &used);
    (void)v;
    // 要求整格都是一个数值（容忍首尾空白），拒绝 "1.0x" 之类残片。
    return used == t.size();
  } catch (...) {
    return false;
  }
}

std::string join_path(const std::string& a, const std::string& b) {
  if (a.empty()) return b;
  if (a.back() == '/') return a + b;
  return a + "/" + b;
}

std::string dir_of(const std::string& path) {
  const std::size_t slash = path.find_last_of('/');
  if (slash == std::string::npos) return ".";
  if (slash == 0) return "/";
  return path.substr(0, slash);
}

std::string exe_dir() {
  char buf[4096];
  ssize_t n = ::readlink("/proc/self/exe", buf, sizeof(buf) - 1);
  if (n <= 0) return "";
  buf[n] = '\0';
  std::string exe(buf);
  const std::size_t slash = exe.find_last_of('/');
  return slash == std::string::npos ? "" : exe.substr(0, slash);
}

// 持久听边文件首个有效行；按 HEATGRID_ROOT / cwd / exe 相对 / 容器固定布局依次找。
std::string read_seal_state_file() {
  static const char* rel = "data/runs/out_seal.txt";
  std::vector<std::string> candidates;
  if (const char* root = std::getenv("HEATGRID_ROOT"); root != nullptr && *root != '\0') {
    candidates.push_back(join_path(root, rel));
  }
  candidates.push_back(rel);
  const std::string exd = exe_dir();
  if (!exd.empty()) {
    candidates.push_back(exd + "/../../" + rel);
    candidates.push_back(exd + "/../" + rel);
    candidates.push_back(exd + "/" + rel);
  }
  candidates.push_back("/workspace/data/runs/out_seal.txt");
  candidates.push_back("/app/data/runs/out_seal.txt");

  for (const auto& p : candidates) {
    std::ifstream in(p);
    if (!in) continue;
    std::string line;
    while (std::getline(in, line)) {
      const std::string t = trim_copy(line);
      if (t.empty() || t[0] == '#') continue;
      return t;
    }
  }
  return "";
}

// 解析 truncate.txt：每行 "rows N" / "cols M"，也接受单独整数行（视为 rows）。
struct TruncSpec {
  int rows{-1};
  int cols{-1};
};

TruncSpec read_truncate_file(const std::string& path) {
  TruncSpec ts;
  std::ifstream in(path);
  if (!in) return ts;
  std::string line;
  while (std::getline(in, line)) {
    const std::string t = trim_copy(line);
    if (t.empty() || t[0] == '#') continue;
    std::istringstream ss(t);
    std::string key;
    if (!(ss >> key)) continue;
    std::string val;
    if (!(ss >> val)) {
      // 只有一串：当作 rows。
      try { ts.rows = std::stoi(key); } catch (...) {}
      continue;
    }
    const std::string kl = lower_ascii(key);
    try {
      if (kl == "rows" || kl == "row" || kl == "行") ts.rows = std::stoi(val);
      else if (kl == "cols" || kl == "col" || kl == "列") ts.cols = std::stoi(val);
    } catch (...) {}
  }
  return ts;
}

int clampi(int v, int lo, int hi) { return v < lo ? lo : (v > hi ? hi : v); }

}  // namespace

const char* seal_state_name(SealState s) {
  switch (s) {
    case SealState::Sealed: return "sealed";
    case SealState::Torn: return "torn";
    case SealState::Missing: return "missing";
  }
  return "missing";
}

SealProbe probe_output_seal(const std::string& path, int expected_nx,
                            int expected_ny) {
  SealProbe probe;
  const int want_nx = expected_nx > 0 ? expected_nx : 0;
  const int want_ny = expected_ny > 0 ? expected_ny : 0;

  std::ifstream in(path, std::ios::binary);
  if (!in) {
    probe.state = SealState::Missing;
    return probe;
  }

  std::string content((std::istreambuf_iterator<char>(in)),
                      std::istreambuf_iterator<char>());
  probe.trailing_newline = !content.empty() && content.back() == '\n';

  // 按物理行切分（内容可能不以换行结尾）。
  std::vector<std::string> lines;
  {
    std::string cur;
    for (char c : content) {
      if (c == '\n') {
        lines.push_back(cur);
        cur.clear();
      } else if (c != '\r') {
        cur.push_back(c);
      }
    }
    if (!cur.empty()) lines.push_back(cur);  // 末行未封口
  }

  bool any_data = false;
  for (const auto& raw : lines) {
    const std::string t = trim_copy(raw);
    if (t.empty() || t[0] == '#') continue;
    ++probe.total_lines;
    any_data = true;

    // 逐格数值检查 + 列数核对。
    int cells = 0;
    bool cells_numeric = true;
    std::string cell;
    std::stringstream ss(t);
    while (std::getline(ss, cell, ',')) {
      ++cells;
      if (!parse_double(cell)) cells_numeric = false;
    }
    const bool cols_ok = (want_nx == 0) ? (cells > 0) : (cells == want_nx);
    if (!cols_ok || !cells_numeric) probe.shape_mismatch = true;
    else ++probe.complete_rows;
  }

  // 判封口：有数据、末尾有换行、无形状残片；给出格网尺寸时还须行数恰好对上。
  bool rows_ok = true;
  if (want_ny > 0) rows_ok = (probe.total_lines == want_ny);
  const bool sealed = any_data && probe.trailing_newline && !probe.shape_mismatch &&
                      rows_ok;
  probe.state = sealed ? SealState::Sealed : SealState::Torn;
  return probe;
}

SealState inspect_output_seal(const std::string& path, int expected_nx,
                              int expected_ny) {
  return probe_output_seal(path, expected_nx, expected_ny).state;
}

bool accept_torn_as_profile(SealState s, int mode) {
  if (s == SealState::Sealed) return true;   // 封口表两档都照常可读
  if (s == SealState::Missing) return false; // 没表无从读
  // Torn：只有“前缀可读”档才把半截当可读截面（参与帽内与并表）。
  return mode == 1;
}

std::string normalize_seal_face(const std::string& token_in) {
  const std::string t = trim_copy(token_in);
  if (t.empty()) return "";
  const std::string a = lower_ascii(t);

  // “非法 / 不算成品”一档。
  if (a == "out_sealed" || a == "sealed" || a == "sealed_only" ||
      a == "seal" || a == "strict" || a == "closed" || a == "illegal" ||
      a == "no_torn" || a == "no-torn" || a == "reject_torn" ||
      t == "半截非法" || t == "非法" || t == "不算成品" || t == "未封口" ||
      t == "不可读" || t == "0") {
    return "out_sealed";
  }
  // “可读 / 前缀可当截面”一档。
  if (a == "out_torn_ok" || a == "torn_ok" || a == "torn-ok" || a == "torn" ||
      a == "torn_read" || a == "prefix" || a == "prefix_ok" || a == "readable" ||
      a == "read_torn" || t == "可读" || t == "前缀可读" || t == "前缀" ||
      t == "半截可读" || t == "可当截面" || t == "1") {
    return "out_torn_ok";
  }
  return "";
}

SealPolicy resolve_seal_policy(const std::string& cli_override) {
  SealPolicy pol;
  std::string raw;
  if (!trim_copy(cli_override).empty()) {
    raw = cli_override;
    pol.source = "cli";
  } else {
    static const char* env_names[] = {
        "HEATGRID_OUT_SEAL", "HEATGRID_SEAL_FACE", "HEATGRID_OUT_POLICY",
        "HEATGRID_SEAL", "OUT_SEAL", "SEAL_FACE",
    };
    for (const char* name : env_names) {
      const char* v = std::getenv(name);
      if (v != nullptr && *v != '\0') {
        raw = v;
        pol.source = std::string("env:") + name;
        break;
      }
    }
    if (raw.empty()) {
      const std::string file_token = read_seal_state_file();
      if (!file_token.empty()) {
        raw = file_token;
        pol.source = "file";
      } else {
        raw = "out_sealed";
        pol.source = "default";
      }
    }
  }

  std::string slug = normalize_seal_face(raw);
  if (slug.empty()) {
    // 未知听边令牌按最保守的“半截非法”处理，保证不会凭未知配置读半截当成品。
    slug = "out_sealed";
    pol.source += ":invalid-token";
  }
  pol.slug = slug;
  pol.face = (slug == "out_torn_ok") ? SealFace::TornOk : SealFace::SealedOnly;
  pol.accept_torn_mode = (slug == "out_torn_ok") ? 1 : 0;
  return pol;
}

int resolve_truncate_rows(const std::string& spec_path, int ny) {
  if (const char* env = std::getenv("HEATGRID_OUT_TRUNCATE_ROWS")) {
    try { return clampi(std::stoi(trim_copy(env)), -1, ny + 1); } catch (...) {}
  }
  const TruncSpec ts = read_truncate_file(join_path(dir_of(spec_path), "truncate.txt"));
  return ts.rows;
}

int resolve_truncate_cols(const std::string& spec_path, int nx, int /*rows*/) {
  if (const char* env = std::getenv("HEATGRID_OUT_TRUNCATE_COLS")) {
    try { return clampi(std::stoi(trim_copy(env)), 0, nx); } catch (...) {}
  }
  const TruncSpec ts = read_truncate_file(join_path(dir_of(spec_path), "truncate.txt"));
  if (ts.cols >= 0) return clampi(ts.cols, 0, nx);
  return nx / 2;  // 缺省掐在当行中间
}

}  // namespace heatgrid
