#pragma once

#include "heatgrid/types.hpp"

#include <string>

namespace heatgrid {

Field make_uniform(const GridSpec& spec, double fill = 0.0);
Field load_csv_field(const std::string& path, int nx, int ny);
void save_csv_field(const Field& f, const std::string& path);

// 模拟“写到中途被掐断”：先完整写 complete_rows 行（每行完整换行），
// 若尚未写满 ny 行，再写出下一行的前 cut_cols 个格但不补换行、不收尾，
// 从而留下一个未封口的半截表（读口可据末尾换行与列数判定 Torn）。
void save_csv_field_cut(const Field& f, const std::string& path, int complete_rows,
                        int cut_cols);

}  // namespace heatgrid
