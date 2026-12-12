# 机身匹配与成片色差评估

Zf → DC-S5M2 默认使用「自动」。在 Studio 的「高级显影与校准」中选择「机身匹配」，可同时修正拍摄白平衡和机身相对曝光。命令行使用 `--profile match`。预览、仅 JPG、仅 RW2 和双文件导出共用相同的映射。使用手动白平衡并希望保留原来的偏色时，建议选择「自动」。

## 机身匹配的计算

1. 先按原直配的 log₂ ISO、日光和暖光插值得到矩阵与目标白平衡。
2. 离线读取两台机身的拍摄白平衡，记录目标实拍值相对上一步推算值的红、蓝通道残差。每个 ISO 的曝光差取直配记录中 `measured_green_gain` 的 log₂ 值。输入必须是相同拍摄条件的配对 RAW，生成器会核对源机型、ISO 锚点与对应目标供体的 SHA-256。
3. 运行时在 log₂(R/G)、log₂(B/G) 平面按距离平滑插值白平衡残差，高斯核标准差为 0.055。每种光源的曝光差在 log₂ ISO 上线性插值，超出范围取端点，再与该光源的中位数等权平均，降低单档快门或照明波动的影响。
4. 距最近样本 0.08 以内使用完整修正，0.08 到 0.25 间平滑减弱，更远时回到自动。曝光增益作用于线性矩阵，白平衡修正写入目标通道系数并重新计算色温位置。审计字段包括 `match_strength`、`match_exposure_ev`、`match_wb_delta_ev` 和修正前的 `unmatched_wb_levels`。

维护者可在新直配的 `pair.json` 指定相对路径 `match_path`。文件绑定源机型、目标机型、机型对 ID 和直配配置摘要。缺失、失效或来自另一机型对的文件不会启用此模式。同族继承与独立 PCS 不复用这份配对补偿。

## 实拍对照

以下每组使用一张 Zf NEF 和一张原生 S5M2 RW2。均经 Lumet 显影到 6000 × 4000 标准格调 JPG，保留各自拍摄白平衡，曝光滑杆为零，不加 LUT。以原生 RW2 经 Lumet 显影的成片为参照。两张成片独立检测 ColorChecker Classic，检查色序和灰阶，取各色块中心半宽、半高的平均 sRGB，转 D65 Lab 后计算 24 色块的 ΔE₀₀。数值越小，两组成片越接近。

| 光源 | ISO | 自动中位数 | 匹配中位数 | 自动 P90 | 匹配 P90 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 暖光 | 100 | 3.212 | 0.730 | 4.081 | 1.174 |
| 暖光 | 800 | 3.426 | 0.860 | 6.826 | 1.263 |
| 暖光 | 3200 | 2.498 | 0.536 | 3.087 | 0.916 |
| 暖光 | 12800 | 2.719 | 0.879 | 3.699 | 1.512 |
| 日光 | 100 | 0.403 | 0.336 | 1.495 | 0.649 |
| 日光 | 800 | 0.876 | 0.512 | 1.449 | 0.883 |
| 日光 | 3200 | 2.336 | 2.170 | 2.956 | 2.763 |
| 日光 | 12800 | 1.099 | 0.953 | 2.063 | 1.211 |

暖光 ISO 800 两个肤色色块的平均 ΔE₀₀ 从 4.276 降到 0.945，青色从 8.969 降到 0.520，六级灰的平均亮度偏差 ΔL* 从 +1.952 降到 +0.180。个别颜色仍有退步，例如日光 ISO 12800 青色从 0.888 升到 0.978。

新增补偿用 ISO 200、400、1600、6400 拟合，表中四档用于比较算法。原直配矩阵已经使用全部八档，评估与标定来自相同色卡、机身和两种光源。暖光 ISO 100 和日光 ISO 3200 的成对快门略有差异，表中保留了亮度差。尚未验证独立拍摄场景、混合光、不同 LED 光谱及其他机身。表中数据仅反映上述样片与显影设置。

## 单边 PCS

实测 PCS 文件使用共同的 `reference_xyz` 表示色卡拟合参考白，另存 `illuminant_xyz` 表示根据灰阶和机身矩阵估计的拍摄光源。旧文件缺少后者时，优先使用机身矩阵和灰阶 WB 推算，再回退到色温近似。对两端均有暖光标定的组合，继续使用各自实测矩阵。只有一端具备暖光标定且两种光源共用参考白时，用 Bradford 适配估算另一端，并在原生矩阵齐全的情况下传递绿通道归一化后的实测响应差。审计的 `projected_illuminant_side` 标记估算发生在哪一端。

仅在目标端安装 ISO 800 实测双光源标定，源端使用 LibRaw 矩阵。旧版自动退化到日光，以下用同一日光矩阵作为对照。此处没有应用机身匹配。

| 暖光 ISO | 自动暖光权重 | ΔE₀₀ 中位数 | P90 |
| --- | ---: | ---: | ---: |
| 800 | 0 → 0.739 | 3.761 → 3.694 | 6.616 → 6.537 |
| 12800 | 0 → 0.818 | 2.874 → 2.967 | 3.848 → 3.793 |

光源选择恢复后，ISO 12800 中位数仍比日光对照高 0.093，青色误差也有增加。单端拟合依赖机身间响应差可以近似迁移的假设。新增来源应同时检查白平衡权重和实际导出色差，重点组合优先采用实测直配。

## 复现

从仓库根目录运行，使用已安装项目依赖的 Python 3.12。显影对照需要项目的原生编码器、Metal 环境和格调资产。以下命令写入本地 `work/`，保留内置标定和原片。

```bash
export PYTHONPATH=converter
mkdir -p work
fit=()
check=()
for scene in daylight lowlight; do
  for iso in 200 400 1600 6400; do
    fit+=("--$scene" "Samples/nef/$scene/iso$iso.nef" "Samples/rw2/$scene/iso$iso.rw2")
  done
  for iso in 100 800 3200 12800; do
    check+=(--pair "Samples/nef/$scene/iso$iso.nef" "Samples/rw2/$scene/iso$iso.rw2")
  done
done
python -m calibrate_match "${fit[@]}" -o work/check.match.json
cmp work/check.match.json converter/assets/nikon_zf_to_s5m2.match.json
python -m evaluate_color "${check[@]}" --profiles auto match -o work/color.json
```

每组 JSON 还记录原片摘要、拍摄参数差异、各色块测量值、裁切比例、最差色块、肤色、青色与六级灰的亮度偏差。切换到独立 PCS 时，可用临时目录模拟仅安装目标标定的环境。

```bash
pcs_root=$(mktemp -d)
python -m calibrate_pcs --daylight Samples/rw2/daylight/iso800.rw2 \
  --lowlight Samples/rw2/lowlight/iso800.rw2 -o "$pcs_root/assets/targets/DC-S5M2/pcs.json"
python -m evaluate_color --profiles auto match pcs_matrix --pcs-home "$pcs_root" \
  --pair Samples/nef/lowlight/iso800.nef Samples/rw2/lowlight/iso800.rw2 \
  --pair Samples/nef/lowlight/iso12800.nef Samples/rw2/lowlight/iso12800.rw2 \
  -o work/pcs-comparison.json
```
