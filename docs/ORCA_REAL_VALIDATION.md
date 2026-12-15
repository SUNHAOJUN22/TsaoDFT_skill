# ORCA 适配器与真实计算验证方案

本方案将 ORCA 的输入预检、执行、输出解析和真实数值验证连接到仓库已有证据体系。实现通过仓库测试后可登记为限定范围的 `L2_VALIDATED_ADAPTER`；真实 ORCA 的版本、构建、平台和具体计算任务须另有原始运行证据，不能从 L2 测试推定为 L3。

本次实现及本机验证结果见 [ORCA_ADAPTER_VALIDATION.md](ORCA_ADAPTER_VALIDATION.md)；其中真实 ORCA 状态为 `NOT_RUN`。

## 目录

1. [范围与当前状态](#1-范围与当前状态)
2. [运行环境与输入合同](#2-运行环境与输入合同)
3. [锁定的真实计算矩阵](#3-锁定的真实计算矩阵)
4. [解析、单位与数值验收](#4-解析单位与数值验收)
5. [执行与证据保存](#5-执行与证据保存)
6. [复用已有资格审查流程](#6-复用已有资格审查流程)
7. [审查清单与扩展边界](#7-审查清单与扩展边界)
8. [官方来源](#8-官方来源)

## 1. 范围与当前状态

### 1.1 本期支持域

- 平台为 **Windows 和 Linux**；macOS 不在本项目发布、执行或验收范围。
- 以普通 CPU 为基线，覆盖单点能、能量及梯度、几何优化、解析频率、限定范围的开放壳层算例、CPCM 水溶剂以及单节点串行/PAL2 一致性。
- 首轮真实验证使用 HF/UHF 和 B3LYP、def2-SVP。水的 B3LYP 优化/频率显式指定 `RIJCOSX def2/J DEFGRID3 TightSCF TightOpt Freq`，避免在比较中悄然改变积分近似、辅助基组或网格。
- 本期保留原始 `.hess`，**不宣称已经实现独立 Hessian 文件解析或 Hessian 数值认证**。频率选择字段从文本输出提取。
- CPU 运行不证明 GPU 可用性、GPU 数值等价或 GPU 加速；GPU 资格仍走现有独立证据合同。

`OptFreq` 是适配器内部任务名；实际 ORCA 输入使用 `Opt Freq` 或 `TightOpt Freq` 两个关键词，不使用单个 `OptFreq` 输入关键词。

### 1.2 状态必须由证据产生

本文是验证协议，不是计算完成报告。生成输入只建立 `prepared`；普通解析测试、手写输出片段、假可执行程序和 mock 测试只建立适配器行为证据。

在目标机器未发现可运行 ORCA、未提供完整安装，或尚无原始引擎输出时，真实计算状态保持 **`NOT_RUN`**；环境检查可另记 `BLOCKED_ENV` 及原因。不能预填绝对能量、实际频率、计算耗时、加速比或真实运行次数。后续报告从实际运行目录和哈希清单生成，成功和失败尝试均保留。

测试几何是 manifest 中显式定义的 **synthetic 人工测试几何**，用于可重复的软件与数值验证；它们不是实测分子结构，也不是已经得到的优化结构。电荷、多重度和模型由各测试用例明确规定，不从用户科研样品推断。

本协议中的步长、容差和计数是**预先规定的工程验收标准**，不是 ORCA 官方精度保证。修改标准须建立新协议/计划身份，并保留此前结果，不能看到失败后覆盖原标准。

## 2. 运行环境与输入合同

### 2.1 可执行文件与 MPI

ORCA 主驱动以单个进程启动，由它根据 `%pal nprocs N end` 调用并行模块。适配器解析得到可执行文件的绝对路径，使用参数数组执行；不通过 shell 拼接命令，不用 `mpirun -np N orca ...` 包裹主驱动。[S1]

Linux 使用与选定 ORCA 包匹配的 OpenMPI；Windows 使用匹配的 MS-MPI。MPI 版本以实际安装包要求为准，不能把某个教程里的版本号当作所有 ORCA 6.x 构建的通用要求。串行计算通过不证明并行环境通过。[S1–S2]

每次运行使用新的独立工作目录，禁止在 ORCA 安装目录运行，禁止复用上次计算的 `.gbw`、`.out`、`.engrad` 或 `.hess` 冒充本次结果。需要重启的未来流程须显式记录父运行及文件哈希，本期矩阵不依赖隐式重启。[S1–S2]

### 2.2 资源设置

`%maxcore` 为每个处理进程的 MB，且不构成总内存硬上限。记录 `nprocs`、`maxcore_mb` 和可用内存；按 `maxcore_mb × nprocs ≤ 0.75 × available_memory_mb` 预留空间。该 75% 建议来自官方故障排查章节；内存教程给出的约 80% 建议稍宽，本协议采用前者。[S3–S4]

不得把 ORCA 的 `%maxcore` 直接称为实测峰值内存。实测资源指标与申请值分别保存；未测到的峰值内存、进程 CPU 时间等字段为缺失/`null`，不能填零。

ORCA benchmark bridge 对未测得或无效的 `cpu_time_s`、`peak_host_memory_mb`、`io_bytes` 保留 `null`，列入 `missing_fields`，证据来源保持 `imported-unverified`。现有 canonical benchmark schema 对这些指标要求数值；在补齐实测前，生成的部分记录不能通过正式资格校验。本期不放宽该 schema 或性能语义门槛。

### 2.3 几何、电子数与模型身份

内联 `* xyz charge multiplicity` 坐标块需要结束标记。外部 `* xyzfile charge multiplicity filename` 是单行指令，不需要额外结束 `*`；XYZ 文件须作为输入依赖保存并计算哈希。[S5]

预检核查：原子数与元素、有限坐标、长度单位、整数电荷、正整数多重度、电子数与多重度奇偶性、方法及基组、明确的任务类型、资源设置，以及所有外部路径和文件。预检不得悄悄改电荷、自旋或方法以使输入通过。

def2 家族对 H–Kr 为全电子，对 Rb–Rn 自动使用 def2-ECP。当前若限定 H–Kr，超界输入应报告为“当前适配范围不支持/ECP 尚未完成资格验证”，不能说 ORCA 不支持该元素，也不能按全电子结果推断使用 ECP 后的电子数量。[S6]

全电子 HF/DFT 验证须固定几何、元素/顺序、电荷/多重度、方法、基组、辅助基组、积分近似、网格、收敛阈值、溶剂和修正项。串行与 PAL2 的执行输入因 `%pal` 不同而有不同文件哈希；另保存排除已声明资源差异后的科学模型身份，不能覆盖原始输入哈希来制造“相同输入”。正式资格比较遵循现有合同的身份规则。

## 3. 锁定的真实计算矩阵

所有运行均保留实际输入与输出。本表“次数”是计划调用数量，不是已经运行的事实。负例也调用真实 ORCA；mock 故障注入另属适配器测试。

| 用例 | 锁定计算 | 计划次数 | 验收目的与门槛 |
|---|---|---:|---|
| W-GRAD | 非平衡 synthetic H₂O；电荷 0、多重度 1；HF/def2-SVP `EnGrad` | 1 | 取得有限总能量和 9 个梯度分量；原子数、顺序、单位完整；正常终止与 SCF 收敛均成立。 |
| W-FD | W-GRAD 同一几何，对 9 个笛卡尔坐标分别作 ±h 位移；HF/def2-SVP SP；`h = 10⁻³ bohr` | 18 | 中心差分梯度与 W-GRAD 比较，最大分量绝对偏差不超过 `5 × 10⁻⁵ Eh/bohr`。位移与 SCF 阈值在准备阶段锁定。 |
| W-SERIAL | 固定 H₂O 几何；HF/def2-SVP SP，串行 | 3 | 三次独立目录、相同模型、正常收敛；形成 CPU 串行重复基线。 |
| W-PAL2 | 与 W-SERIAL 相同科学模型；HF/def2-SVP SP，`%pal nprocs 2 end` | 3 | 验证真实并行调用；每个合格重复的能量与串行基线差值绝对值不超过 `10⁻⁷ Eh`；全部重复通过才比较耗时。 |
| W-OPTFREQ | synthetic H₂O；`B3LYP def2-SVP RIJCOSX def2/J DEFGRID3 TightSCF TightOpt Freq` | 1 | 优化成功、SCF 收敛、频率列表完整、最终结构保存；非线性水分子 9 个模中平动/转动为近零，3 个振动模为正；保存原始 `.hess`。 |
| OH-UHF | synthetic OH 自由基；电荷 0、多重度 2；UHF/def2-SVP `EnGrad` | 1 | 验证开放壳层输入、SCF、能量和 6 个梯度分量；保存实际 `⟨S²⟩`、理想值及偏差。双重态理想值为 0.75，实际值必须读取输出，不能强填 0.75。 |
| W-CPCM | 固定 H₂O；HF/def2-SVP SP，`CPCM(Water)` | 1 | 输入/输出确认 CPCM 水溶剂已启用；取得包含该模型的最终总能量；不以未经论证的能量变化方向作唯一判据。 |
| NEG-SCF | 非平衡 synthetic H₂O；HF/def2-SVP，SCF `MaxIter 1` | 1 | 预期触发 SCF 未收敛，验证不能将存在能量或进程退出直接当作成功；若意外收敛则负例未形成，不能伪报“正确拦截”。 |
| NEG-OPT | 非平衡 synthetic H₂O；`B3LYP def2-SVP RIJCOSX def2/J DEFGRID3 TightSCF TightOpt`，几何 `MaxIter 1` | 1 | 预期触发几何未收敛；即使存在正常终止标记也必须拒绝优化成功。若实际已收敛，应如实报告负例不适用。 |

该矩阵共计划 **30 次真实 ORCA 调用**。实际启动次数、完成次数、通过次数、预期失败次数分别统计；环境阻断、未启动和依赖阻断不计为已运行。若矩阵实现或重试增加调用，以版本化 manifest 和实际记录为准。

版本 `tsao-orca-real-validation-30-v1` 为每个进程设置硬超时，整个计划累计预约上限为 **2,460 秒（41 分钟）与 2,640 core·s（约 0.733 core·h）**。这是引擎等待时间的累计预算，不含准备、哈希和超时清理开销，不是测得耗时或性能预测。普通用例单次 60 秒，OH 和 CPCM 各 120 秒，优化/频率 600 秒；串行申请 2 GB、PAL2 申请 4 GB，`%maxcore` 均为每进程 512 MB。超时后的进程树清理另设 15 秒等待；它不将计算预算延长为新的尝试。重试仍计入累计预约，超过上限须建立新的计划并重新审查。

HF 水梯度用于检查数值管线与单位，B3LYP 水优化/频率用于覆盖本项目 DFT 任务。两者不相互替代：HF 成功不能声明 B3LYP 频率任务已通过，水/OH 成功也不能声明所有过渡金属、ECP 或激发态任务已通过。

## 4. 解析、单位与数值验收

### 4.1 独立判断四类状态

至少区分：进程返回状态、正常终止、SCF 收敛、几何收敛。请求频率时另检查频率阶段及列表完整性。ORCA 官方明确说明，几何优化耗尽循环也可能正常终止，因此正常终止不能替代几何收敛判据。[S7]

单点/梯度成功须同时满足进程成功、正常终止、SCF 收敛和所需观测量完整。优化成功还须有明确的优化收敛记录；`Opt Freq` 还须完成所请求的频率步骤。最终作业的失败状态优先于文件中更早的成功记录；不能从追加输出的前一个作业提取能量而接受最后一个失败作业。

`FINAL SINGLE POINT ENERGY` 与中间 SCF 能量分开处理。溶剂和其他修正可能改变最终能量，不能用第一个 `Total Energy` 代替最终任务结果。[S8–S9]

解析器 1.1 同时识别带行号和不带行号的输入回显结束标记，并保留完整版本后缀。可对照 cclib 归档的 [ORCA 5.0.3](https://github.com/cclib/cclib-data/blob/fe0f0f7fa4a36e3693a6ec36c5ce6250627bd7cf/ORCA/ORCA5.0/1177.out)、[6.0.1-f.3](https://github.com/cclib/cclib-data/blob/fe0f0f7fa4a36e3693a6ec36c5ce6250627bd7cf/ORCA/ORCA6.0/commercial_version.out) 和 [6.1.1](https://github.com/cclib/cclib-data/blob/fe0f0f7fa4a36e3693a6ec36c5ce6250627bd7cf/ORCA/ORCA6.1/1509.out) 日志核对格式。这些样本包含支持域以外的选项，解析器保留观测值并拒绝整体验收。回放日志不计入本地引擎运行次数。

### 4.2 梯度、力和单位

- `.engrad` 中能量单位为 Hartree（Eh）；梯度为 `Eh/bohr`，顺序为第 1 个原子的 x/y/z，再到第 2 个原子，直到 N 个原子。[S7]
- **梯度是能量对坐标的导数；力等于梯度的负值。** 输出 `forces` 时须先执行 `F = −∇E`，不能把原始梯度直接命名为力。
- 转为统一合同的 `eV/Å` 时，`F[eV/Å] = −g[Eh/bohr] × hartree_to_eV / bohr_to_angstrom`；使用仓库既有转换常数并记录其来源/版本，禁止仅换字段单位标签而不换数值。
- W-FD 的分母使用 bohr。如果输入坐标为 Å，实际位移为 `h × bohr_to_angstrom` Å；比较时仍回到 `Eh/bohr`。9 个坐标全部测试，避免平面水的某些零梯度掩盖换算或符号错误。

将力导入正式 benchmark 记录时，bridge 重新读取原始输出及同目录 `.engrad`，校验 SHA256、完整性、原子数/顺序/坐标、能量、单位和完整 3N 个分量，并把 `.engrad` 纳入工件清单。只保存 main `.out` 的摘要或 parser JSON 不足以认证力；缺失、改写、越界或符号链接替代的梯度文件均不能获得接受状态。只有原子数和能量、没有原子/坐标尾段的简化 `.engrad` 可供解析查看，但不满足此 bridge 的原子身份绑定要求。

中心差分为 `gᵢ(FD) = [E(R+h eᵢ) − E(R−h eᵢ)]/(2h)`。先确认所有 18 个位移计算独立通过，再取最大分量偏差。缺少任何一侧、SCF 未收敛、文件哈希不符或数值非有限均不得进入差分。能量解析容差与差分容差分别记录。

### 4.3 频率与开放壳层

官方频率输出含全部 3N 个模，孤立非线性分子的平动/转动通常被投影到零；这些零值不证明 Hessian 数值准确。水的最小值验收检查 3 个真实振动模为正，不能仅统计“输出里有频率”。小负频、显著虚频和不完整列表分别保留供审查，不能删除负值后宣布通过。[S10]

OH 的 `⟨S²⟩` 从实际输出解析，双重态理想值为 `S(S+1) = 0.75`。UHF/UKS 允许自旋污染；“多重度写为 2”不证明实际 `⟨S²⟩` 等于 0.75。本期报告实际偏差，并按锁定 manifest 中是否有明确阈值决定技术验收，不把解析成功夸大为一般开放壳层科学资格。[S11–S12]

### 4.4 数值一致性先于性能

串行/PAL2 的每个有效重复先通过模型身份和 `|ΔE| ≤ 10⁻⁷ Eh` 门槛，再计算耗时统计。输出中明确记录的 MPI 进程数若与计划不符，该次运行标记为 `FAILED`，不得进入耗时比较。报告至少包含各次墙钟时间、中位数及离散性、失败次数；禁止只选最快的一次。

PAL2 还必须在实际运行输出中观察到 `observed_mpi_processes: 2`；输入 echo、计划式文字和单独的 `%pal` 设置不能替代该观察。当前运行行语法依据公开的 ORCA 6.0.0 原始输出核对 [S15]；其他版本没有匹配到实际计数时保留 `null`，用例为 `INCONCLUSIVE`，不输出并行计时结论。对确切 6.1 构建仍须保存本机原始输出。

PAL2 在小分子上可能因启动、MPI 和 I/O 开销更慢。本协议验证执行和数值一致性，**不保证加速**。实测没有改善时保留原结果，不能调整样本或计时范围制造正加速比。仅有墙钟与请求核心数时，可另报清楚标注的“请求核心数 × 墙钟时间”估算，不得称为实测进程 CPU 时间。

## 5. 执行与证据保存

### 5.1 三阶段接口

`scripts/orca_validation.py` 提供 `prepare`、`run`、`assess` 三个阶段：准备阶段冻结输入及计划；运行阶段调用外部 ORCA 并保存证据；评估阶段只读取已有证据，计算逐项结果。固定执行脚本、解析器和输入的内容哈希，后续修改须重新准备计划。准确选项以各子命令 `--help` 为准。

Linux 从仓库根目录使用：

```bash
python scripts/orca_validation.py prepare \
  --out /data/orca-validation/site-linux-001 \
  --orca-executable /opt/orca-version/orca \
  --engine-version EXACT_INSTALLED_VERSION \
  --mpi-identity EXACT_MATCHING_OPENMPI_BUILD

# 完成下述 manifest 审查与签名后，再执行这两步。
python scripts/orca_validation.py run \
  --campaign /data/orca-validation/site-linux-001/campaign.json
python scripts/orca_validation.py assess \
  --campaign /data/orca-validation/site-linux-001/campaign.json
```

Windows PowerShell 从仓库根目录使用。生成的独立 `job.ps1` 沿用仓库已有的 PowerShell 7 要求；下面的 Python runner 自己设置子进程工作目录，不依赖执行该脚本：

```powershell
py -3 scripts/orca_validation.py prepare `
  --out 'D:\ORCA-evidence\site-windows-001' `
  --orca-executable 'C:\ORCA-version\orca.exe' `
  --engine-version EXACT_INSTALLED_VERSION `
  --mpi-identity EXACT_MATCHING_MSMPI_BUILD

# 完成下述 manifest 审查与签名后，再执行这两步。
py -3 scripts/orca_validation.py run `
  --campaign 'D:\ORCA-evidence\site-windows-001\campaign.json'
py -3 scripts/orca_validation.py assess `
  --campaign 'D:\ORCA-evidence\site-windows-001\campaign.json'
```

路径与大写版本占位符需替换为站点实际安装值；版本应精确到实际输出的补丁版本，例如输出为何值就记录何值。准备阶段只读取可执行文件身份，不擅自用 `orca --version` 启动科学程序。还没有安装时，可直接运行 `python scripts/orca_validation.py prepare --out ./orca-prepared-001`；它会生成全部输入和 pending manifest，并记录环境阻断、`engine_invocations: 0` 与真实状态 `NOT_RUN`。之后安装引擎需使用新目录重新准备。

准备目录包含 `campaign.json`、30 份 `cases/<case-id>/job.inp`、输入预检报告、`manifest.json`、pending 作业脚本，以及追加写入的 `attempts/` 和 `reports/`。`run --case water-sp-serial-r1` 可先执行一个已审查用例；之后对剩余用例逐一运行。已经产生 attempt 后直接重跑整个批次会超过固定预算；工具不会覆盖或自动跳过旧尝试。

**执行授权沿用仓库现有的签名 manifest 合同。** 准备阶段将每份 manifest 留为 `approval: pending`。审查人核对模型、30 次计划、资源上限、可执行身份与输入哈希后，仅更新 `approval`、`approval_public_key`、`approval_attestation` 三个字段。公钥放在 campaign 根目录内，以相对路径引用；私钥留在审查人控制的环境中。签名的 `scope` 必须为 `execute-reviewed-manifest`、`decision` 为 `approved`，并绑定 `shell_contract.manifest_sha256()` 得到的完整 manifest 摘要、候选 ID 和方法身份摘要；合同细节见 [SCIENTIFIC_BOUNDARIES.md](SCIENTIFIC_BOUNDARIES.md#execution-manifest-review-identity)。只把状态改成 `approved`、使用 `not_required` 或测试临时密钥都不构成真实执行审查。

签名前先设置 `approval: approved` 和 `approval_public_key`，再根据最终 manifest 生成以下 `binding`；`approval_attestation` 本身不计入 manifest 摘要。`sha256_object`、`canonical_json` 与签名校验均使用现有 `shell_contract.py`，不以普通 JSON 文件字节哈希替代规范化合同摘要。

| 执行签名 binding 字段 | 此协议中的取值 |
|---|---|
| `manifest_sha256` | `shell_contract.manifest_sha256(manifest)` |
| `benchmark_plan_id` | `null`；本协议未启用 acceleration plan |
| `candidate_id` | `manifest["job_id"]`，即用例 ID |
| `method_fingerprint_digest` | `shell_contract.sha256_object({"method_fingerprint_id": manifest["method_fingerprint_id"]})` |

执行签名还须含身份、签名 ID、有效期、公钥指纹与 Ed25519 签名。它与第 6 节性能审查的 `scoped-performance-evidence` 签名范围不同，不能混用 schema 或审查决定。

`run` 会在任何进程启动前验证本批所有 manifest，并在逐项启动前再次检查身份与签名。`assess` 重新解析原始文件，输出逐项 `PASS`/`FAILED`/`INCONCLUSIVE`，缺少运行时为 `NOT_RUN`；所有结果仍保留 `scientific_acceptance: PENDING`、`performance_qualification: UNQUALIFIED`。三次重复的耗时统计只作现场描述，串行与 PAL2 输入哈希不同，不被自动包装为正式加速资格。

### 5.2 每次运行的最小证据

1. 输入 `.inp`、依赖 `.xyz`、准备阶段 manifest、方法身份及全部输入 SHA256。
2. 原始 stdout/`.out`、stderr/`.err`、返回码/异常，以及该任务生成的 `.engrad`、`.hess`、最终 `.xyz` 等文件。
3. 实际 argv、工作目录、UTC 起止时间、单调时钟测量的墙钟时长、超时状态及资源请求。
4. ORCA 可执行文件绝对路径与 SHA256、原始输出中的版本、操作系统及 CPU/并行运行环境。
5. 解析器/执行脚本所在提交或内容哈希、逐项断言、observed/expected/tolerance、输出文件 SHA256 清单。

`.gbw` 等可能较大的原始运行产物保留在受控计算证据目录；归档策略须显式记录，不能默默丢失重启和版本溯源所需文件。引擎安装包、许可证、密钥及其他凭据不复制到仓库。[仓库 `AGENTS.md`]

每个运行有唯一身份。失败后再次运行使用新 attempt 身份和新目录，不覆写旧输入输出。评估程序核查文件内容与清单，拒绝缺失、篡改、混用旧目录或不完整记录；`prepared`、`completed`、`validated` 和 `accepted` 保持独立。

评估还将每份运行收据与原始 run report 保存的 `receipt_sha256` 对照，阻止单独修改退出码、计时或其他收据字段后继续接受。该检查验证本地记录的相互一致性；本地 run report 不是独立签名证据，其真实性仍须由第 6 节的证据包审查确认。

## 6. 复用已有资格审查流程

本方案不建立第二套性能资格框架。ORCA 解析结果接入现有 `engine-parser-result.schema.json` 与确定性桥接路径，benchmark 记录继续遵循 `benchmark-result.schema.json`。原始输入、方法、引擎构建和硬件身份缺失时保留 `missing_fields`，不能自行补齐成已核实事实。

已有工具入口：

- `skills/tsao-dft-hpc-provenance/scripts/import_benchmark_evidence.py`：按权威合同导入运行证据，保留失败尝试。
- `skills/tsao-dft-hpc-provenance/scripts/qualify_performance_evidence.py`：检查单计划隔离、身份/观测量完整性、数值等价、重复次数和正式签名审查。
- `skills/tsao-dft-hpc-provenance/scripts/verify_evidence_bundle.py`：独立检查发布后的内容寻址证据包。
- `skills/tsao-dft-hpc-provenance/templates/review-attestation.schema.json`：沿用既有 Ed25519 审查合同。

详细流程见 [performance-evidence-and-qualification.md](../skills/tsao-dft-hpc-provenance/references/performance-evidence-and-qualification.md)。科学状态沿用 [DFT_VALIDATION_LADDER.md](DFT_VALIDATION_LADDER.md)，能力等级沿用 [ENGINE_SUPPORT_MATRIX.md](ENGINE_SUPPORT_MATRIX.md)。

签名审查必须绑定 reviewer 身份、策略、计划、候选、证据根哈希及有效期。普通 `approved` 字段、作者自行写出的评语和未签名 YAML 不能代替独立签名审查；本工具不替审查人签署接受决定。

**运行矩阵通过不会自动把顶层 ORCA 能力改为 L3。** `scoped L3` 性能资格也不自动修改公共能力等级。只有实际版本/构建/平台/站点/任务范围的完整证据满足既有合同、完成独立审查并显式登记，才能按该范围声明 L3；Linux 的记录不能替代 Windows，串行的记录不能替代 MPI，CPU 的记录不能替代 GPU。

## 7. 审查清单与扩展边界

独立审查直接读取原始产物和 manifest，至少检查以下问题：

- 30 次计划调用是否与实际 started/completed/accepted/expected-failure 数量分别对应，是否有被丢弃的失败尝试。
- 输入是否冻结，synthetic 几何是否明确标识，电荷/自旋/方法及资源变化是否有记录。
- 梯度单位、分量顺序、力的负号和 Å/bohr 位移换算是否经 9 坐标差分验证。
- 是否将正常终止误认为优化收敛，是否把前一个作业成功用于掩盖最后一个作业失败。
- W-OPTFREQ 是否同时完成优化和频率，原始 `.hess` 是否存在；报告是否误称已独立解析 Hessian。
- 开放壳层是否记录实际 `⟨S²⟩`，CPCM 是否确实启用，是否混用了未经审查的修正/模型。
- 串行/PAL2 是否各有三次合格重复，性能计算是否在数值等价通过后进行，是否如实报告没有加速的情况。
- 证据包、签名和公共能力登记是否遵循既有资格流程。

TS/IRC、NEB、激发态、ECP/重元素、显式溶剂、多节点、GPU、数值频率及 Hessian 独立解析可后续逐项扩展。每次扩展增加对应任务合同、真实算例、负例及作用域登记，不用本期水/OH 结果笼统覆盖。

## 8. 官方来源

S1–S14 为 FACCTs 官方 ORCA 6.1 手册或教程；S15 为超算设施公开的 ORCA 6.0.0 原始运行示例。检索日期为 2026-12-08。实现/验收仍须保存实际安装的完整版本与构建身份，文档版本不能替代运行版本。

| 编号 | 官方页面 | 用途 |
|---|---|---|
| S1 | [Parallel and Multi-Process Runs](https://www.faccts.de/docs/orca/6.1/manual/contents/essentialelements/parallel.html) | 主驱动启动、完整路径、PAL、OpenMPI/MS-MPI、独立工作目录。 |
| S2 | [Installing ORCA](https://www.faccts.de/docs/orca/6.1/tutorials/first_steps/install.html) | 安装验证、匹配 MPI、串行与并行独立验证。 |
| S3 | [Troubleshooting Problems in ORCA](https://www.faccts.de/docs/orca/6.1/manual/contents/quickstartguide/troubleshooting.html) | `%maxcore` 每进程含义、75% 内存建议、引擎错误分类。 |
| S4 | [Memory Settings](https://www.faccts.de/docs/orca/6.1/tutorials/first_steps/memory.html) | 内存请求不是严格上限、OOM 示例。 |
| S5 | [Input of Coordinates](https://www.faccts.de/docs/orca/6.1/manual/contents/essentialelements/coordinates.html) | inline XYZ 与外部 XYZ 的语法及单位。 |
| S6 | [Basis Sets](https://www.faccts.de/docs/orca/6.1/manual/contents/essentialelements/basisset.html) | def2 全电子和 ECP 元素边界。 |
| S7 | [Geometry Optimizations](https://www.faccts.de/docs/orca/6.1/manual/contents/structurereactivity/optimizations.html) | 正常终止与优化收敛区别、`.engrad` 能量/梯度格式。 |
| S8 | [Input and Output](https://www.faccts.de/docs/orca/6.1/tutorials/first_steps/input_output.html) | SCF 和最终能量输出。 |
| S9 | [Implicit Solvation](https://www.faccts.de/docs/orca/6.1/manual/contents/essentialelements/solvationmodels.html) | CPCM/SMD 输入、模型输出及能量修正。 |
| S10 | [Vibrational Frequencies](https://www.faccts.de/docs/orca/6.1/manual/contents/structurereactivity/frequencies.html) | Freq、3N 频率、平动转动投影、虚频解释。 |
| S11 | [Wavefunction Types](https://www.faccts.de/docs/orca/6.1/manual/contents/modelchemistries/hftype.html) | RHF/RKS、UHF/UKS 与多重度。 |
| S12 | [Single Point Energies](https://www.faccts.de/docs/orca/6.1/tutorials/prop/single_point.html) | 自旋污染与 `⟨S²⟩` 输出。 |
| S13 | [Vibrational Spectroscopy](https://www.faccts.de/docs/orca/6.1/manual/contents/spectroscopyproperties/vibrations.html) | `.hess` 内容与后续可扩展范围。 |
| S14 | [Basic Calculation Settings](https://www.faccts.de/docs/orca/6.1/manual/contents/essentialelements/basics.html) | SP、EnGrad、Opt 等任务关键词。 |
| S15 | [IT4Innovations ORCA](https://docs.it4i.cz/en/docs/software/chemistry/orca) | ORCA 6.0.0 原始输出中的实际 MPI 进程数行；不是本项目执行记录。 |
