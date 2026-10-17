from pathlib import Path
import json,shutil,hashlib
from zipfile import ZipFile,ZIP_STORED
W=Path('work/mapping');O=Path('outputs/mapping');S=Path('/Users/jay/Downloads/Samples')
R=json.loads((W/'mapping_results.json').read_text());C=json.loads((W/'cross_validation.json').read_text());P=json.loads((W/'candidate_verification.json').read_text());E=json.loads((O/'exposure_sensitivity.json').read_text())
rows=[]
for iso in [100,200,400,800,1600,3200,6400,12800]:
 a=C['scenes']['daylight'][str(iso)]['iso_and_color_holdout'];b=C['scenes']['lowlight'][str(iso)]['iso_and_color_holdout']
 rows.append(f"| {iso} | {a['median_relative_rgb_error_percent']:.2f}% | {b['median_relative_rgb_error_percent']:.2f}% | {a['median_angle_degrees']:.3f}° | {b['median_angle_degrees']:.3f}° |")
summary=[]
for s,label in [('daylight','明场'),('lowlight','暗场')]:
 v=P[s];c=C['scenes'][s]['800'];summary.append(f"| {label} | {v['candidate_chart_vs_real_target_median_relative_rgb_error_percent']:.2f}% | {v['candidate_chart_vs_real_target_p95_relative_rgb_error_percent']:.2f}% | {c['portrait_holdout']['median_relative_rgb_error_percent']:.2f}% |")
text='''# Nikon Zf → Panasonic S5M2 感光响应分析（第一阶段）

2026-10-16 · 输入：32 份 RAW，明暗两组各 8 个 ISO 配对。

**结论：这批样本支持以简单的线性矩阵开展转换原型。已生成两份真正从 Zf NEF 感光数据转换得到的 RW2，供 LUMIX Lab 显影验证。通用相机转换器尚未完成，不能把本报告解释为跨场景、跨光源的准确率承诺。**

此前用户已经验证“真实 S5M2 RAW 的重新编码”可被 LUMIX Lab 接受。本阶段向前推进到“把 Nikon 像素经过颜色映射后写入 RW2”。两份新文件仍需在 LUMIX Lab 中单独验证其导入和照片格调表现。

## 已完成的工作

- 核验全部 32 个文件：Zf 和 S5M2，ISO 100、200、400、800、1600、3200、6400、12800，无缺失配对。
- 解码全部 RAW；从感光数值中扣除各相机的黑电平，分析时不应用白平衡、照片格调、色彩矩阵或伽马。
- 对齐标板及局部区域。两机全图并非严格重合，且有部分物体位置变化，因此未将全图随机像素直接配对拟合。24 色块使用内部区域，打印人像使用独立局部对齐。
- 对明、暗两种采集条件分别建立 3×3 映射，并比较简单通道缩放基线。
- 做“整档 ISO 留出”和“整个色块留出”的组合验证，避免用同一色块的相邻像素同时训练和测试。
- 从完全未用于拟合的 ISO 800 NEF 制作两份实验 RW2。ISO 800 的模型仅由同组 ISO 400 和 1600 估计，并按 log2(ISO) 插值。
- 两份实验 RW2 均通过 LibRaw 0.22.1 和 Adobe DNG Converter 17.0 的解码验证；每份 24,080,064 个重新解码采样值均与写入的目标数组一致，误差为零。

## 实验文件

| 文件 | 用途 |
|---|---|
| `daylight_ISO800_reference.rw2` | S5M2 明场 ISO 800 实拍参考，原文件副本 |
| `daylight_ISO800_NEF_to_RW2.rw2` | Zf 明场 ISO 800 转换结果 |
| `lowlight_ISO800_reference.rw2` | S5M2 暗场 ISO 800 实拍参考，原文件副本 |
| `lowlight_ISO800_NEF_to_RW2.rw2` | Zf 暗场 ISO 800 转换结果 |
| `04_candidate_comparison.jpg` | 使用同一 LibRaw 流程显影的初步对比，不是 LUMIX Lab 导出图 |

**所有新 RW2 的感光数组都来自 NEF，没有复制 S5M2 实拍的感光像素。** 但为隔离颜色映射这个问题，本次保留了对应 ISO 800 S5M2 文件的容器与显影元数据，包括白平衡、镜头、格调等。这是受控实验，不代表转换器已能仅凭任意 NEF 自动生成正确的所有元数据。

**内嵌 JPEG 预览仍是 S5M2 模板的旧预览。** 不能用图库缩略图验收；应进入 RAW 编辑，实际导出后比较。样本名称已明确标为 NEF 转换结果。

## 数值结果怎么理解

本报告的百分数是“色块平均线性感光 RGB 的相对向量误差”：`norm(预测RGB−参考RGB) / norm(参考RGB)`，再取多个色块的中位数。它包含亮度尺度误差，**不是 ΔE，不是 JPEG 像素误差，也不能转述为‘99%还原’**。

角度误差衡量三通道比例偏差，对统一亮度缩放不敏感；它同样不是感知色差。采用每个色块的平均值，是为研究颜色响应，而非评估单像素噪声、锐度或纹理。

### ISO 800 实际生成文件

重新读取生成的 RW2 后，从色卡内部重新采样，与 S5M2 实拍参考比较：

| 场景 | 色卡相对误差中位数 | 色卡误差第95百分位 | 独立打印人像区域误差中位数* |
|---|---:|---:|---:|
'''+ '\n'.join(summary)+'''

*打印人像区域指标来自对应留出模型的独立区域验证，12 个局部区域均未用于拟合。它们是打印图像，不等于真实皮肤的光谱验证。文件重采样色卡误差与模型预测误差略有差别，源于插值、缩放和重新马赛克化。

### ISO 与色块双重留出

对每个待测 ISO，不使用该档任何色块训练；再将正在预测的那种色块从相邻训练 ISO 中剔除。中间 ISO 用上下邻档插值，端点使用最近的其他 ISO。该验证检验同一标板、同一组采集条件内的迁移，不是新场景泛化测试。

下表采用 EXIF 快门比例校正，归一到源相机记录的快门时间。此假设的敏感性见下一节。

| 留出 ISO | 明场 RGB 相对误差 | 暗场 RGB 相对误差 | 明场角度误差 | 暗场角度误差 |
|---|---:|---:|---:|---:|
'''+ '\n'.join(rows)+'''

多数档位的通道比例误差较小，但亮度尺度并不稳定。不能用固定 ISO 100 矩阵声称覆盖所有 ISO。当前证据也不要求立即上复杂神经网络；先验证矩阵、曝光尺度与元数据更有价值。

## 数据中需要保留的限制

### 拍摄参数并非完全一致

EXIF 中 Zf 的拍摄日期为 2023-12-12，S5M2 为 2024-01-11；这只是文件记录，尚未核验相机时钟。镜头分别为 NIKKOR Z 85mm f/1.8 S 和 Sigma 85mm F1.4 DG DN。两机均为 f/5.6、85mm，但镜头透光、渐晕、眩光和照明状态都可能参与响应差异。部分场景物体位置也不同。

记录到的两处快门差异：

- 明场 ISO 3200：Zf 1/1250 s，S5M2 1/1300 s。
- 暗场 ISO 100：Zf 3 s，S5M2 3.2 s。

Zf 样本的 Picture Control 为 Auto；S5M2 记录为 Standard or Custom。当前拟合读取未显影的感光数据，因此没有尝试匹配 Nikon Auto 的预览效果；后续目标仍是松下显影。

### EXIF 时间不能直接当作已校准的入射曝光

为避免把记录差异直接归为传感器差异，做了两种处理的敏感性分析：按 EXIF 快门比校正，或直接拟合原始配对。

- 暗场 ISO 100 双重留出误差：校正时 9.07%，不校正时 2.27%。
- 明场 ISO 3200：校正时 5.64%，不校正时 9.86%。

这表明，不能事后挑选误差最小的处理就宣称模型正确。特别是 3 s/3.2 s 的记录可能涉及名义档位表示或真实曝光差异，现有数据不能确认。附带的 ISO 800 两份实验文件及其训练邻档没有这两处快门歧义，结果不受是否校正这两对记录影响。

同一相机在明场高 ISO 的色卡响应也明显变化，且 Nikon 与 Panasonic 均有此现象。仅凭每档一张照片，无法区分实际增益、实际曝光、照明波动与采集批次的影响；因此本报告不将曲线解释成已经测准的传感器 ISO 响应。

### 泛化、噪声与空间成像尚未验证

- 两种照明条件、同一套标板，不足以验证其他 LED、混合光、真实人像、植物或荧光材料。
- 已饱和或丢失的源信息不能由颜色矩阵恢复；没有为这种区域承诺目标相机等价性。
- 原型使用线性插值去马赛克，将 Nikon 有效画幅 6048×4032 缩放到 6000×4000，再按 S5M2 Bayer 排列写回。它会改变细节和噪声相关性；这些尚未匹配。
- 为实验保留了目标模板的镜头校正等元数据。这不是相机/镜头属性适配已经解决的证据。
- 未从单帧色块方差推断纯传感器噪声；没有同档重复曝光，不能分离印刷纹理、照度渐变和时间噪声。

## 在 LUMIX Lab 中的下一步验证

对每一组参考文件与转换文件，分别在标准格调下使用相同的白平衡、曝光、对比度、锐化、降噪和导出设置，真正显影并导出。优先比较色卡、灰阶和打印人像，不用镜头细节与位置变化直接判定颜色映射失败。

再切换一种彩色格调与一种黑白格调，对比相同区域；如结果稳定，可对两份文件都做相同的曝光与白平衡调整，观察是否出现明显分歧。请保留软件版本、格调名称及导出图，以便做统一色彩管理下的感知色差分析。

这一步通过后，再收集不同材料/新场景的独立配对，验证是否可推广；针对实际转换器还需完成白平衡、ISO/曝光尺度、镜头元数据与照明条件选择。

## 保存的可复核记录

- `inventory.json`：文件哈希、元数据、解码尺寸与黑白电平。
- `mapping_results.json`：矩阵、基线、逐 ISO 结果与采样坐标。
- `cross_validation.json`：分组留出策略、各档训练邻档及完整误差。
- `exposure_sensitivity.json`：EXIF 校正假设的敏感性分析。
- `iso_diagnostics.json`：每台相机相对于 ISO100 的响应变化诊断。
- `candidate_verification.json`：生成文件的哈希、处理来源、目标模板依赖及两套解码验证。

所有输入 RAW 保持原样。本次只将输出写入独立文件。
'''
(O/'感光响应分析.md').write_text(text)
for s in ['daylight','lowlight']:shutil.copy2(S/'rw2'/s/'iso800.rw2',O/f'{s}_ISO800_reference.rw2')
# Keep a concise continuation note alongside the analysis scripts.
(W/'PROGRESS.md').write_text('''# Progress — 2026-10-16
32 RAW files audited, paired and decoded. Global and per-region alignment done; 24 ColorChecker patches and 12 independent printed-face patches extracted. Per-scene linear 3x3 mapping, diagonal baseline, leave-one-patch-out, leave-one-ISO-out and nested ISO+color validation complete. EXIF exposure sensitivity evaluated; do not silently assume 3s equals 3.2s. ISO800 candidate models trained solely on 400/1600; candidate arrays originate only from Nikon. Target ISO800 metadata/old previews are retained explicitly for controlled evaluation, not a deployable metadata solution. LibRaw and Adobe decode arrays exactly. Current gate: new candidate RAW rendering / multiple Photo Styles in LUMIX Lab, then independent new scene/lighting capture. No need to repeat inventory or fit absent changed inputs. Scripts, local-registration data and cached mosaics reside in this directory; final files and report in outputs/mapping. Current user-reported Lab success applies only to prior S5M2 roundtrip/marker test, not these new NEF-derived candidates.
''')
# Verify source preservation against saved initial checksums.
for r in json.loads((W/'inventory.json').read_text()):
 assert hashlib.sha256(Path(r['path']).read_bytes()).hexdigest()==r['sha256']
files=[p for p in O.iterdir() if p.is_file() and p.suffix!='.zip']
with ZipFile(O/'Zf_S5M2_ISO800_实验包.zip','w',compression=ZIP_STORED) as z:
 for p in sorted(files):z.write(p,p.name)
print('Report and package saved; all 32 source hashes unchanged.')
print('Package MiB',round((O/'Zf_S5M2_ISO800_实验包.zip').stat().st_size/1024**2,1))
