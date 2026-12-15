# TsaoDFT Skill

**Check DFT inputs, read the last calculation in a log, and trace each result back to its source.** Python tools cover molecular and periodic structures, convergence checks, reaction rates, regression models and candidate selection. Your external electronic-structure engine performs the quantum calculation.

[简体中文](README.md) · [Installation](#install-the-full-environment) · [Task guide](#choose-a-tool) · [Engine matrix](docs/ENGINE_SUPPORT_MATRIX.md) · [Verification](#verify-a-release) · [Cite](CITATION.cff) · [MIT](LICENSE)

[0.4.0-alpha.2](VERSION) · [PEP 440 version 0.4.0a2](pyproject.toml) · Python 3.11+ · Windows / Linux

## Read your first calculation log

Download or clone the repository and run this command from its root. It uses only the Python standard library. You can try it without installing ORCA. On Windows, substitute `py -3.12` for `python` if you use the Python launcher.

```bash
python skills/tsao-dft-researcher/scripts/parse_orca.py skills/tsao-dft-researcher/tests/fixtures/orca/optfreq.txt --task optfreq --json
```

The [fixture](skills/tsao-dft-researcher/tests/fixtures/orca/optfreq.txt) represents a water geometry optimization followed by a frequency analysis. All bundled examples use synthetic test data. The command prints JSON and exits with status `0`. Check these fields first.

| Field | Expected value | Interpretation |
|---|---|---|
| `source_complete` | `true` | The reader consumed the entire file. Compare `source_sha256` with the original bytes. |
| `geometry_converged` | `true` | The final invocation explicitly reports geometry convergence. |
| `frequency_complete` | `true` | `frequency_cm1` contains all nine modes for three atoms. |
| `parser_accepted` / `scientific_acceptance` | `true` / `PENDING` | The log meets the requested task checks. Review the mode displacements and method before identifying a minimum. |

**Try a failure case.** Replace `optfreq.txt` with `sp.txt` and keep `--task optfreq`. The single-point log reports normal termination but lacks geometry convergence and frequencies. Expect exit code `2`. Inspect `parser_acceptance_reasons` to see which observations are missing.

![Conceptual illustration of molecular and periodic structure analysis](docs/assets/readme-vnext/hero.en.svg)

**AI image declaration** · AI-GENERATED CONCEPTUAL ILLUSTRATION. The synthetic cover depicts a workflow. The surfaces do not represent calculated orbitals or electron density. [Artwork provenance and SHA-256](docs/assets/readme-vnext/artwork-provenance.json)

## Install the full environment

Use Python 3.12 for the commands below. For 3.11 or 3.13, change both the interpreter and the [constraints file](constraints/). [Runtime dependencies](requirements.txt) support the scientific scripts. The development environment also includes testing and static-analysis tools.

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

If script activation is restricted, substitute `..\tsao-dft-env\Scripts\python.exe` for `python` in subsequent commands. The CLI works independently. To use the molecular module with Codex, preview the project destination first.

```bash
python scripts/install.py --agent codex --scope project --skill tsao-dft-researcher --dry-run
```

Remove `--dry-run` to copy the files after reviewing the location. List available modules with `python scripts/install.py --list`.

## Choose a tool

| Starting point | Module | First checks |
|---|---|---|
| XYZ file, unit cell or adsorption structure | [Structure preparation](skills/tsao-structure-prep/) | Atom order, short contacts and periodicity. Specify charge and multiplicity separately. |
| Gaussian or ORCA input and output | [Molecular calculations](skills/tsao-dft-researcher/) | Method, basis, final invocation, SCF and geometry convergence, vibrational modes |
| VASP, Quantum ESPRESSO or CP2K run | [Periodic materials](skills/tsao-periodic-dft-materials/) | Pseudopotentials, cutoff, k points, spin and convergence of the target property |
| Multi-step study | [Study design](skills/tsao-dft-suite/) | Observable, method, dependencies and resource budget |
| Local, Slurm or PBS job | [Execution and provenance](skills/tsao-dft-hpc-provenance/) | Working directory, approval, process status and artifact hashes |
| Reaction barriers | [Kinetics](skills/tsao-dft-kinetics-multiscale/) | Molecularity, standard states, units and path degeneracy |
| DFT labels or a candidate pool | [Machine learning](skills/tsao-dft-ml-active-learning/) | Keep conformers of a parent molecule together when splitting by group. |
| Catalytic pathway | [Catalysis](skills/tsao-dft-catalysis-profile/) | Opt in for supported systems. Review spin states, transition states and path endpoints. |

### Engine coverage

Each level applies to a specific task. `L0_REFERENCE` provides documentation, `L1_HANDOFF` provides structured inputs for another tool, `L2_VALIDATED_ADAPTER` covers tested adapters, and `L3_EXECUTION_TESTED` requires a real run on a specific build, machine and site. Commercial engines, licenses and restricted pseudopotentials remain external.

- **ORCA 5/6** has an L2 adapter for single Cartesian all-electron HF/DFT jobs with H–Kr. Tasks include SP, EnGrad, Opt, Freq and OptFreq. Use `Opt Freq` in the input and `--task optfreq` when parsing. Supply `--engrad job.engrad` for gradients and compare atom order, energy and coordinates. ECP, TS/IRC, TDDFT and compound jobs fall outside this adapter. The [30-run validation protocol](docs/ORCA_REAL_VALIDATION.md) remains `NOT_RUN` for real engines.
- **Gaussian** has separate [input](skills/tsao-dft-researcher/scripts/preflight_gaussian_input.py) and [output](skills/tsao-dft-researcher/scripts/parse_gaussian.py) tools. The shared [engine_parser_contract.py](skills/tsao-dft-hpc-provenance/scripts/engine_parser_contract.py) provides a Python API and has no `--engine gaussian` CLI.
- **VASP, QE and CP2K** parsers extract selected fields. For concatenated logs, inspect the final job and distinguish electronic from ionic convergence. With `source_complete=false`, the hash covers only the bytes read.

![Illustrative stages from input to review](docs/assets/atlas-v2/architecture-en.svg)

## Reproduce the examples

Run each example from the repository root. Use an empty `../tsao-dft-demo` directory for the outputs. For research runs, give each attempt its own directory and preserve the source files.

<details>
<summary>Inspect water coordinates, a Gaussian input and a VASP output</summary>

```bash
python skills/tsao-structure-prep/scripts/inspect_xyz.py skills/tsao-structure-prep/examples/geometry-audit/water.xyz --backend cell-list --json
python skills/tsao-dft-researcher/scripts/preflight_gaussian_input.py skills/tsao-dft-researcher/tests/fixtures/preflight.gjf --json
```

The shortest pair distance is about 0.910922 Å. `heuristic_bonds` estimates contacts from geometry and cannot establish bond order. The Gaussian example has `charge` 0 and `multiplicity` 1.

```bash
python skills/tsao-periodic-dft-materials/scripts/preflight_vasp.py skills/tsao-periodic-dft-materials/examples/engine-adapters/vasp --json
python skills/tsao-periodic-dft-materials/scripts/parse_vasp.py skills/tsao-periodic-dft-materials/examples/engine-adapters/vasp/OUTCAR
```

The VASP fixture gives `electronic_converged=true` and `ionic_converged=false`. If you need a relaxed structure, inspect why the ionic steps ended.

</details>

<details>
<summary>Calculate rates and propagate a supplied barrier bound</summary>

```bash
python skills/tsao-dft-kinetics-multiscale/scripts/eyring_rates.py skills/tsao-dft-kinetics-multiscale/examples/catalysis/barriers.csv --temperature 298.15 --out ../tsao-dft-demo/rates.csv
python skills/tsao-dft-kinetics-multiscale/scripts/propagate_barrier_uncertainty.py --barrier 15 --uncertainty 1 --temperature 298.15 --molecularity 2 --standard-state '1 M' --barrier-standard-state '1 M' --activity-convention 'a=c/c0'
python skills/tsao-dft-researcher/scripts/validate_uncertainty_budget.py skills/tsao-dft-researcher/templates/uncertainty-budget.yaml
```

In `rates.csv`, R1 is first order at about 62.83 s⁻¹. R2 is second order at about 0.795 M⁻¹·s⁻¹. Compare the units before comparing the numbers. The second command propagates a ±1 kcal/mol bound at matched standard concentrations. The budget template uses `report_separately` to retain individual components.

</details>

<details>
<summary>Fit Ridge to 12 records and select three candidates from a separate pool of five</summary>

```bash
python skills/tsao-dft-ml-active-learning/scripts/train_ridge_baseline.py skills/tsao-dft-ml-active-learning/examples/dft-baseline/dataset.csv --features descriptor_1,descriptor_2 --target target --group parent_id --alpha 1 --solver auto --out-dir ../tsao-dft-demo/ridge
python skills/tsao-dft-ml-active-learning/scripts/select_active_learning_batch.py skills/tsao-dft-ml-active-learning/examples/active-learning/pool.csv --batch-size 3 --out ../tsao-dft-demo/selected.csv
```

The first command writes `ridge/predictions.csv` and saves group hashes and training-set scaling parameters in `ridge/model-card.json`. The model starts as `UNQUALIFIED`. The second command reads a separate pool with supplied uncertainties and selects the top candidate in each group. Expect `b1`, `a1` and `c1`. Uncertainties must be finite and nonnegative. Use distinct input and output paths. Selection never submits DFT jobs.

</details>

## Verify a release

Start with a repository preflight and two quick regression suites.

```bash
python scripts/final_acceptance_preflight.py --root . --json
python -m pytest -q tests/test_orca_parser.py skills/tsao-dft-ml-active-learning/tests/test_streaming_workflows.py
```

Full software acceptance requires **29/29** stages. Coverage thresholds are 90% of statements and 80% of branches overall, rising to 100% and 95% for six core modules.

```bash
python scripts/quality_gate.py --report-dir ../tsao-dft-acceptance
```

Read the newly generated `quality-run-acceptance.json`. `SOFTWARE_GATES_PASSED` records completion of this run. `SOFTWARE_PREFLIGHT_READY` in `release-acceptance.json` and the older `SOFTWARE_ACCEPTANCE_READY` refer only to preflight. [CI](.github/workflows/ci.yml) checks three Linux Python versions, Windows `scripts/quality_gate.ps1`, dependency audits, the SBOM and CodeQL separately. External engines remain on `EXTERNAL_HOLD` until verifiable run evidence is available.

<details>
<summary>Check formulas, benchmark rules and preflight reports individually</summary>

```bash
python scripts/validate_readme_math.py
python scripts/validate_benchmark_contract.py --json
python scripts/validate_compute_qualification.py --json
python scripts/capture_compute_contract_evidence.py --out ../tsao-dft-demo/compute-contract-evidence.json --json
python scripts/build_release_acceptance.py --out ../tsao-dft-demo/release-acceptance.json --json
```

</details>

[Changes](CHANGELOG.md) · [Architecture](docs/ARCHITECTURE.md) · [Acceptance criteria](README_ACCEPTANCE.md) · [Contributing](CONTRIBUTING.md) · [Report a security issue](SECURITY.md)

## Mathematical core

<details>
<summary>Equations, units and assumptions</summary>

### A. Kohn–Sham identity: an external-engine contract

$$
\hat H_{\mathrm{KS}}[\rho]\psi_i(\mathbf r)=\varepsilon_i\psi_i(\mathbf r),
\qquad \rho(\mathbf r)=\sum_i f_i|\psi_i(\mathbf r)|^2.
$$

$$
E[\rho]=T_s[\rho]+\int v_{\mathrm{ext}}(\mathbf r)\rho(\mathbf r)\,d\mathbf r
+E_H[\rho]+E_{\mathrm{xc}}[\rho]+E_{\mathrm{II}}.
$$

These definitions describe the electronic-structure method; this repository does not implement a Kohn–Sham solver. Orbitals $\psi_i$, occupations $f_i$, density $\rho$ and energies require a real external calculation under a declared method. [Method-fingerprint validation](skills/tsao-dft-suite/scripts/validate_method_fingerprint.py) fixes functional, basis/pseudopotential, dispersion, spin, grids and tolerances so that incompatible models are not silently combined.

$$
\mathbf F_I=-\frac{\partial E}{\partial\mathbf R_I},
\qquad A=\frac1{\Omega_{\mathrm{BZ}}}\int_{\mathrm{BZ}}A(\mathbf k)\,d\mathbf k
\approx\sum_{\mathbf k}w_{\mathbf k}A(\mathbf k).
$$

Force is a three-component quantity per atom, and Brillouin-zone weights require their declared normalization. Energy, force, pressure and stress are different quantities: QE `Total force`, `P=` and CP2K `Max. gradient` are scalars and do not create force arrays or stress tensors. The shared QE parser's flattened `3N` force storage also does not automatically satisfy a TypedQuantity requiring `N×3` shape and an atom mapping.

### B. Periodic geometry: row lattices, minimum images and deterministic pairs

$$
\Delta\mathbf r=\Delta\mathbf s\mathbf H,\qquad
\mathbf n^\star=\operatorname*{arg\,min}_{\substack{\mathbf n\in\mathbb Z^3\\n_j=0\ (j\notin\mathcal P)}}
\|\Delta\mathbf r-\mathbf n\mathbf H\|_2,
\qquad\Delta\mathbf r_{\mathrm{MIC}}=\Delta\mathbf r-\mathbf n^\star\mathbf H.
$$

Rows of $\mathbf H$ are lattice vectors; $\mathcal P$ selects periodic axes. General skew cells use bounded closest-lattice search. Componentwise rounding is reserved for the orthogonal-cell fast path:

$$
\Delta\mathbf s_{\mathrm{MIC}}=\Delta\mathbf s-\operatorname{round}_{\mathcal P}(\Delta\mathbf s),
\qquad\Delta\mathbf r_{\mathrm{MIC}}=\Delta\mathbf s_{\mathrm{MIC}}\mathbf H.
$$

[neighbor_list.py](skills/tsao-structure-prep/scripts/neighbor_list.py) requires finite coordinates, a valid cell and a positive cutoff. `MAX_MINIMUM_IMAGE_CANDIDATES=100000` bounds pathological cells; exceeding it is a rejection, not an approximate success. Pairs have deterministic ordering. The all-pairs reference is $O(N^2)$; at fixed density/cutoff and bounded local occupancy, average cell-list candidates scale approximately as:

$$
O\!\left(N+N\bar n_{\mathrm{cell}}\right).
$$

This conditional complexity is not measured speedup. Compare the complete preparation, search, serialization and execution environment.

### C. Eyring rates: complete the logarithm before exponentiation

$$
k_m=\kappa g\frac{k_BT}{h}\exp\!\left(-\frac{\Delta G^\ddagger_{c^\circ}}{RT}\right)
(c^\circ)^{1-m},\qquad[k_m]=\mathrm M^{1-m}\mathrm s^{-1}.
$$

$$
\ln k_m=\ln\kappa+\ln g+\ln k_B+\ln T-\ln h
-\frac{\Delta G^\ddagger}{RT}+(1-m)\ln c^\circ.
$$

[tst_math.py](skills/tsao-dft-kinetics-multiscale/scripts/tst_math.py) uses $k_B=1.380649\times10^{-23}$ J/K, $h=6.62607015\times10^{-34}$ J·s and $R=8.31446261815324/4184$ kcal/(mol·K). Logs act on numerical values in these fixed units, with the numerical $c^\circ$ expressed in mol/L. Unimolecular $m=1$ gives s⁻¹; higher molecularity requires explicit $a=c/c^\circ$. Changing concentration while holding the numerical barrier fixed tests a concentration factor, not a reference-state transformation of the same physical system.

$$
\ln k_{\min}=\ln k_m-\frac{u_G}{RT},\qquad
\ln k_{\max}=\ln k_m+\frac{u_G}{RT}.
$$

$u_G\ge0$ is a supplied symmetric barrier bound. Rates and intervals include the concentration factor before exponentiation, so intermediate overflow cannot reject an otherwise representable final rate. Nonfinite inputs and final overflow are rejected. Extremely small rates may underflow to zero; interval JSON retains finite log rates. The interval is not an automatically calibrated confidence interval and excludes unquantified mechanism, solvent and transport errors. Extreme floating-point regression does not enlarge the physical domain of TST.

### D. Uncertainty: declare the rule and verify the aggregate

$$
u_{\mathrm{RSS}}=\sqrt{\sum_i u_i^2},\qquad
u_{\mathrm{bound}}=\sum_i u_i.
$$

[Budget validation](skills/tsao-dft-researcher/scripts/validate_uncertainty_budget.py) uses stable `math.hypot` and compensated `math.fsum`, then checks the aggregate for finiteness. RSS is appropriate for components declared as independent standard uncertainties in one unit; the script does not infer correlations. Summing bounds only gives a meaningful bound when the components truly have that interpretation. `report_separately` does not aggregate.

### E. Ridge: training-only preprocessing and independent groups

$$
z_{ij}=\frac{x_{ij}-\mu_j^{\mathrm{train}}}{s_j^{\mathrm{train}}},\qquad
\min_{b,\boldsymbol\beta}\|\mathbf y-b\mathbf1-\mathbf Z\boldsymbol\beta\|_2^2
+\alpha\|\boldsymbol\beta\|_2^2.
$$

Training standard deviations use the population definition. Constant columns receive scale 1 and are recorded in the model card. The intercept is unpenalized. For centered training matrix $\mathbf Z_c$ and target $\mathbf y_c$:

$$
\boldsymbol\beta=(\mathbf Z_c^\top\mathbf Z_c+\alpha\mathbf I)^{-1}\mathbf Z_c^\top\mathbf y_c,
\qquad
\boldsymbol\beta=\mathbf Z_c^\top(\mathbf Z_c\mathbf Z_c^\top+\alpha\mathbf I)^{-1}\mathbf y_c.
$$

These are equivalent primal/dual expressions; the code solves linear systems without explicitly forming inverses. `auto` selects dual when features outnumber training samples; $\alpha=0$ uses least squares. Mean absolute error and root mean squared error retain the target unit:

$$
\mathrm{MAE}=\frac1n\sum_i|\hat y_i-y_i|,\qquad
\mathrm{RMSE}=\sqrt{\frac1n\sum_i(\hat y_i-y_i)^2}.
$$

Use a fixed test set for final evaluation; constant-target $R^2$ is `null`. An uncertainty threshold $u(\mathbf x)>u_{\max}$ and out-of-domain decisions require a calibrated model and explicit research policy. The Ridge baseline supplies neither ensemble uncertainty nor automatic DFT queries.

### F. Numerical equivalence, performance and evidence

$$
|x-x_{\mathrm{ref}}|\le a_{\mathrm{tol}}+r_{\mathrm{tol}}|x_{\mathrm{ref}}|,
\qquad S=\frac{\operatorname{median}(t_{\mathrm{ref}})}{\operatorname{median}(t_{\mathrm{candidate}})}.
$$

Declare tolerances with quantity kind, units, shape, method and benchmark. Performance qualification requires the policy repeat count (at least three), consistent input/build/hardware/site identity, actual exit status, numerical equivalence, verified artifacts and signed review. Output success markers cannot replace process exit status; detecting a GPU cannot establish speedup. The [benchmark contract](skills/tsao-dft-hpc-provenance/scripts/benchmark_contract.py) and [trust boundary](skills/tsao-dft-hpc-provenance/scripts/trust_boundary.py) implement these limits.

</details>

<details>
<summary>Technical illustrations and figure provenance</summary>

- <a href="assets/ai/hero/tsao-dft-hero.svg">Original AI concept cover</a>
- <a href="assets/demo/workflow-architecture.svg">Workflow</a>
- <a href="assets/demo/wavefunction-esp-gallery.svg">Wavefunction and ESP contracts</a>
- <a href="assets/demo/dft-ml-dashboard.svg">DFT and ML</a>
- <a href="assets/demo/periodic-dft-materials.svg">Periodic materials</a>
- <a href="assets/demo/multiscale-kinetics.svg">Multiscale kinetics</a>
- <a href="assets/demo/hybrid-compute-architecture.svg">Hybrid compute</a>
- <a href="assets/demo/cuda-x-decision-map.svg">CUDA-X decisions</a>
- <a href="assets/demo/edge-hpc-closed-loop.svg">Edge and HPC</a>
- <a href="assets/demo/native-acceleration-roadmap.svg">Native acceleration roadmap</a>
- <a href="assets/demo/evidence-qualification-pipeline.svg">Evidence qualification</a>
- <a href="assets/demo/acceleration-registry-governance.svg">Acceleration registry</a>
- <a href="assets/demo/backend-portability-stack.svg">Backend portability</a>
- <a href="assets/demo/windows-linux-execution-matrix.svg">Execution matrix</a>
- <a href="assets/demo/scientific-acceleration-funnel.svg">Scientific acceleration</a>
- <a href="assets/demo/dft-mathematical-core.svg">Mathematical core</a>
- <a href="assets/demo/qualification-mathematics.svg">Qualification mathematics</a>

See the [README visual system](docs/README_VISUAL_DESIGN_SYSTEM.md), [AI-image governance](docs/AI_IMAGE_GOVERNANCE.md) and [software/scientific acceptance boundaries](README_ACCEPTANCE.md) for further context.

</details>

<!-- CURRENT_MAIN_ACCEPTANCE_V2:START -->
## Regenerable source index

This section is maintained by the documentation generator. Equations and usage above map to the cited source. Generation verifies document reproducibility, not external execution.

Implementation anchors: [`skills/tsao-structure-prep/scripts/neighbor_list.py`](skills/tsao-structure-prep/scripts/neighbor_list.py) · [`scripts/build_release_acceptance.py`](scripts/build_release_acceptance.py) · [`scripts/capture_compute_contract_evidence.py`](scripts/capture_compute_contract_evidence.py)

[Archive: code-contract illustration](docs/current-main/tsao-dft-current-main-en.svg) · [Documentation boundaries](docs/CURRENT_MAIN_ACCEPTANCE.md)

<!-- CURRENT_MAIN_ACCEPTANCE_V2:END -->
