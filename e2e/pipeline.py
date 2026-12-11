"""The suite end to end on a synthetic collection, one CLI command per stage.

    python e2e/pipeline.py WORKDIR [--seed 0] [--sessions 2] [--duration 60]

Stages (each command is printed before it runs):

    1 collect    mesofield synth WORKDIR                      a deterministic rig session and its truth
    2 nwb        mesofield nwb build <session>                one NWB file per session (the archive)
    3 traces     mesomap traces <tiff> --labels --regions     ΔF/F per region over the truth labels
    4 append     mesofield nwb append mesomap <nwb> <traces>  the traces into the NWB, on the frame clock
    5 dataset    datakit build WORKDIR --out WORKDIR/dataset  dataset.npz + manifest.json + DATASET.md
    6 view       mesokit describe WORKDIR/dataset             what is in it, in 40 lines or fewer
    7 analysis   python -m databench.examples.alignment       lag of L_MOp behind running, ETA, quick plot
    8 figure     python -m paperkit.examples.alignment_figure the paper figure (Cell Reports style)

Writes WORKDIR/e2e.json: content hashes of every stage's output and the
checks against the truth. Run it twice with SOURCE_DATE_EPOCH set and the
hashes match; e2e/test_pipeline.py does that.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

TRUTH_LAG_TOLERANCE_S = 0.010        # NI counter polled every 10 ms; frame times are within ~5 ms of the truth
RECEIPT_GAP_TOLERANCE_S = 0.005      # receipt-clock lag minus hardware lag vs the median receipt latency
SOURCE_DATE_EPOCH = "1767268800"     # 2026-01-01T12:00:00Z, the synthetic session's start


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tree_hashes(root: Path, *, skip_suffixes: tuple[str, ...] = ()) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): sha256(p) for p in sorted(Path(root).rglob("*"))
            if p.is_file() and not p.name.endswith(skip_suffixes)}


def command(*args: str) -> list[str]:
    """A console script by name, or ``python -m`` for a module; refuses with the install command when missing."""
    if args[0] == "-m":
        return [sys.executable, *args]
    found = shutil.which(args[0])
    if found is None:
        raise SystemExit(f"`{args[0]}` is not installed in this environment; install the suite (see e2e/README.md)")
    return [found, *args[1:]]


def step(name: str, *args: str, cwd: Path | None = None) -> str:
    cmd = command(*args)
    print(f"[{name}] {' '.join(Path(cmd[0]).name if i == 0 else a for i, a in enumerate(cmd))}", flush=True)
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                            env=os.environ | {"SOURCE_DATE_EPOCH": os.environ.get("SOURCE_DATE_EPOCH", SOURCE_DATE_EPOCH),
                                              "MPLBACKEND": "Agg"})
    if result.returncode != 0:
        raise SystemExit(f"[{name}] failed ({result.returncode}):\n{result.stdout}\n{result.stderr}")
    return result.stdout


def run(workdir: str | Path, *, seed: int = 0, sessions: int = 2, duration_s: float = 60.0) -> dict:
    """Run every stage in *workdir* (made empty first) and return the summary written to ``e2e.json``."""
    from mesokit_schema import frame_hash, open_dataset

    work = Path(workdir).resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    summary: dict = {"seed": seed, "sessions": sessions, "duration_s": duration_s, "hashes": {}, "checks": {}}

    step("1 collect", "mesofield", "synth", str(work), "--seed", str(seed), "--sessions", str(sessions),
         "--duration", str(duration_s))
    summary["hashes"]["raw"] = hashlib.sha256(json.dumps(tree_hashes(work), sort_keys=True).encode()).hexdigest()

    truths = sorted((work / "synth").glob("*_truth.json"))
    for truth_path in truths:
        truth = json.loads(truth_path.read_text())
        session = work / truth["session_dir"]
        step("2 nwb", "mesofield", "nwb", "build", str(session))
        tiff = next((session / "func").glob("*_meso.ome.tiff"))
        step("3 traces", "mesomap", "traces", str(tiff), "--labels", str(truth_path.parent / truth["labels"]),
             "--regions", str(truth_path.parent / truth["regions"]), "--out", str(work / "derivatives" / "mesomap"),
             "--frame-rate", str(truth["config"]["frame_rate_hz"]))
        traces = work / "derivatives" / "mesomap" / (tiff.name.removesuffix(".ome.tiff") + "_traces.csv")
        nwb = next(session.glob("*.nwb"))
        step("4 append", "mesofield", "nwb", "append", "mesomap", str(nwb), str(traces), "--image-series", "meso")

    step("5 dataset", "datakit", "build", str(work), "--out", str(work / "dataset"))
    summary["describe"] = step("6 view", "mesokit", "describe", str(work / "dataset")).splitlines()

    dataset = open_dataset(work / "dataset")
    from_nwb = open_dataset(work / "data")
    summary["hashes"]["dataset"] = frame_hash(dataset, exclude_sources=("nwb",))
    summary["checks"]["npz_equals_nwb"] = summary["hashes"]["dataset"] == frame_hash(from_nwb, exclude_sources=("nwb",))

    step("7 analysis", "-m", "databench.examples.alignment", str(work / "dataset"), "--truth-lag", "0.25",
         "--outputs", str(work / "outputs"), cwd=work)
    run_dir = next((work / "outputs").glob("*/alignment/*"))
    summary["hashes"]["alignment.csv"] = sha256(run_dir / "alignment.csv")
    summary["hashes"]["eta_group_means.csv"] = sha256(run_dir / "eta_group_means.csv")

    step("8 figure", "-m", "paperkit.examples.alignment_figure", str(run_dir), "--out", str(work / "figures"),
         "--truth-lag", "0.25")
    summary["hashes"]["figure"] = tree_hashes(work / "figures")

    import pandas as pd

    table = pd.read_csv(run_dir / "alignment.csv")
    truth_lag = json.loads(truths[0].read_text())["response_lag_s"]
    summary["alignment"] = table[["Session", "lag_s", "lag_receipt_s", "receipt_latency_median_s"]].to_dict("records")
    summary["checks"]["lag_within_tolerance_of_truth"] = bool(
        (table["lag_s"] - truth_lag).abs().max() < TRUTH_LAG_TOLERANCE_S)
    summary["checks"]["receipt_clock_off_by_receipt_latency"] = bool(
        ((table["lag_receipt_s"] - table["lag_s"]) - table["receipt_latency_median_s"]).abs().max()
        < RECEIPT_GAP_TOLERANCE_S)
    summary["outputs"] = {"dataset": str(work / "dataset"), "analysis": str(run_dir),
                          "figure": str(work / "figures" / "fig-alignment.png")}
    (work / "e2e.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("workdir")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--sessions", type=int, default=2)
    parser.add_argument("--duration", type=float, default=60.0)
    args = parser.parse_args(argv)
    summary = run(args.workdir, seed=args.seed, sessions=args.sessions, duration_s=args.duration)
    for row in summary["alignment"]:
        print(f"{row['Session']}: lag {row['lag_s'] * 1e3:.1f} ms (truth 250 ms); "
              f"receipt clock {row['lag_receipt_s'] * 1e3:.1f} ms")
    failed = [name for name, ok in summary["checks"].items() if not ok]
    print("checks: " + ("all pass" if not failed else "FAILED " + ", ".join(failed)))
    print(f"figure: {summary['outputs']['figure']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
