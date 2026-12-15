# TsaoDFT Skill

**从计算输入到可复核的 DFT 结果。** 用 Python 检查分子和晶体结构，判断日志里最后一次计算是否收敛，再把经过核对的能量、梯度或势垒用于动力学分析和模型训练。电子结构计算由你配置的外部引擎完成。

[English](README_EN.md) · [安装](#安装完整环境) · [按任务选工具](#按任务选工具) · [引擎支持矩阵](docs/ENGINE_SUPPORT_MATRIX.md) · [验证](#验证与发布) · [引用](CITATION.cff) · [MIT](LICENSE)

[0.4.0-alpha.2](VERSION) · [PEP 440 版本 0.4.0a2](pyproject.toml) · Python 3.11+ · Windows / Linux

## 先读一份计算日志

下载或克隆仓库，在根目录执行下面一条命令。只需 Python 标准库，无需安装 ORCA。Windows 使用 Python 启动器时，可将 `python` 换成 `py -3.12`。

```bash
python skills/tsao-dft-researcher/scripts/parse_orca.py skills/tsao-dft-researcher/tests/fixtures/orca/optfreq.txt --task optfreq --json
```

[示例文件](skills/tsao-dft-researcher/tests/fixtures/orca/optfreq.txt)模拟了水分子的几何优化与频率计算。所有随仓示例均为合成测试数据。命令读文件、输出 JSON，退出码为 `0`。先核对这四项。

| 字段 | 示例返回值 | 如何解读 |
|---|---|---|
| `source_complete` | `true` | 已读完整文件，可用 `source_sha256` 核对原始字节 |
| `geometry_converged` | `true` | 最后一次计算明确报告几何收敛 |
| `frequency_complete` | `true` | 三个原子对应九个模式，`frequency_cm1` 保存完整列表 |
| `parser_accepted` / `scientific_acceptance` | `true` / `PENDING` | 文件满足解析要求。结构是否为目标极小值，还要检查振动模式与计算方法 |

**试一次失败路径。** 把命令中的 `optfreq.txt` 改成 `sp.txt`，保留 `--task optfreq`。单点能样例也有正常终止标志，但没有优化收敛记录和频率表。退出码应为 `2`，`parser_acceptance_reasons` 会列出缺项。这也是排查真实作业时首先要看的字段。

![分子和晶体结构到计算记录的概念图](docs/assets/readme-vnext/hero.zh-CN.svg)

**AI图像声明** · AI-GENERATED CONCEPTUAL ILLUSTRATION。封面为合成概念图，图中表面不表示实际计算得到的轨道或电子密度。[图件来源与 SHA-256](docs/assets/readme-vnext/artwork-provenance.json)

## 安装完整环境

结构检查、回归建模和软件验收使用仓库脚本及其依赖。下面以 Python 3.12 为例。3.11 或 3.13 用户请同步调整解释器和[约束文件](constraints/)。运行依赖列在 [requirements.txt](requirements.txt)，开发环境另含测试和静态检查工具。

**Linux**

```bash
python3.12 -m venv ../tsao-dft-env
. ../tsao-dft-env/bin/activate
python -m pip install -c constraints/py312.txt -r requirements-dev.txt
python -m pip check
```

**Windows PowerShell**

```powershell
py -3.12 -m venv ..\tsao-dft-env
& ..\tsao-dft-env\Scripts\Activate.ps1
python -m pip install -c constraints/py312.txt -r requirements-dev.txt
python -m pip check
```

若 PowerShell 限制激活脚本，可直接用 `..\tsao-dft-env\Scripts\python.exe` 代替后续命令中的 `python`。命令行工具可独立运行。想把分子计算模块安装到 Codex 项目时，先预览目标目录。

```bash
python scripts/install.py --agent codex --scope project --skill tsao-dft-researcher --dry-run
```

确认安装位置后去掉 `--dry-run` 即可复制文件。需要其他模块时可用 `python scripts/install.py --list` 查看名称。

## 按任务选工具

| 你手头有什么 | 建议入口 | 先检查什么 |
|---|---|---|
| 分子 XYZ、晶胞或吸附构型 | [结构准备](skills/tsao-structure-prep/) | 原子顺序、过近接触、周期边界。电荷和多重度需另行指定 |
| Gaussian 或 ORCA 输入与输出 | [分子计算](skills/tsao-dft-researcher/) | 方法、基组、最后一次作业、SCF 和几何收敛、振动模式 |
| VASP、Quantum ESPRESSO 或 CP2K 计算 | [周期材料](skills/tsao-periodic-dft-materials/) | 赝势、截断、k 点、磁态及待比较性质的收敛性 |
| 多步骤研究计划 | [研究设计](skills/tsao-dft-suite/) | 明确目标量、计算方法、依赖顺序和预算 |
| 本地、Slurm 或 PBS 作业 | [作业与溯源](skills/tsao-dft-hpc-provenance/) | 运行目录、审批、退出码和原始文件哈希 |
| 反应势垒表 | [动力学](skills/tsao-dft-kinetics-multiscale/) | 反应分子数、标准态、单位和路径简并度 |
| DFT 标注数据或候选池 | [机器学习与主动学习](skills/tsao-dft-ml-active-learning/) | 按独立物理对象分组，防止同源构象跨训练集与测试集 |
| 催化反应路径 | [催化专项](skills/tsao-dft-catalysis-profile/) | 按适用范围显式启用，逐一核对自旋态、过渡态与路径端点 |

### 引擎适用范围

支持级别按具体任务划分。`L0_REFERENCE` 提供方法资料，`L1_HANDOFF` 提供结构化交接，`L2_VALIDATED_ADAPTER` 表示适配器有软件回归测试，`L3_EXECUTION_TESTED` 需要给定引擎版本、硬件和站点的真实运行记录。仓库不分发商业引擎、许可证或受限赝势。

- **ORCA 5/6** 适配器为 L2。输入支持 H–Kr 全电子、笛卡尔坐标的 HF/DFT 单作业，涵盖 SP、EnGrad、Opt、Freq 和 OptFreq。输入写作 `Opt Freq`，解析器使用 `--task optfreq`。梯度任务需同时传入 `--engrad job.engrad`，核对原子次序、能量与坐标。ECP、TS/IRC、TDDFT 和组合任务超出此适配器范围。[30 次真实计算验证方案](docs/ORCA_REAL_VALIDATION.md)的执行状态为 `NOT_RUN`。
- **Gaussian** 有独立的[输入预检](skills/tsao-dft-researcher/scripts/preflight_gaussian_input.py)和[日志解析](skills/tsao-dft-researcher/scripts/parse_gaussian.py)。共享模块 [engine_parser_contract.py](skills/tsao-dft-hpc-provenance/scripts/engine_parser_contract.py) 是 Python API，没有 `--engine gaussian` 命令行入口。
- **VASP、QE 和 CP2K** 仅提取已覆盖的输出字段。遇到拼接日志时检查末次作业，尤其要区分电子收敛和离子收敛。`source_complete=false` 表示哈希仅覆盖已读部分。

![从输入到结果审查的四个阶段，流程示意](docs/assets/atlas-v2/architecture-zh.svg)

## 用示例核对结果

以下命令在仓库根目录运行。写文件的示例使用 `../tsao-dft-demo`，首次运行请选择空目录。真实项目应为每次运行单独建目录并保留原文件。

<details>
<summary>检查水分子坐标、Gaussian 输入和 VASP 输出</summary>

```bash
python skills/tsao-structure-prep/scripts/inspect_xyz.py skills/tsao-structure-prep/examples/geometry-audit/water.xyz --backend cell-list --json
python skills/tsao-dft-researcher/scripts/preflight_gaussian_input.py skills/tsao-dft-researcher/tests/fixtures/preflight.gjf --json
```

水分子最短原子间距约为 0.910922 Å。`heuristic_bonds` 是几何推断，不能据此确定化学键级。Gaussian 样例的 `charge` 为 0，`multiplicity` 为 1。

```bash
python skills/tsao-periodic-dft-materials/scripts/preflight_vasp.py skills/tsao-periodic-dft-materials/examples/engine-adapters/vasp --json
python skills/tsao-periodic-dft-materials/scripts/parse_vasp.py skills/tsao-periodic-dft-materials/examples/engine-adapters/vasp/OUTCAR
```

VASP 示例返回 `electronic_converged=true` 与 `ionic_converged=false`。若目标是优化结构，应先查明离子步的终止原因。

</details>

<details>
<summary>从势垒表计算速率和给定误差范围</summary>

```bash
python skills/tsao-dft-kinetics-multiscale/scripts/eyring_rates.py skills/tsao-dft-kinetics-multiscale/examples/catalysis/barriers.csv --temperature 298.15 --out ../tsao-dft-demo/rates.csv
python skills/tsao-dft-kinetics-multiscale/scripts/propagate_barrier_uncertainty.py --barrier 15 --uncertainty 1 --temperature 298.15 --molecularity 2 --standard-state '1 M' --barrier-standard-state '1 M' --activity-convention 'a=c/c0'
python skills/tsao-dft-researcher/scripts/validate_uncertainty_budget.py skills/tsao-dft-researcher/templates/uncertainty-budget.yaml
```

`rates.csv` 中 R1 为一级反应，约 62.83 s⁻¹。R2 为二级反应，约 0.795 M⁻¹·s⁻¹。两者单位不同。第二条命令在相同标准浓度下传播 ±1 kcal/mol 的给定势垒范围。最后的预算模板采用 `report_separately`，保留各分量。

</details>

<details>
<summary>用 12 条记录训练 Ridge 基线，另从 5 个候选中选出 3 个</summary>

```bash
python skills/tsao-dft-ml-active-learning/scripts/train_ridge_baseline.py skills/tsao-dft-ml-active-learning/examples/dft-baseline/dataset.csv --features descriptor_1,descriptor_2 --target target --group parent_id --alpha 1 --solver auto --out-dir ../tsao-dft-demo/ridge
python skills/tsao-dft-ml-active-learning/scripts/select_active_learning_batch.py skills/tsao-dft-ml-active-learning/examples/active-learning/pool.csv --batch-size 3 --out ../tsao-dft-demo/selected.csv
```

第一条命令把预测写入 `ridge/predictions.csv`，把分组哈希与训练集标准化参数写入 `ridge/model-card.json`。模型初始状态为 `UNQUALIFIED`。第二条命令读取另一份已给出不确定度的候选池，按组取最高分，得到 `b1`、`a1`、`c1`。不确定度需有限且非负，源表与结果文件必须分开。它不会自动提交 DFT 作业。

</details>

## 验证与发布

先检查仓库完整性，再用两组快速回归检验 ORCA 日志解析和候选筛选。

```bash
python scripts/final_acceptance_preflight.py --root . --json
python -m pytest -q tests/test_orca_parser.py skills/tsao-dft-ml-active-learning/tests/test_streaming_workflows.py
```

完整软件验收要求 **29/29** 项通过。总语句和分支覆盖率分别要求 ≥90% 与 ≥80%，六个核心模块分别要求 100% 与 ≥95%。

```bash
python scripts/quality_gate.py --report-dir ../tsao-dft-acceptance
```

查看新生成的 `quality-run-acceptance.json`。`SOFTWARE_GATES_PASSED` 记录此次完整检查。`release-acceptance.json` 中的 `SOFTWARE_PREFLIGHT_READY` 和旧版 `SOFTWARE_ACCEPTANCE_READY` 均只表示预检状态。[CI](.github/workflows/ci.yml) 单独运行 Linux 三个 Python 版本、Windows `scripts/quality_gate.ps1`、依赖审计、SBOM 和 CodeQL。外部引擎缺少可核查的真实运行证据时保持 `EXTERNAL_HOLD`。

<details>
<summary>单独检查数学说明、基准规则和软件预检报告</summary>

```bash
python scripts/validate_readme_math.py
python scripts/validate_benchmark_contract.py --json
python scripts/validate_compute_qualification.py --json
python scripts/capture_compute_contract_evidence.py --out ../tsao-dft-demo/compute-contract-evidence.json --json
python scripts/build_release_acceptance.py --out ../tsao-dft-demo/release-acceptance.json --json
```

</details>

[更新记录](CHANGELOG.md) · [架构](docs/ARCHITECTURE.md) · [验收说明](README_ACCEPTANCE.md) · [贡献指南](CONTRIBUTING.md) · [报告安全问题](SECURITY.md)

## 数理核心

<details>
<summary>展开方法、方程、单位和适用条件</summary>

### A. Kohn–Sham 方法身份：外部引擎合同

$$
\hat H_{\mathrm{KS}}[\rho]\psi_i(\mathbf r)=\varepsilon_i\psi_i(\mathbf r),
\qquad \rho(\mathbf r)=\sum_i f_i|\psi_i(\mathbf r)|^2.
$$

$$
E[\rho]=T_s[\rho]+\int v_{\mathrm{ext}}(\mathbf r)\rho(\mathbf r)\,d\mathbf r
+E_H[\rho]+E_{\mathrm{xc}}[\rho]+E_{\mathrm{II}}.
$$

这些是电子结构方法的定义，仓库没有实现 Kohn–Sham 求解器。轨道 $\psi_i$、占据 $f_i$、密度 $\rho$ 及能量泛函需由声明方法的真实外部引擎给出。[方法指纹校验](skills/tsao-dft-suite/scripts/validate_method_fingerprint.py)固定泛函、基组/赝势、色散、自旋、网格和容差，防止不同模型的数值静默混用。

$$
\mathbf F_I=-\frac{\partial E}{\partial\mathbf R_I},
\qquad A=\frac1{\Omega_{\mathrm{BZ}}}\int_{\mathrm{BZ}}A(\mathbf k)\,d\mathbf k
\approx\sum_{\mathbf k}w_{\mathbf k}A(\mathbf k).
$$

力是每个原子的三分量量；Brillouin 区权重按给定归一化约定记录。能量、力、压力和应力不能互换：QE 的 `Total force`、`P=` 以及 CP2K `Max. gradient` 是标量，解析器不会据此伪造力数组或应力张量。共享 QE 力块的展平 `3N` 存储格式也不能自动满足要求 `N×3` 与原子映射的 TypedQuantity 合同。

### B. 周期几何：行晶格、最近像与确定性配对

$$
\Delta\mathbf r=\Delta\mathbf s\mathbf H,\qquad
\mathbf n^\star=\operatorname*{arg\,min}_{\substack{\mathbf n\in\mathbb Z^3\\n_j=0\ (j\notin\mathcal P)}}
\|\Delta\mathbf r-\mathbf n\mathbf H\|_2,
\qquad\Delta\mathbf r_{\mathrm{MIC}}=\Delta\mathbf r-\mathbf n^\star\mathbf H.
$$

$\mathbf H$ 每一行是一个晶格向量，$\mathcal P$ 是启用的周期轴。一般斜晶胞采用有界最近格点搜索；逐分量舍入只作为正交晶胞的快路径：

$$
\Delta\mathbf s_{\mathrm{MIC}}=\Delta\mathbf s-\operatorname{round}_{\mathcal P}(\Delta\mathbf s),
\qquad\Delta\mathbf r_{\mathrm{MIC}}=\Delta\mathbf s_{\mathrm{MIC}}\mathbf H.
$$

[neighbor_list.py](skills/tsao-structure-prep/scripts/neighbor_list.py) 要求有限坐标、有效晶胞和正截断距离。`MAX_MINIMUM_IMAGE_CANDIDATES=100000` 是病态晶胞的安全上限；超限是拒绝，不是近似成功。返回的原子对确定性排序。全对参考为 $O(N^2)$；固定密度、固定截断且局部占据受控时 cell-list 平均候选量近似为：

$$
O\!\left(N+N\bar n_{\mathrm{cell}}\right).
$$

这个条件复杂度不构成实测提速；必须比较整个任务的准备、搜索、序列化和运行环境。

### C. Eyring 速率：先完成对数计算，再指数化

$$
k_m=\kappa g\frac{k_BT}{h}\exp\!\left(-\frac{\Delta G^\ddagger_{c^\circ}}{RT}\right)
(c^\circ)^{1-m},\qquad[k_m]=\mathrm M^{1-m}\mathrm s^{-1}.
$$

$$
\ln k_m=\ln\kappa+\ln g+\ln k_B+\ln T-\ln h
-\frac{\Delta G^\ddagger}{RT}+(1-m)\ln c^\circ.
$$

源码 [tst_math.py](skills/tsao-dft-kinetics-multiscale/scripts/tst_math.py) 使用 $k_B=1.380649\times10^{-23}$ J/K、$h=6.62607015\times10^{-34}$ J·s、$R=8.31446261815324/4184$ kcal/(mol·K)。对数作用于这些固定单位下的数值；$c^\circ$ 的数值以 mol/L 为单位。单分子 $m=1$ 得到 s⁻¹，多分子需要明确 $a=c/c^\circ$。改变标准浓度但保持数值势垒不变只检验浓度因子，不是同一物理体系的参考态变换。

$$
\ln k_{\min}=\ln k_m-\frac{u_G}{RT},\qquad
\ln k_{\max}=\ln k_m+\frac{u_G}{RT}.
$$

$u_G\ge0$ 是用户给定的对称势垒界限。速率和区间均先纳入浓度因子再指数化，避免可表示的最终结果被中间溢出拒绝。非有限输入和最终溢出被拒绝；极小速率可下溢为零，区间 JSON 保留有限对数速率。区间不是自动校准的置信区间，也不包含未量化的机理、溶剂或传质误差。极端浮点回归不能扩大 TST 的物理适用范围。

### D. 不确定度：声明规则，验证有限总量

$$
u_{\mathrm{RSS}}=\sqrt{\sum_i u_i^2},\qquad
u_{\mathrm{bound}}=\sum_i u_i.
$$

[不确定度预算校验](skills/tsao-dft-researcher/scripts/validate_uncertainty_budget.py) 分别使用稳定的 `math.hypot` 和补偿求和 `math.fsum`，并再次验证聚合结果有限。RSS 适合声明为独立、同单位标准不确定度的分量；该脚本不推断相关性。上界相加只有在各分量确实是所声称的界限时才有上界意义。`report_separately` 不合成总量。

### E. Ridge：训练集预处理与独立分组

$$
z_{ij}=\frac{x_{ij}-\mu_j^{\mathrm{train}}}{s_j^{\mathrm{train}}},\qquad
\min_{b,\boldsymbol\beta}\|\mathbf y-b\mathbf1-\mathbf Z\boldsymbol\beta\|_2^2
+\alpha\|\boldsymbol\beta\|_2^2.
$$

训练集标准差使用总体定义；常量列的尺度改为 1 并在模型卡记录。截距不正则化。对中心化的训练矩阵 $\mathbf Z_c$ 和目标 $\mathbf y_c$：

$$
\boldsymbol\beta=(\mathbf Z_c^\top\mathbf Z_c+\alpha\mathbf I)^{-1}\mathbf Z_c^\top\mathbf y_c,
\qquad
\boldsymbol\beta=\mathbf Z_c^\top(\mathbf Z_c\mathbf Z_c^\top+\alpha\mathbf I)^{-1}\mathbf y_c.
$$

两式是 primal/dual 等价表达，实际代码用线性方程求解而不是显式求逆；`auto` 在特征数大于训练样本数时选 dual。$\alpha=0$ 使用最小二乘。平均绝对误差和均方根误差保持目标单位：

$$
\mathrm{MAE}=\frac1n\sum_i|\hat y_i-y_i|,\qquad
\mathrm{RMSE}=\sqrt{\frac1n\sum_i(\hat y_i-y_i)^2}.
$$

固定测试集才用于最终评价；常量目标的 $R^2$ 返回 `null`。不确定度阈值 $u(\mathbf x)>u_{\max}$ 与域外判断是研究策略，需要经过校准的模型与明确政策；Ridge 基线不提供 ensemble 不确定度，也不自动开展 DFT 查询。

### F. 数值等价、性能与证据

$$
|x-x_{\mathrm{ref}}|\le a_{\mathrm{tol}}+r_{\mathrm{tol}}|x_{\mathrm{ref}}|,
\qquad S=\frac{\operatorname{median}(t_{\mathrm{ref}})}{\operatorname{median}(t_{\mathrm{candidate}})}.
$$

容差须与数量种类、单位、形状、方法和基准一起声明。性能资格要求政策规定的重复次数（至少三次）、一致的输入/build/hardware/site 身份、真实退出码、数值等价、已验证工件和签名审查。解析成功字符串不能代替进程退出码，检测到 GPU 不能代替加速比。[benchmark contract](skills/tsao-dft-hpc-provenance/scripts/benchmark_contract.py) 与 [trust boundary](skills/tsao-dft-hpc-provenance/scripts/trust_boundary.py)执行这些边界。

</details>

<details>
<summary>历史技术示意图与图件规范</summary>

- <a href="assets/ai/hero/tsao-dft-hero.svg">原 AI 概念封面</a>
- <a href="assets/demo/workflow-architecture.svg">工作流</a>
- <a href="assets/demo/wavefunction-esp-gallery.svg">波函数与 ESP 图件合同</a>
- <a href="assets/demo/dft-ml-dashboard.svg">DFT 与 ML</a>
- <a href="assets/demo/periodic-dft-materials.svg">周期材料</a>
- <a href="assets/demo/multiscale-kinetics.svg">多尺度动力学</a>
- <a href="assets/demo/hybrid-compute-architecture.svg">混合计算</a>
- <a href="assets/demo/cuda-x-decision-map.svg">CUDA-X 决策</a>
- <a href="assets/demo/edge-hpc-closed-loop.svg">边缘与 HPC</a>
- <a href="assets/demo/native-acceleration-roadmap.svg">原生加速路线</a>
- <a href="assets/demo/evidence-qualification-pipeline.svg">证据资格</a>
- <a href="assets/demo/acceleration-registry-governance.svg">加速注册表</a>
- <a href="assets/demo/backend-portability-stack.svg">后端可移植性</a>
- <a href="assets/demo/windows-linux-execution-matrix.svg">执行矩阵</a>
- <a href="assets/demo/scientific-acceleration-funnel.svg">科学加速资格</a>
- <a href="assets/demo/dft-mathematical-core.svg">数学核心</a>
- <a href="assets/demo/qualification-mathematics.svg">资格数学</a>

更多设计规范见 [README 视觉系统](docs/README_VISUAL_DESIGN_SYSTEM.md)、[AI 图件治理](docs/AI_IMAGE_GOVERNANCE.md)、[科学与软件验收边界](README_ACCEPTANCE.md)。

</details>

<!-- CURRENT_MAIN_ACCEPTANCE_V2:START -->
## 可重生成的源码索引

本节由文档生成器维护；正文公式与操作示例以对应源码为准。生成器只校验文档固定点，不证明外部计算已经执行。

源码锚点: [`skills/tsao-structure-prep/scripts/neighbor_list.py`](skills/tsao-structure-prep/scripts/neighbor_list.py) · [`scripts/build_release_acceptance.py`](scripts/build_release_acceptance.py) · [`scripts/capture_compute_contract_evidence.py`](scripts/capture_compute_contract_evidence.py)

[归档：代码合同示意图](docs/current-main/tsao-dft-current-main-zh.svg) · [文档边界](docs/CURRENT_MAIN_ACCEPTANCE.md)

<!-- CURRENT_MAIN_ACCEPTANCE_V2:END -->
