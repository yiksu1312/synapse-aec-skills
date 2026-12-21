# SYNAPSE AEC Skills 0.10.2a5 · Public Alpha

**Revision comparison** — Check the current issue as usual and optionally supply the previous CSV report. Use separate exports from the same project with stable `reference_id` values. The tool cannot verify project identity or compare PDF geometry.

~~~sh
synapse-aec check-references --sheets current/sheets.csv --details current/details.csv --references current/references.csv --previous-report previous/report.json --out-dir checked-current
~~~

Read `checked-current/report.md` for new and persistent failures, resolved references and items needing review. Only FAIL → PASS on the same source sheet, target sheet and detail counts as resolved. A missing ID means “Not listed”. Changes in register coverage can reveal new failures. The JSON and exit code describe the current issue alone.

**Shared targets** — When several sheets point to the same missing target or need the same index, the report groups the follow-up. The full list stays in `report.json`.

本版在原有 CSV 核查中增加跨专业共同问题汇总。传入同一项目、引用编号稳定的上版报告即可对比两版。仅来源图、目标图和详图号均相同且从 FAIL 变为 PASS 的记录计为已解决。缺项和换号须人工复核，不比较 PDF 图形。

Use six local skills to inspect drawing references, apply corrections and trace a detail back to its referring sheets. The source archive includes a two-sheet fictional example and a recorded viewer walkthrough. The Python wheel includes the CLI, skills, schemas, examples and seven model parameter files.

**Human review is required.** Independent blind review is pending for all 8 pages and 310 candidates. A PASS describes the supplied records only. Never use the result as construction approval, code compliance evidence or proof that nothing was missed.

- On eight development pages the experimental Plus list had 32 matches, one false alarm and one miss against model-assisted labels.
- On seven additional pages Plus found 42 of 50 labels. The first batch was already seen during development. The frozen second batch contributed 24 of 25. These results describe a mixed sample.
- Five rotated square markers produced no Plus suggestions. Sixteen open view boundaries were missed. Low-resolution recognition uses a restricted vocabulary.
- Private evaluation inputs and training crops are excluded. Public checks use synthetic fixtures and selected historical aggregates. The scripted correction is simulated.

Download the source ZIP and SHA256SUMS for the demo. From the extracted folder in an activated Python 3.12 environment run the following.

~~~sh
python -m pip install -c constraints.txt ".[viewer,locate]"
python scripts/demo.py build/review-lab
~~~

For a standalone CLI install, use `python -m pip install "synapse_aec-0.10.2a5-py3-none-any.whl[viewer,locate]"` from the download folder.

Project materials use Apache-2.0. Retain NOTICE and THIRD_PARTY.md, including Blacktown City Council attribution under CC BY 3.0 AU. See the [English guide](https://github.com/yiksu1312/synapse-aec-skills/blob/v0.10.2a5/README.md) or [中文说明](https://github.com/yiksu1312/synapse-aec-skills/blob/v0.10.2a5/README.zh-CN.md).
