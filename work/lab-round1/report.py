from pathlib import Path
import json,shutil
import numpy as np
O=Path('outputs/lab-round1');W=Path('work/lab-round1')
r=json.loads((O/'measurements.json').read_text());p=json.loads((W/'patches.json').read_text())
lines=['# LUMIX Lab 实际导出验证 · ISO 800 · 第一轮','',
'2026-10-16。输入为用户提供的四张 LUMIX Lab JPEG。以下直接比较两条链路的最终输出：S5M2 原生 RW2 → Lab，与 Zf NEF → 实验转换 RW2 → Lab。', '',
'## 结论','',
'在这两组 ISO 800 样本及本次实际显影设置下，色卡的平均颜色匹配非常接近，印刷人像区域也保持较小色差。这个结果把验证推进到了官方软件最终输出这一环，支持当前转换路线在受控条件下的可行性。它不是跨场景、跨光源和所有照片格调的通用验证。', '',
'照片格调状态：用户于 2026-10-16 明确确认，四张均使用标准（STD）照片格调，参考与转换文件使用相同显影设置。本轮结果正式归档为标准格调验证。此信息来自用户操作确认，不是由 JPEG 的 SceneCaptureType=Standard 推断。', '',
'## 测量结果','',
'ΔE00 数值越小表示平均颜色越接近；它不是百分比，也不是画质相似度。此处没有把“低于某个阈值”直接等同于肉眼绝对不可区分。','',
'| 场景 | 区域 | 色差中位数 ΔE00 | P95 | 最大值 | 亮度差中位数 ΔL*（转换−参考） |','|---|---|---:|---:|---:|---:|']
for scene,label in [('daylight','明场景'),('lowlight','暗场景')]:
 for group,glabel in [('chart','24 个色卡色块'),('portraits','12 个印刷人像区域')]:
  v=r['scenes'][scene][group]
  lines.append(f"| {label} | {glabel} | {v['median_deltaE00']:.2f} | {v['p95_deltaE00']:.2f} | {v['max_deltaE00']:.2f} | {v['median_signed_delta_L']:+.2f} |")
lines += ['', '色卡最大差异位于明场景第 22 块灰色（1.38）与暗场景第 21 块灰色（1.09）。印刷人像中，暗场景左侧脸部略暗，是目前更值得跟进的局部偏差；单一整体亮度补偿未必能同时改善左右区域。人物均为印刷照片，不能替代真实皮肤的光谱验证。', '',
'## 取样与稳定性','',
'四张图均为 6000×4000、8 位 JPEG、EXIF sRGB、4:4:4，无内嵌 ICC。按其声明的 sRGB 解码。色卡和四幅人像各自做局部对齐；匹配点的中位残差约为原图 0.7–1.6 像素。色卡在内部约 88×88 像素范围取样，人像约 40×40；颜色统计先将 sRGB 转为线性光、求平均，再转换为 CIELAB（D65、2°观察者），计算 CIEDE2000（kL=kC=kH=1）。没有对导出图再拟合曝光、白平衡或颜色修正。', '',
'改变色卡取样范围（半宽 32、44、52 像素），并将转换图取样位置单独向四个方向移动 2 像素后：明场景色差中位数为 0.35–0.41，暗场景为 0.39–0.43。结论对这些取样变化稳定；这个范围不是统计置信区间。', '',
'部分高饱和色块的 JPEG 蓝通道到达 0，显影中的色域边界可能掩盖部分 RAW 差异，因此额外排除任一图中超过 0.1% 取样通道值位于 0 或 255 的色块复核：', '']
for scene,label in [('daylight','明场景'),('lowlight','暗场景')]:
 bad=[i for i in range(24) if max(p[f'{scene}_ISO800_{k}_lab']['chart'][i]['channel_clipped_fraction'] for k in ['reference','NEF_to_RW2'])>.001]
 good=[v for i,v in enumerate(r['scenes'][scene]['chart']['per_patch_deltaE00']) if i not in bad]
 r['scenes'][scene]['non_clipped_chart']={'excluded_patch_numbers':[i+1 for i in bad],'median_deltaE00':float(np.median(good)),'max_deltaE00':float(max(good))}
 lines.append(f'- {label}排除第 {"、".join(str(i+1) for i in bad)} 块后，剩余 {len(good)} 块中位数 {np.median(good):.2f}，最大值 {max(good):.2f}。')
lines += ['', '以上色差来自“色块平均颜色”，不描述色块内部噪声、纹理、锐度或局部伪色；整幅图也没有做逐像素相似度评分，因为两次拍摄的构图、镜头与部分道具位置不同。', '',
'## 转换链路与验证边界','',
'转换图的构图及中央道具形态仍对应尼康源图，与松下参考图存在可见差别。这与转换文件保留尼康图像内容相符，支持 Lab 实际解码了新 RAW，而非直接返回模板预览。此判断来自图像内容；JPEG 中的 Panasonic 型号、时间和镜头信息来自模板，不能用于证明源像素归属。', '',
'ISO 800 的转换矩阵来自 ISO 400 与 1600，不使用 ISO 800 色卡拟合。本轮没有调整矩阵，也没有用这四张导出图做事后颜色拟合。不过，训练与测试仍是同一套标板、同一场景系列，只能说明这一受控范围内的匹配。', '',
'当前候选 RW2 借用了对应 S5M2 的白平衡、镜头、照片格调等元数据。离“只给一张任意 Zf NEF 就能独立转换”的工具还差元数据生成与光源适配。两次去马赛克/重采样的细节、噪声表现及高 ISO 亮度漂移，也未因本轮颜色测试而解决。', '',
'## 下一步','',
'1. 已完成：用户确认标准（STD）照片格调及一致显影设置，本轮结果已归档。',
'2. 用同一组候选文件增加不同照片格调的成对导出，尤其是饱和度、对比度更高的格调；保持每对设置相同。这可以检查 RAW 层的近似是否持续通过不同渲染。',
'3. 新场景和新光源验证、目标白平衡元数据推断、细节与噪声比较独立推进。当前不为压低这 24 个色块的误差而重新拟合 ISO 800。', '',
'## 文件','',
'- `01_LUMIX_Lab实际导出对照.jpg`：整体并排对照。',
'- `02_色卡平均颜色对照.png`：每格左边参考、右边转换，下方标注 ΔE00。',
'- 四张 `*_sampling.jpg`：黄色框为色卡取样，青色框为印刷人像取样。',
'- `measurements.json`：逐色块结果、配准质量、输入文件路径和 SHA-256、稳定性验证。',
'- `patches.json`：每个取样区域的平均颜色与裁切统计。', '',
'颜色转换及色差函数采用 [scikit-image 官方实现与说明](https://scikit-image.org/docs/stable/api/skimage.color.html)，并通过 CIEDE2000 标准示例色对（预期 2.0425）数值检查。原始 JPEG 文件内容的 SHA-256 在分析前后保持一致。', '']
(O/'LUMIX_Lab第一轮验证.md').write_text('\n'.join(lines))
(O/'measurements.json').write_text(json.dumps(r,indent=2))
shutil.copy2(W/'patches.json',O/'patches.json')
progress=Path('work/mapping/PROGRESS.md')
progress.write_text(progress.read_text()+'''\n\n## LUMIX Lab round 1 — 2026-10-16\nUser supplied four full-resolution sRGB Lab JPEGs in /Users/jay/Downloads/iso800-test-round1. Analyzed without refitting conversion. New artifacts in outputs/lab-round1 and reproducible scripts in work/lab-round1. Local alignment, linear-light patch averages, CIEDE2000: chart median/p95/max daylight .412/1.061/1.380, lowlight .426/.847/1.092; printed portraits median/max .783/1.148 and 1.085/1.713. Sampling-window/2px-shift sensitivity stable. Saturated JPEG blue channels in some patches explicitly excluded for supplementary check. Image geometry supports actual NEF-derived pixels rendered, not old template preview. User explicitly confirmed on 2026-10-16: all four exports use Standard (STD) Photo Style and identical development settings. This round is now confirmed Standard-style validation; confirmation comes from the user, not EXIF SceneCaptureType. Current gate moves from decoder acceptance to styles / new illumination / metadata independence / detail-noise. No model refit on ISO800 Lab outputs.\n''')
print('Report and progress saved.')
