# ORCA 适配器交付与验证记录

日期：2026-12-08。实现基于 `main` 的 `d12909b737b7a1ea6ae95071bd23cd2f840f8d8d`，本记录随适配器一起版本化。

## 本次结论

ORCA 已从参考/交接支持补齐为限定范围的 **L2_VALIDATED_ADAPTER**：Cartesian H–Kr 全电子 HF/DFT 输入预检、SP/EnGrad/Opt/Freq/内部 OptFreq 任务解析、单节点 CPU 执行合同与 benchmark 桥接，以及固定 30 次真实计算的准备、执行和评估程序。

本次没有可用 ORCA 安装，**真实引擎调用为 0，真实数值验证状态为 NOT_RUN**。程序生成的 synthetic 测试数据和测试临时签名仅证明软件行为。科学接受状态维持 `PENDING`，性能资格为 `UNQUALIFIED`，公共 L3 未登记。本机没有 `pwsh`；原生 PowerShell 执行检查由绑定相应代码提交的 GitHub Actions 记录。

## 软件验证结果

使用 Python 3.12 的独立虚拟环境，按 `constraints/py312.txt` 安装 `requirements-dev.txt`；`pip check` 未发现依赖冲突。

以下完整本地质量门收据对应首次交付 `3e2afa921ae0fa40e95b8b52897db7f939c81bd9`。随后跨平台 CI 发现的兼容性问题及修复验证单独记录在下一节，保留各次验证的实际范围。

| 检查 | 实际结果 |
|---|---|
| 完整 `scripts/quality_gate.py` | **29/29 阶段通过**，没有跳过质量门 |
| 根目录与 8 个 Skill 的测试 | **1,971 passed，4 skipped，1,117 subtests passed**；9 个套件全部成功 |
| 跳过原因 | 当前环境没有 PowerShell；包含新增工作目录/重定向实进程检查 |
| 仓库现有覆盖率口径 | 语句 **93.14%**；分支 **83.65%** |
| 6 个 trust-core 模块 | 语句均 **100%**；分支 **99.38%–100%** |
| 类型检查 | 18 个常规目标与 4 个严格类型目标全部通过 |
| Ruff、Bandit、schema/镜像、安装/仓库合同 | 完整质量门通过 |

覆盖率保持仓库原有阈值：整体语句 90%、分支 80%；trust-core 语句 100%、分支 95%。各 ORCA 文件的单独覆盖率保存在覆盖率摘要中，不将全仓库比例称为所有新模块的比例。

证据文件：

- [quality-gate.json](evidence/orca/quality-gate.json)：执行器原始 29 阶段收据。
- [software-validation.txt](evidence/orca/software-validation.txt)：本次完整质量门原始文本日志。
- [coverage-summary.json](evidence/orca/coverage-summary.json)：总体、核心合同、ORCA 模块覆盖率，以及测试数量和日志 SHA256。
- [no-engine-smoke.json](evidence/orca/no-engine-smoke.json)：真实 CLI 准备与阻断观察、输入预检数量、协议/源码哈希及三阶段原始结果。

质量门收据的范围是本机这次执行，不代表所有 GitHub Actions 作业已经成功，也不代表外部科学引擎验证。

## 跨平台 CI 发现与修复

[首次 CI](https://github.com/SUNHAOJUN22/TsaoDFT_skill/actions/runs/48003545163) 验证了本机缺失的运行环境，发现两项具体问题：

1. Windows mypy 不根据 `os.name` 剪除 POSIX 分支，因而检查了 Windows 没有的 `os.killpg` 与 `signal.SIGKILL`。改用 `sys.platform == "win32"` 后，Windows 和 Linux 两种目标的 mypy 均通过。
2. CI Ubuntu 安装了 `pwsh`，实进程测试发现已有生成器错误地向 `New-Item` 传递 `-LiteralPath`。目录创建已改为解析 PowerShell provider 字面路径后调用 `.NET Directory.CreateDirectory`。回归仍实际执行 `pwsh`，并增加包含方括号、单引号和子目录的 scratch 路径，检查字面目录、工作目录与标准流输出。

首轮兼容修复后的本地联合回归为 **333 passed、4 skipped、2 subtests passed**；4 项跳过仍由本机缺少 `pwsh` 导致。类型检查沿用仓库动态 Skill 导入所用的 `--ignore-missing-imports` 参数；分别指定 `--platform win32` 与 `--platform linux`，两者均成功。修复代码哈希和命令结果见 [platform-regression.json](evidence/orca/platform-regression.json)。

[第二轮 CI](https://github.com/SUNHAOJUN22/TsaoDFT_skill/actions/runs/48004917090) 对提交 `738b9494f7ab49bba32138ec86e0e20988543388` 的 Python 3.11/3.12/3.13 完整检查、CodeQL 与依赖审计全部通过。Windows 通过了类型检查和前述 PowerShell 实进程回归，随后发现 5 项 fixture 编码/换行断言失败：Windows 默认文本写入会转换 LF 为 CRLF，未显式指定编码的 em dash 标签还会被写为本地编码。测试 fixture 已统一写为明确的 UTF-8 原始字节；新增一项显式 CRLF 回归，同时确认输入和输出的原始 SHA256、字节数与读取后字节完整保留。

这次 fixture 修复仅改变测试。两套适配器测试为 **200 passed**，联合 ORCA/PowerShell 回归为 **334 passed、4 skipped、2 subtests passed**；证据见 [windows-fixture-regression.json](evidence/orca/windows-fixture-regression.json)。完整远端检查以包含该修复的提交所关联的 Actions 结果为准。

## 实际准备与阻断检查

在没有 ORCA 的本机执行以下流程，输出目录为一个此前不存在的新目录：

```bash
python scripts/orca_validation.py prepare --out ../orca-prepared-platform-fixed
python scripts/orca_validation.py run --campaign ../orca-prepared-platform-fixed/campaign.json
python scripts/orca_validation.py assess --campaign ../orca-prepared-platform-fixed/campaign.json
```

观察到：

| 阶段 | 状态与输出 | CLI 退出码 |
|---|---|---:|
| prepare | 生成 30 份输入；30/30 预检通过；`BLOCKED_ENV`；执行状态 `NOT_RUN` | 0 |
| run | `BLOCKED`；引擎、精确版本、MPI 身份不可用；实际调用计数 0 | 2 |
| assess | `NOT_RUN`；30 个用例均缺少运行记录；没有数值比较或性能统计 | 2 |

没有创建实际 attempt 目录。这些记录确认了环境阻断路径与未执行状态。

## 完成的适配链路

| 层 | 实现 |
|---|---|
| 输入 | 元素/电子数/电荷与多重度、有限 Cartesian 坐标、内联/contained XYZ、方法/基组、任务、PAL 和每进程 maxcore、受限控制块、依赖文件哈希 |
| 输出 | 仅取最后一次调用；分开判断正常终止、SCF、优化、频率和基础设施故障；读取最终能量、梯度、坐标、3N 频率、S²、CPCM 与实际 MPI 数 |
| 单位 | 保留 Eh、Eh/bohr；共享合同使用 eV 与 eV/Å，力为负梯度 |
| HPC | Linux/Windows 绝对主驱动路径、内部 PAL、CPU/内存合同、已有签名审批、PowerShell 7 子进程目录及相对文件路径修复 |
| 证据桥接 | ORCA engine 身份、原始 `.engrad` 重解析/绑定/归档；未知实测资源保持 null，部分记录不能通过正式完整资格合同 |
| 分发 | Skill 路由、隔离安装运行依赖、schema 镜像、能力登记与中英文 README |

预检与解析测试覆盖成对 `#…#` 注释后的有效代码、紧凑 `*XYZ`/`*XYZFILE`、HF/KS 参考别名、支持的 PAL 简写、拒绝超范围任务、截断/非有限数据、前一作业成功与最后失败等边界。`OptFreq` 是内部任务名，实际输入写 `Opt Freq` 或 `TightOpt Freq`。

## 真实计算的下一阶段

[ORCA_REAL_VALIDATION.md](ORCA_REAL_VALIDATION.md) 给出了全部 30 个计算、公式、阈值、Linux/Windows 命令、每个 manifest 的审批签名绑定和所需原始产物。程序入口为 [orca_validation.py](../scripts/orca_validation.py)。

固定矩阵包含 6 次串行/PAL2 单点重复、1 次水解析梯度、18 次中心差分、1 次 B3LYP 水优化/频率、1 次 OH 开壳层梯度、1 次 CPCM 单点和 2 次真实负例。引擎等待时间累计预约为 2,460 秒及 2,640 core·s；这是预先规定的预算，不是实测耗时或预测。

目标站点安装并声明精确 ORCA/MPI 构建后，须重新准备新目录，沿用已有签名 manifest 合同执行。评估从原始输出重新计算结论；PAL2 缺少实际进程数、负例意外收敛、证据不完整等情况保持明确的失败或未定状态。完成计算矩阵后，仍须以具体版本、构建、平台和任务范围进入已有独立证据审查，才可申请相应范围的执行资格。
