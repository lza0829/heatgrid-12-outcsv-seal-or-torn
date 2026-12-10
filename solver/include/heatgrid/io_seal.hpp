#pragma once

#include <string>

namespace heatgrid {

// 输出截面表的封口状态：
//   Sealed   完整写完并封口（行数对上格网、每行列数一致、全部可数值、末尾有换行）
//   Torn     写到中途被掐断（不足 ny 行 / 行短 / 有非数值残片 / 缺末尾换行）
//   Missing  文件不存在或读不出
enum class SealState { Sealed, Torn, Missing };

struct SealProbe {
  SealState state{SealState::Missing};
  int complete_rows{0};      // 列数完整且全可数值的行数（半截的前缀行可读部分）
  int total_lines{0};        // 非空、非注释的物理行数
  bool trailing_newline{false};
  bool shape_mismatch{false};  // 有行短/列数不符/非数值
};

// 读口规矩：expected_nx / expected_ny 为 0 时只做结构封口判断（末换行 + 列数一致），
// 给出格网尺寸时额外核对行数与列数。完整封口的输出无论哪档听边都照常可读。
SealProbe probe_output_seal(const std::string& path, int expected_nx = 0,
                            int expected_ny = 0);
SealState inspect_output_seal(const std::string& path, int expected_nx = 0,
                              int expected_ny = 0);

// 半截听边两档：
//   mode 0（out_sealed） 半截不算成品：未封口表不得当合法截面。
//   mode 1（out_torn_ok）前缀可当截面：已写出的完整前缀行可读参与帽内与并表。
bool accept_torn_as_profile(SealState s, int mode);

const char* seal_state_name(SealState s);

// 听边身份：两个互斥面。
enum class SealFace { SealedOnly, TornOk };

struct SealPolicy {
  SealFace face{SealFace::SealedOnly};
  std::string slug{"out_sealed"};   // canonical slug used in markers
  std::string source{"default"};     // cli | env:NAME | file | default
  int accept_torn_mode{0};           // 0 = 半截非法，1 = 前缀可读
};

// 把任意面令牌规范化为两个标准 slug 之一；无法识别返回空串。
// 接受 out_sealed/sealed/seal/半截非法/非法/不算成品/0 与
//      out_torn_ok/torn/torn_ok/可读/前缀可读/1 等。
std::string normalize_seal_face(const std::string& token_in);

// 解析本次读口使用的听边：CLI 第 8 参 > 环境变量 > 持久状态文件 > 默认 out_sealed。
SealPolicy resolve_seal_policy(const std::string& cli_override);

// 掐断模拟：环境变量 HEATGRID_OUT_TRUNCATE_ROWS 优先，其次夹具旁 truncate.txt（"rows N"）。
// 返回应完整写出的行数（<=0 或 >= ny 表示不掐断）。
int resolve_truncate_rows(const std::string& spec_path, int ny);

// 掐点当行写出的列数：环境变量 HEATGRID_OUT_TRUNCATE_COLS，其次 truncate.txt（"cols M"）。
// 缺省取 nx/2；返回夹在 [0, nx] 之间的值。
int resolve_truncate_cols(const std::string& spec_path, int nx, int rows);

}  // namespace heatgrid
