#!/usr/bin/env python3
"""Run the two BQP Python notebooks, or extract their explicitly saved outputs.

This project-specific runner supports ordinary Python cells and explicit
display()/plt.show() calls. It does not implement Jupyter magics or widgets.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import csv
from datetime import datetime, timezone
import hashlib
from importlib import metadata, util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import traceback

ROOT = Path(__file__).resolve().parent
PACKAGES = ("numpy", "scipy", "pandas", "matplotlib", "IPython", "threadpoolctl",
            "qiskit", "qiskit-aer")
GROUPED_CHECK = {"grouped_intro", "grouped_helper", "grouped_fixed_state", "grouped_plot_exports"}
FIGURES = {
    "final_answers_figure": "final_well_and_mass", "trajectory_figure": "physical_time_curves",
    "convergence_figure": "resolution_convergence", "timing_figure": "classical_speed_comparison",
    "workflow_figure": "vqls_workflow", "pilot_circuit_picture": "aer_pilot_circuit",
    "ideal_result_figure": "ideal_vqls_results", "aer_independent_check_figure": "aer_independent_checks",
    "aer_training_figure": "aer_training_histories", "grouped_plot_exports": "grouped_measurement_check",
    "comparison_plots": "measurement_strategy_comparison", "budget_figure": "cost_measurement_estimate",
}
REPORT_FIGURES = {"physical_time_curves", "resolution_convergence", "ideal_vqls_results",
                  "aer_pilot_circuit", "aer_independent_checks", "cost_measurement_estimate"}


def source_text(cell):
    value = cell.get("source", "")
    return "".join(value) if isinstance(value, list) else value


def role(cell):
    data = cell.get("metadata", {})
    return data.get("classical_role", data.get("cleanup_role", ""))


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def versions():
    result = {"python": sys.version.split()[0]}
    for name in PACKAGES:
        try:
            result[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            result[name] = "not installed"
    return result


def export_saved_displays(book, directory, keep_existing=False):
    """Export only what is present in the notebook, without inferring numbers."""
    figures, tables = directory / "figures", directory / "displayed_tables"
    figures.mkdir(exist_ok=True)
    tables.mkdir(exist_ok=True)
    transcript, count = [], 0
    for index, cell in enumerate(book["cells"], 1):
        image_index = 0
        for number, output in enumerate(cell.get("outputs", []), 1):
            data = output.get("data", {})
            if "image/png" in data:
                image_index += 1
                name = FIGURES.get(role(cell), f"cell_{index:03d}_figure")
                if image_index > 1:
                    name += f"_{image_index}"
                destination = figures / (name + ".png")
                if not (keep_existing and destination.exists()):
                    value = data["image/png"]
                    destination.write_bytes(base64.b64decode("".join(value) if isinstance(value, list) else value))
                count += 1
            if "text/html" in data:
                value = data["text/html"]
                (tables / f"cell_{index:03d}_output_{number}.html").write_text(
                    "".join(value) if isinstance(value, list) else value, encoding="utf-8")
            for key in ["text/plain"]:
                if key in data:
                    value = data[key]
                    transcript.append("".join(value) if isinstance(value, list) else value)
            if output.get("output_type") == "stream":
                value = output.get("text", "")
                transcript.append("".join(value) if isinstance(value, list) else value)
            if output.get("output_type") == "error":
                transcript.append("\n".join(output.get("traceback", [])))
    (directory / "notebook_output_text.txt").write_text("\n\n".join(transcript), encoding="utf-8")
    return count


class Tee:
    """Keep notebook output and terminal progress at the same time."""
    def __init__(self, terminal, buffer):
        self.terminal, self.buffer = terminal, buffer

    def write(self, text):
        self.buffer.write(text)
        return self.terminal.write(text)

    def flush(self):
        self.terminal.flush()


def validate_completed(kind, namespace, cell_role):
    if kind != "vqls":
        return
    if cell_role == "full_ideal_results":
        results = namespace["ideal_results"]
        complete = len(results) == len(namespace["CASES"]) and all(
            r.get("status") == "completed" for r in results.values())
        accurate = len(namespace["ideal_rows"]) == 2*len(namespace["CASES"]) and all(
            r["error_percent"] < 1 for r in namespace["ideal_rows"])
        if not (complete and accurate):
            raise RuntimeError("Fresh ideal batch is incomplete or fails 1%; inspect its saved results.")
    if cell_role == "four_case_aer_results":
        results = namespace["aer_results"]
        if len(results) != len(namespace["CASES"]) or any(r.get("status") != "completed" for r in results.values()):
            raise RuntimeError("Fresh restricted Aer batch is incomplete; inspect its saved results.")


def export_live_summary(kind, ns, directory):
    """Read scalar results from this fresh process; perform no extra solves."""
    data = {"kind": kind, "mode": "fresh_execution", "versions": versions()}
    if kind == "classical":
        data.update(answers=ns["answers"].to_dict("records"),
                    timings=ns["timing"].to_dict("records"),
                    references=[dict(flow=f, speed=v, well=float(ns["references"][(f, v)]["well"]),
                                     mass=float(ns["references"][(f, v)]["mass"])) for f, v in ns["CASES"]])
    else:
        ideal_keys = ["status", "completed_steps", "outputs", "cost_calls", "seconds", "history"]
        aer_keys = ["status", "before", "after", "benchmark_before", "benchmark_after",
                    "restricted_minimum", "cost_calls", "counters", "seconds", "history"]
        data.update(physics=ns["PHYSICS"], modes=ns["MODES"], steps=ns["STEPS"],
                    ideal_controls=ns["IDEAL_CONTROLS"], aer_controls=ns["AER_CONTROLS"],
                    ideal={name: {k: r[k] for k in ideal_keys if k in r} for name, r in ns["ideal_results"].items()},
                    aer={name: {k: r[k] for k in aer_keys if k in r} for name, r in ns["aer_results"].items()},
                    grouped_check_executed="grouped_rows" in ns)
        # These report rows are algebraic diagnostics, not quantum measurements.
        full_settings, overlaps = [], []
        for name, problem in ns["CASES"]:
            cross, separate, grouped = ns["full_cost_measurement_counts"](problem, ns["STEPS"])
            full_settings.append(dict(case=name, overlap_settings=cross,
                                      separate_norm_settings=separate, grouped_norm_settings=grouped))
            well_norm = float(ns["np"].linalg.norm(problem["well_vector"]))
            mass_norm = float(ns["np"].linalg.norm(problem["mass_vector"]))
            ref = ns["references"][name]
            overlaps.append(dict(case=name, well_vector_norm=well_norm, mass_vector_norm=mass_norm,
                                 reference_overlap_ratio=(ref["mass"]/mass_norm)/(ref["well"]/well_norm)))
        data.update(full_settings=full_settings, reference_readout_screening=overlaps)
    # Convert NumPy scalar types without silently stringifying numerical data.
    text = json.dumps(data, indent=2, allow_nan=False, default=lambda x: x.item())
    (directory / "results" / "regeneration_summary.json").write_text(text+"\n", encoding="utf-8")


def execute_worker(source, kind, directory, include_grouped):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import IPython.display as ipython_display

    book = json.loads(source.read_text(encoding="utf-8"))
    for index, cell in enumerate(book["cells"]):
        cell.setdefault("id", f"regenerated-{index:04d}")
        if cell["cell_type"] == "code":
            cell.update(outputs=[], execution_count=None)
    for key in ["execution_validation", "cleanup_validation", "cleanup_provenance", "vqls_cleanup"]:
        book.get("metadata", {}).pop(key, None)
    book.setdefault("metadata", {})["regeneration"] = {
        "mode": "fresh_execution", "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "optional_grouped_check": include_grouped, "status": "running"}
    banner = {"cell_type": "markdown", "id": "regeneration-notice", "metadata": {}, "source": [
        "**Fresh execution copy.** Numerical outputs below were recalculated. "
        "Markdown may describe the original recorded run; use this run's CSV/JSON "
        "files for new numbers. The source notebook was not modified.\n"]}
    book["cells"].insert(0, banner)
    executed = directory / source.name
    namespace = {"__name__": "__main__"}
    outputs, current_cell, number = [], None, 0

    def display(*objects, **kwargs):
        for obj in objects:
            data = {"text/plain": [obj.to_string(index=False) if hasattr(obj, "to_string") else repr(obj)]}
            if hasattr(obj, "to_html"):
                data["text/html"] = [obj.to_html(index=False)]
            outputs.append(dict(output_type="display_data", metadata={}, data=data))

    def show(*args, **kwargs):
        for figure_number in plt.get_fignums():
            figure, image = plt.figure(figure_number), io.BytesIO()
            figure.savefig(image, format="png", dpi=150, bbox_inches="tight")
            outputs.append(dict(output_type="display_data", metadata={}, data={
                "image/png": base64.b64encode(image.getvalue()).decode(), "text/plain": ["<Matplotlib figure>"]}))
            plt.close(figure)

    # Patch the imported function too: notebook setup imports display explicitly.
    ipython_display.display, plt.show = display, show
    try:
        for current_cell in book["cells"]:
            if current_cell["cell_type"] != "code" or (not include_grouped and role(current_cell) in GROUPED_CHECK):
                continue
            number += 1
            print(f"[{kind}] {role(current_cell) or 'cell '+str(number)}", flush=True)
            outputs, buffer = [], io.StringIO()
            current_cell.update(outputs=outputs, execution_count=number)
            namespace["display"] = display
            try:
                with contextlib.redirect_stdout(Tee(sys.stdout, buffer)), contextlib.redirect_stderr(Tee(sys.stderr, buffer)):
                    exec(compile(source_text(current_cell), f"{source.name}:{role(current_cell)}", "exec"), namespace)
                validate_completed(kind, namespace, role(current_cell))
            finally:
                if buffer.getvalue():
                    outputs.insert(0, dict(output_type="stream", name="stdout", text=[buffer.getvalue()]))
                write_json(executed, book)
        current_cell = None
        export_live_summary(kind, namespace, directory)
        book["metadata"]["regeneration"]["status"] = "completed"
        return 0
    except BaseException as error:
        book["metadata"]["regeneration"]["status"] = "failed"
        if current_cell is not None:
            current_cell.setdefault("outputs", []).append(dict(output_type="error", ename=type(error).__name__,
                evalue=str(error), traceback=traceback.format_exception(type(error), error, error.__traceback__)))
        traceback.print_exc()
        return 1
    finally:
        write_json(executed, book)
        export_saved_displays(book, directory, keep_existing=True)


def latex_escape(value):
    replacements = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$",
                    "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}",
                    "^": r"\textasciicircum{}", "–": "--", "→": r"$\to$"}
    return "".join(replacements.get(c, c) for c in str(value))


def write_report_table(directory, name, rows):
    if not rows:
        return
    fields = list(rows[0])
    with (directory / (name+".csv")).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows(rows)
    lines = ["% Generated result data; select/format columns to fit the report.",
             r"\begin{tabular}{"+"l"*len(fields)+"}", r"\hline",
             " & ".join(map(latex_escape, fields))+r" \\", r"\hline"]
    lines += [" & ".join(latex_escape(row[f]) for f in fields)+r" \\" for row in rows]
    lines += [r"\hline", r"\end{tabular}"]
    (directory / (name+".tex")).write_text("\n".join(lines)+"\n", encoding="utf-8")


def collect_report_exports(run_dir, kinds, saved):
    figures, tables = run_dir / "report_figures", run_dir / "report_tables"
    figures.mkdir(exist_ok=True)
    tables.mkdir(exist_ok=True)
    table_names = {"classical": ["checked_references", "final_physical_answers", "matched_accuracy_timings", "accuracy_and_resolution"],
                   "vqls": ["ideal_outputs", "final_physical_answers", "measurement_strategy_comparison_counts",
                            "measurement_strategy_comparison_forecasts", "restricted_grouping_projection", "cost_measurement_estimate"]}
    for kind in kinds:
        directory = run_dir / kind
        for image in (directory / "figures").glob("*"):
            if image.stem in REPORT_FIGURES:
                shutil.copy2(image, figures / image.name)
        if saved:
            for table in (directory / "displayed_tables").glob("*.html"):
                shutil.copy2(table, tables / (kind+"_"+table.name))
            continue
        for name in table_names[kind]:
            path = directory / "results" / (name+".csv")
            if path.exists():
                with path.open(encoding="utf-8", newline="") as stream:
                    write_report_table(tables, kind+"_"+name, list(csv.DictReader(stream)))
        summary = json.loads((directory / "results/regeneration_summary.json").read_text())
        if kind == "vqls":
            write_report_table(tables, "ideal_cost_calls", [dict(case=n, cost_calls=r["cost_calls"])
                               for n, r in summary["ideal"].items()])
            write_report_table(tables, "aer_before_after", [dict(case=n, before=r["before"]["cost"],
                before_se=r["before"]["se"], after=r["after"]["cost"], after_se=r["after"]["se"],
                cost_calls=r["cost_calls"], shots=r["counters"]["shots"], restricted_minimum=r["restricted_minimum"])
                for n, r in summary["aer"].items()])
            for name in ["full_settings", "reference_readout_screening"]:
                write_report_table(tables, name, summary[name])


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        source, kind, directory, include = sys.argv[2:]
        return execute_worker(Path(source), kind, Path(directory), include == "yes")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--classical", type=Path, default=ROOT / "BQP_Improved_Classical.ipynb")
    parser.add_argument("--vqls", type=Path, default=ROOT / "BQP_VQLS.ipynb")
    parser.add_argument("--only", choices=["classical", "vqls"])
    parser.add_argument("--saved-outputs", action="store_true", help="Extract saved displays; do not execute code.")
    parser.add_argument("--include-grouped-check", action="store_true", help="Also execute optional VQLS section 8A.")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts")
    args = parser.parse_args()
    if args.saved_outputs and args.include_grouped_check:
        parser.error("--saved-outputs does not execute the grouped check.")
    kinds = [args.only] if args.only else ["classical", "vqls"]
    notebooks = {kind: getattr(args, kind).resolve() for kind in kinds}
    for kind, path in notebooks.items():
        if not path.is_file():
            parser.error(f"Missing {path.name}; put the latest notebook beside this script or use --{kind} PATH.")
        book = json.loads(path.read_text(encoding="utf-8"))
        required = {"trajectory_figure", "final_answers"} if kind == "classical" else {"full_ideal_results", "full_measurement_budget_arithmetic"}
        if not required <= {role(c) for c in book["cells"]}:
            parser.error(f"{path.name}: use the latest cleaned notebook with result-role metadata.")
    if not args.saved_outputs:
        modules = ["numpy", "scipy", "pandas", "matplotlib", "IPython", "threadpoolctl"]
        if "vqls" in kinds:
            modules += ["qiskit", "qiskit_aer"]
        missing = [m for m in modules if util.find_spec(m) is None]
        if missing:
            parser.error("Missing packages: "+", ".join(missing)+". Run python -m pip install -r requirements.txt")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    run_dir = args.output.resolve() / ("run_"+stamp)
    run_dir.mkdir(parents=True)
    manifest = {"mode": "saved_output_extraction" if args.saved_outputs else "fresh_execution",
                "driver_environment": versions(), "include_grouped_check": args.include_grouped_check,
                "status": "running", "notebooks": {}}
    print("Output folder:", run_dir, flush=True)
    try:
        for kind, source in notebooks.items():
            directory = run_dir / kind
            directory.mkdir()
            manifest["notebooks"][kind] = dict(source_file=source.name,
                source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(), status="running")
            if args.saved_outputs:
                book = json.loads(source.read_text(encoding="utf-8"))
                export_saved_displays(book, directory)
                manifest["notebooks"][kind]["status"] = "saved_displays_extracted_no_execution"
            else:
                result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", str(source),
                    kind, str(directory), "yes" if args.include_grouped_check else "no"], cwd=directory)
                manifest["notebooks"][kind]["status"] = "completed" if result.returncode == 0 else "failed"
                if result.returncode:
                    raise RuntimeError(f"{kind} failed; partial outputs are saved in {directory}")
        collect_report_exports(run_dir, kinds, args.saved_outputs)
        manifest["status"] = "completed"
        print("Saved displays exported; no new calculations occurred." if args.saved_outputs else
              "Fresh calculations and report data exported. Review this run's numerical checks.")
        return 0
    except (Exception, KeyboardInterrupt) as error:
        manifest.update(status="failed", error=str(error))
        print(str(error), file=sys.stderr)
        return 1
    finally:
        write_json(run_dir / "manifest.json", manifest)


if __name__ == "__main__":
    raise SystemExit(main())
