# Engine Adapters

VASP, QE and CP2K use different syntax but the same scientific contract. Do not translate settings by keyword analogy alone. Preserve exact pseudopotential/basis identifiers, version, parallel layout and actual input files.

The VASP preflight resolves POSCAR scaling before reporting geometry: `raw_lattice_vectors` preserves the input vectors, `lattice_vectors` contains the scaled vectors in angstroms, and `cell_volume_angstrom3` reports the resulting cell volume. A negative scalar scale is treated as a target cell volume; three positive scale values apply to Cartesian components, and `scale` is `null` for that three-factor form. Cartesian atom coordinates are interpreted with the same resolved factors during validation. These checks validate input structure only; `scientific_acceptance` remains pending until the actual engine result is independently reviewed.

## CP2K text preflight scope

`preflight_cp2k.py` checks explicit text declarations without running CP2K, expanding includes or variables, evaluating expressions, or opening external geometry, basis, and potential files. Cutoffs must be resolved positive finite literals; `E`/`D` exponents and an optional `[unit]` annotation are accepted. Unit annotations are retained, without a dimensional conversion or an engine-level unit check. Commented-out sections cannot supply required evidence.

An omitted `PERIODIC` uses the documented `XYZ` default. The reported `periodic` field is a flat last-declaration summary; this preflight does not bind or compare separate `CELL` and `POISSON` periodicity settings. Review their section-specific values independently. An explicit `&CELL` is required by this bounded preflight. CP2K can also infer cell data from suitable external topology/coordinate files, so the missing-cell diagnostic means that this preflight lacks verified geometry, rather than establishing that every such engine input is invalid. See the [CP2K CELL reference](https://manual.cp2k.org/cp2k-2026_2-branch/CP2K_INPUT/FORCE_EVAL/SUBSYS/CELL.html). Passing these checks does not establish complete CP2K syntax, model validity, execution, or scientific acceptance.
