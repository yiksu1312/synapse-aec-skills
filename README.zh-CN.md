# SYNAPSE AEC Skills

[English](README.md) · [Public Alpha 0.10.2a5](docs/alpha.md) · [下载](https://github.com/yiksu1312/synapse-aec-skills/releases/tag/v0.10.2a5) · [持续集成](https://github.com/yiksu1312/synapse-aec-skills/actions/workflows/alpha.yml)

用 6 个技能和一个本地命令行工具，从图纸中找出详图引用，对照图面纠正编号，再反查哪些页面引用了该详图。

**仅供人工辅助复核。真人盲审完成 0/8 页、0/310 个候选。** PASS 只表示当前记录匹配。漏识别、台账不全和过期文字层都可能掩盖错误。请由专业人员核对原图，不能据此认定图纸合规、施工放行或审图完成。

![用虚构图纸纠正编号并反查引用](docs/review.gif)

## 对比两版图纸引用

用 `check-references` 检查当前版 CSV，指定新输出目录。若两版属于同一项目且引用编号稳定，追加 `--previous-report previous/report.json`。在 `report.md` 查看新增、持续和已解决的问题，以及哪些图纸指向同一个缺失目标。消失或改指其他目标的编号不会计为修复。[示例和适用范围](docs/alpha.md)

## 界面语言

图纸复核、立面索引和视图范围三个离线页面首次打开默认显示英文。点击页头的 **中文** 或 **English** 切换语言。下次打开时，共享同一浏览器本地存储的页面会沿用上次选择。浏览器只保存语言代码，关闭前仍需导出复核记录。

如果浏览器禁用或清除了本地存储，页面会默认显示英文，仍可手动切换。如果浏览器将本地文件分开存储，可能需要为每个文件单独选择一次。升级后请在新目录重新生成 HTML，旧文件不会自动更新。

## 跑通两页示例

下载源码并解压，在项目根目录使用 Python 3.12。先创建虚拟环境，按所用终端选择一条激活命令，再安装并运行示例。

~~~sh
python -m venv .venv
~~~

| 终端 | 激活命令 |
|---|---|
| PowerShell | `.\.venv\Scripts\Activate.ps1` |
| bash / zsh | `source .venv/bin/activate` |

~~~sh
python -m pip install -c constraints.txt ".[viewer,locate]"
python scripts/demo.py build/review-lab
~~~

打开 `build/review-lab/initial/review.html`。这份[虚构图纸](examples/pdf/review-lab.pdf)的第 1 页印着 **3/L-501**，旧文字层却写着 **8/L-501**。脚本只对该样例模拟纠正。对照运行目录下的 `initial/report.json` 和 `reviewed/report.json`，应从 1 个 UNKNOWN 变为 1 个 PASS。`trace/trace.json` 应显示目标位于第 2 页，来源位于第 1 页。

每次运行都换一个新输出目录。处理实际图纸时，请自行导出复核意见并按[导入复核决定](skills/apply-drawing-review/SKILL.md)操作。

## 筛选立面索引

~~~sh
synapse-aec locate-heads --focus-plus --pdf examples/pdf/willow.pdf --page 1 --region 73 227 782 356 --out-dir build/focus
~~~

打开 `build/focus/locations.html`，切换到“全部”。实验性 Plus 名单只写入 `priority-plus.json` 的 `ids` 字段，原网页和 JSON 保留原有优先级。按编号逐个对照，再查剩余框及未标记区域。几何命中不能证明图号和方向正确。整页处理时去掉示例中的区域参数。

| 技能说明 | 任务 | 用途 |
|---|---|---|
| [check-sheet-references](skills/check-sheet-references/SKILL.md) | CSV registers | 跨专业核对引用台账，汇总多张图纸共同缺失的目标或待补的目录 |
| [review-drawing-pdf](skills/review-drawing-pdf/SKILL.md) | PDF review | 在本地查看证据 |
| [apply-drawing-review](skills/apply-drawing-review/SKILL.md) | Corrections | 导入复核决定 |
| [trace-drawing-references](skills/trace-drawing-references/SKILL.md) | Reverse lookup | 反查引用来源 |
| [audit-pdf-links](skills/audit-pdf-links/SKILL.md) | Link destinations | 核对 PDF 跳转 |
| [check-elevation-references](skills/check-elevation-references/SKILL.md) | Elevation markers | 筛选立面索引 |

可直接照文档操作，或将需要的技能目录复制到宿主的技能目录，并确保能从 PATH 调用命令。Wheel 同时把技能和示例安装到环境内的 `share/synapse-aec`。

## 已知失败与评测边界

真实图纸采用模型辅助标注的银标。公开包提供合成样例、测试与[部分汇总](benchmarks/summary.json)，不分发实际评测图纸、裁片或原始标注。下表的 8 页开发集在 0.10.2a2 发布时复跑，其余是历史结果。本次界面更新沿用相同的 7 份模型参数。

| 范围 | 结果与限制 |
|---|---|
| 开发集 8 页 | 310 个候选，命中 32、误报 278、漏检 1。按同一顺序，优先队列为 32/3/1，Plus 为 32/1/1。基线和本版均有一个非优先框中心与存档相差 0.84 PDF 点，计数不变。 |
| 另 6 个项目共 7 页 | Plus 提示 42 个，银标匹配 42 个，召回 42/50（84%）。首批 18/25 在开发时已见，冻结后第二批 24/25。合计只能描述混合样本。旅馆图纸因文字叠压、网格穿过等仅找到 13/20。 |
| 旋转方框专项 | Plus 漏掉全部 5 个，输出为空，精确率无定义。并入上组后为 42/55。常规矩形仍需新项目验证。 |
| 视图边界 | 命中 31/47，误报 1，16 个开放边界全部漏掉。 |
| 历史联合识别 | 紧凑框 33/34，另一组 7/8。另两组回归为 173/199 和 58/62。部分样本重叠，裁切偏移会影响结果。 |
| 合成低清裁片 | 联合命中 4331/5020，定位漏 162、多报 608。训练和评测使用同类生成器。专项读取器只支持 108、144、180 dpi，A/L/S 前缀、5 种版式及 1–35 的数字详图号。 |

整页评估在同页、同形状中按中心距离从小到大一一匹配，距离必须小于 5 PDF 点。指标不能推断整套工程的准确率。

## 数据处理与许可

安装时可能需要联网，安装后可本地处理。即使只选局部，查看器也可能内嵌整页。请按原图权限保管导出物。训练前另行确认授权。上述示例无需 Tesseract，英文 OCR 另行安装。

自有代码和 7 份模型参数按 [Apache-2.0](LICENSE) 发布。再分发时请保留 [NOTICE](NOTICE) 和[第三方声明](THIRD_PARTY.md)，包括 Blacktown City Council 的 CC BY 3.0 AU 署名。[文件清单](release-manifest.json) · [贡献说明](CONTRIBUTING.md) · [安全反馈](SECURITY.md) · [变更记录](CHANGELOG.md) · [路线图](ROADMAP.md)
