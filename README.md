# EDA 原生原理图设计与审图

这是一套面向支持 AI 接入的 EDA 的 Codex 技能，用于绘制和修改可编辑的原理图。涵盖原厂手册与选型、A4 排版、网络标签、连线和逐脚网表检查。嘉立创EDA 专业版的接入步骤见 [原生接入与回读](references/native.md)。

## 安装和试用

1. 下载仓库，把包含 [SKILL.md](SKILL.md) 的整个 `eda-schematic-design` 目录放入 Codex 的技能目录 `~/.codex/skills/`。如自定义了 Codex 主目录，请用其下的 `skills/`。
2. 在 Codex 中调用 `$eda-schematic-design`。画图或改图需要目标 EDA 提供原生编辑接口。建议先在测试工程中使用。
3. 有 Python 3.9 或更新版本时，在仓库根目录运行 `python -B scripts/selftest.py`。脚本使用合成测试数据，可以离线运行。

可以先试一项小任务，例如整理同一页的去耦与上拉支路，再比较修改前后的网表和 NC 标记。反馈时请附 EDA 及接口版本、复现步骤、期望与实际结果。如需附图，请使用可公开的测试工程。
