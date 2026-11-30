# BQP: classical and variational transport solvers

This project studies a two-dimensional advection–diffusion–decay equation.
The requested outputs are concentration at a monitoring well and the integral
of concentration over the domain at the final time. Four prescribed flow cases
are compared against refined classical references.

## Files

Keep these five files together at the repository root:

| File | Purpose |
| --- | --- |
| `BQP_Improved_Classical.ipynb` | Classical grid and sine-basis solvers, accuracy checks, timings and physical time curves. |
| `BQP_VQLS.ipynb` | Full ideal-expectation VQLS calculation, small measured Aer pilots and measurement-cost analysis. |
| `regenerate_results.py` | Run the notebooks and export results for review and reporting. |
| `requirements.txt` | Python package version ranges. |
| `README.md` | Setup, commands and interpretation of the results. |

If a downloaded notebook name contains `(1)` or `(2)`, rename it to the name above.

The notebooks contain their solver functions. No separate local solver modules
or IBM hardware account are required.

## Setup

Use Python **3.11 or 3.12**, preferably in a clean virtual environment:

```bash
python -m pip install -r requirements.txt
```

Qiskit Aer runs locally. These requirements use version ranges; inspect the
run manifest for the package versions used in a particular execution.

## Recalculate results

From the repository root:

```bash
python regenerate_results.py
```

This executes both notebooks. Each notebook runs in its own fresh Python
subprocess, with separate output directories. Both calculations can take
several minutes. Source notebooks are read-only inputs; executed copies and
new exports go into a new dated run folder.

Run one part when needed:

```bash
python regenerate_results.py --only classical
python regenerate_results.py --only vqls
```

The default VQLS run includes the full ideal calculation and four small
shot-based Aer optimizations. It does not run a full finite-shot PDE trajectory.

Section 8A's additional grouped-measurement check is optional:

```bash
python regenerate_results.py --only vqls --include-grouped-check
```

That check keeps an already trained circuit fixed and uses **215,040 additional
shots**. It performs no further optimization. Its cells have no recorded
measurement output in the supplied notebook.

Use `--classical PATH` or `--vqls PATH` to select another source notebook, and
`--output PATH` to choose the output base directory. For example:

```bash
python regenerate_results.py --only classical --output artifacts
```

## Export saved notebook outputs

```bash
python regenerate_results.py --saved-outputs
```

This alternative mode uses the Python standard library to extract existing
embedded PNG figures, HTML tables and text. It does **not** execute either
notebook, recover unrecorded digits or create fresh numerical results.
Displayed tables may contain rounded values. Empty source outputs remain
unavailable; they are not filled with simulated or inferred data.

## Output folders and report use

The default output location is `artifacts/run_<UTC timestamp>/`:

- `classical/` and `vqls/` hold each notebook's outputs and execution record.
- `report_figures/` collects the figures used by the report.
- `report_tables/` holds report table exports; fresh execution can provide
  full-precision CSV and LaTeX tables from the live results.
- `manifest.json` records execution mode, completion information and versions.

Fresh runs also export compact scalar results and histories in JSON. These
exports support report updates without reconstructing state vectors from a
figure or a rounded display table.

The report figures are `physical_time_curves.png`,
`resolution_convergence.png`, `ideal_vqls_results.png`,
`aer_pilot_circuit.png`, `aer_independent_checks.png` and
`cost_measurement_estimate.png`.

The driver does not rewrite or compile a LaTeX report. Update its numerical
tables, captions and figure paths from the new exports, then compile it
separately. Existing report numbers and placeholders require that integration.

## What the results establish

The recorded selected sine-basis classical solves have a largest final-output
relative difference of **0.456904%** from the refined references. The recorded
full ideal VQLS calculation has a largest difference of **0.683578%**. Both
figures concern the requested final concentration and mass outputs.

The packaging checks did not repeat the full fresh Qiskit run. The quantum
numbers above come from the notebook's recorded results.

The ideal calculation evaluates circuit-state expectations classically. The
Aer pilots estimate costs from measurement counts and use COBYLA to update
three angles. They optimize a four-template restriction of the **first time
step**, represented by two data qubits. Their cost reduction demonstrates a
measured variational loop; it does not establish final-time 1% physical accuracy.

Measurement grouping reduces the counted settings. Forecasts and workload
projections are labelled separately from actual measurements. A lower cost or
fewer settings alone does not establish equal precision or quantum advantage.
Fresh runs must be judged using their own checks and completion information.

## Runner scope

The runner executes these two notebooks' plain Python cells in order. It is a
small project-specific runner, without a Jupyter server or kernel dependency; notebook magics
and interactive widgets are outside its scope.
