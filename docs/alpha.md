# SYNAPSE AEC Skills 0.10.2a4 · Public Alpha

**Remembered language** — All three offline viewers use English on first open. Select **中文** or **English** in the header. The browser remembers the last choice across reloads and reopened viewers that share local storage. Only the language code is stored. Export your review before closing.

When storage is blocked or cleared, the viewer falls back to English. If your browser isolates local files, each file can have its own preference.

**Upgrade** — Install the new wheel, then regenerate HTML in a fresh output folder. Previous files keep their embedded viewer. Only import reviews that match the extraction.

三个离线复核页面首次默认英文。切换语言后，使用同一浏览器存储的页面会记住上次选择。禁用或清除存储后回到英文。升级后请在新目录重新生成 HTML。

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

For a standalone CLI install, use `python -m pip install "synapse_aec-0.10.2a4-py3-none-any.whl[viewer,locate]"` from the download folder.

Project materials use Apache-2.0. Retain NOTICE and THIRD_PARTY.md, including Blacktown City Council attribution under CC BY 3.0 AU. See the [English guide](https://github.com/yiksu1312/synapse-aec-skills/blob/v0.10.2a4/README.md) or [中文说明](https://github.com/yiksu1312/synapse-aec-skills/blob/v0.10.2a4/README.zh-CN.md).
