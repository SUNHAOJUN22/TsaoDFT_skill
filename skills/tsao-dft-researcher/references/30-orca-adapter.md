# ORCA deterministic adapter

## Supported route

Use `preflight_orca_input.py` and `parse_orca.py` for a single Cartesian molecular
HF/DFT job. The input adapter covers H–Kr all-electron calculations, named
supported basis/method tokens, inline `xyz` or a contained `xyzfile`, explicit
charge/multiplicity, `%pal`, `%maxcore`, and bounded SCF/geometry controls.
Read the script's supported keyword set before preparing a different method.
Treat unsupported syntax as outside this adapter, not as invalid ORCA chemistry.

Use tasks SP, EnGrad, Opt, Freq or OptFreq. `OptFreq` is the adapter's internal
task name: write `Opt Freq` or `TightOpt Freq` in the actual ORCA input, not a
single `OptFreq` keyword. ECP/custom basis, TS/IRC/NEB, excited
states, composite methods and compound jobs require a separate adapter and
validation. Do not infer those capabilities from parser success on a simple SP.

## Commands

Run from the installed Skill directory or adjust script paths explicitly:

```bash
python scripts/preflight_orca_input.py job.inp --available-memory-mb 2000 --json
python scripts/parse_orca.py job.out --task sp --json
python scripts/parse_orca.py job.out --task engrad --engrad job.engrad --json
python scripts/parse_orca.py job.out --task optfreq --json
```

The same Python commands work in Windows PowerShell. Use an absolute path to
`orca.exe` on Windows or `orca` on Linux. Let `%pal nprocs N end` launch ORCA's
parallel modules; never wrap the driver in `mpirun`, `mpiexec` or `srun`.
`%maxcore` is MB per process, not total job memory. Reserve headroom:
`maxcore * nprocs <= 0.75 * allocated_memory_mb`. Match the ORCA distribution's
OpenMPI on Linux or MS-MPI on Windows. This adapter does not qualify GPUs.

## Result contract

Read the last invocation only. Require complete source bytes and the requested
task's observations. Interpret `normal_termination`, `electronic_converged`,
`geometry_converged`, `frequency_complete`, and `parser_accepted` separately.
An optimization may terminate normally without converging. Input echo, a prior
successful invocation and a final energy alone cannot supply a missing gate.

The rich result retains energy in Hartree, the shared energy field in eV,
complete `3N` frequency rows in cm⁻¹, raw negative frequencies, the declared
meaningful-imaginary threshold, S² and Cartesian coordinates. A frequency run
with an imaginary mode can be parsed successfully; its suitability as a minimum
still needs the task-specific scientific check. EnGrad requires a separate
complete `.engrad` record with matching energy, atom count and available atom
order/geometry. Gradients are N×3 in Eh/bohr; forces are their negatives in
eV/Å. Never replace a missing gradient with zeros.

The HPC `engine_parser_contract.parse_engine_output("orca", path)` projects the
rich result to its existing v1 selected-field schema. Use the public rich parser
with explicit `--task` and `--engrad` for task-specific acceptance. Use
`build_benchmark_result_from_orca.py` with the existing real runtime, manifest,
method fingerprint and artifact contract. Parser success does not supply a
process return code or an independently reviewed reference.

## Real validation

In the source repository, `scripts/orca_validation.py` prepares 30 bounded
calculations and evaluates energy/gradient consistency, OptFreq, open shell,
solvation, serial/PAL2 repetition and two expected-failure cases. Read
`docs/ORCA_REAL_VALIDATION.md` before execution. The repository runner is not
part of an isolated Skill installation. Pending manifests remain non-executable;
use the existing manifest-bound approval mechanism for local real execution.

Retain all original inputs, outputs, `.engrad`, `.hess`, final structures,
exit status, wall time, binary identity and hashes. With no executable, report
`NOT_RUN`/`EXTERNAL_HOLD`. Synthetic fixtures establish only L2 software behavior.
After a real numerical suite passes, keep scientific acceptance pending and
use the existing independent evidence qualification process. Never automatically
change the public capability to L3.

## Official references

- [ORCA 6.1 parallel driver rules](https://www.faccts.de/docs/orca/6.1/manual/contents/essentialelements/parallel.html)
- [Geometry convergence and external gradient format](https://www.faccts.de/docs/orca/6.1/manual/contents/structurereactivity/optimizations.html)
- [Memory and failure handling](https://www.faccts.de/docs/orca/6.1/manual/contents/quickstartguide/troubleshooting.html)
- [Vibrational frequencies](https://www.faccts.de/docs/orca/6.1/manual/contents/structurereactivity/frequencies.html)
