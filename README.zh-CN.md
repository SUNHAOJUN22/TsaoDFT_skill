# TsaoDFT Skill 中文指南

完整中文文档见 [README.md](README.md)，英文版见 [README_EN.md](README_EN.md)。从根目录开始，按手头已有的材料选择入口。

| 任务 | 指南 |
|---|---|
| 先读一份合成日志，核对收敛、频率与退出码 | [首个示例](README.md#先读一份计算日志) |
| 安装 Python 依赖或预览 Codex 模块 | [Windows 与 Linux 安装](README.md#安装完整环境) |
| 选择分子、晶体、反应或机器学习模块 | [任务索引](README.md#按任务选工具) |
| 确认某项计算是否已有外部运行证据 | [引擎支持矩阵](docs/ENGINE_SUPPORT_MATRIX.md) |
| 复核软件检查与研究结论的适用范围 | [软件验收](README.md#验证与发布) · [证据要求](README_ACCEPTANCE.md) |

## 维护与去重策略

[根目录中文说明](README.md) 统一维护示例、公式和图件。本页只保留导航。可重复的构建与验证工具放在 `scripts/`。兼容入口遵循[规范 parser contract](skills/tsao-dft-hpc-provenance/scripts/engine_parser_contract.py)，统一检查作业边界、有限数值、物理量和形状。

软件检查通过不等于 Gaussian、VASP、Quantum ESPRESSO 或 CP2K 已在目标设备上运行。ORCA 的适配器测试同样需要独立的实机运行记录才能支持真实计算结论。缺少证据时，外部执行状态保持 `EXTERNAL_DFT_EXECUTION_NOT_VERIFIED`。
