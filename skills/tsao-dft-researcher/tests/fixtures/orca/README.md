# ORCA parser grammar fixtures

**SYNTHETIC SOFTWARE TESTS — NOT SCIENTIFIC DATA.** These manually constructed
fragments exercise selected ORCA 5/6 output grammar. Their geometries, energies,
gradients, frequencies and timing values are arbitrary test literals. They do not
establish L3 execution, a chemical reference energy or a physical spectrum.

- `sp.txt`: single-point grammar and complete Cartesian coordinate table.
- `optfreq.txt`: separate optimization convergence and complete `3N` frequency table.
- `water.engrad`: matching synthetic energy, `3N` gradients and atomic/Bohr coordinate rows.

Each parser invocation hashes its source bytes. Production calculations must
retain their own unmodified input/output files and process-exit receipts.
