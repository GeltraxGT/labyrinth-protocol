#!/usr/bin/env python3
"""Benchmark runner for Labyrinth Protocol (simulation).

Imports ``labyrinth.sim`` from the core slice. If the core is absent this
script refuses with exit code 2 and writes nothing: it will not fabricate
benchmark numbers. Integration generates the real ``bench/results.json``;
that file is not committed in the slice PR.

Exit codes: 0 success, 2 refusal (core absent), 1 usage error.
Python standard library only.
"""

from __future__ import annotations

import argparse
import inspect
import json
import pathlib
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCENARIOS = ("static", "shifting", "minotaur")
ALGORITHMS = ("ariadne", "oracle", "flooding", "static")
DEFAULT_SEED_COUNT = 20
DEFAULT_SEED_START = 0

SCENARIO_DEFINITIONS = {
    "static": "No topology events; the maze never changes.",
    "shifting": "Seeded edges toggle periodically; changes are not aimed "
    "at the request.",
    "minotaur": "Predetermined adversarial schedule: edges on/near the "
    "initial shortest route close at set ticks, compensating edges open "
    "elsewhere. Identical schedule for every algorithm; the minotaur does "
    "not know which algorithm is running.",
}


class BenchArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that exits 1 (usage error) instead of argparse's 2.

    Exit 2 is reserved in this project for refusal / no route.
    """

    def error(self, message):  # noqa: D102 - argparse hook
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: error: {message}\n")


def load_sim():
    """Import labyrinth.sim, returning (module, error_message)."""
    try:
        from labyrinth import sim
    except Exception as exc:  # core absent or broken: refuse, never invent
        return None, f"{type(exc).__name__}: {exc}"
    return sim, None


def _first(mapping, names, default=None):
    for name in names:
        if isinstance(mapping, dict) and mapping.get(name) is not None:
            return mapping[name]
    return default


def normalise_run(raw):
    """Normalise one run_scenario dict into {algorithm: metrics}.

    Accepts the contract shape flexibly: per-algorithm results may live
    under an ``algorithms``/``results``/``per_algorithm`` key or directly
    under algorithm names at the top level, and metric keys may use the
    aliases below. Unknown fields are preserved under ``extra``.
    """
    if not isinstance(raw, dict):
        raise ValueError(f"run_scenario returned {type(raw).__name__}, not dict")
    container = _first(raw, ("algorithms", "results", "per_algorithm"), raw)
    normalised = {}
    if isinstance(container, dict):
        items = container.items()
    else:
        items = []
    for name, metrics in items:
        if not isinstance(metrics, dict):
            continue
        key = str(name).lower()
        writes = _first(metrics, ("breadcrumb_writes",), 0) or 0
        reads = _first(metrics, ("breadcrumb_reads",), 0) or 0
        overhead = _first(
            metrics, ("breadcrumb_overhead", "breadcrumbs"), writes + reads
        )
        normalised[key] = {
            "success": bool(_first(metrics, ("success", "ok"), False)),
            "reason": _first(metrics, ("reason", "failure_reason"), None),
            "steps": _first(metrics, ("steps",), None),
            "backtracks": _first(metrics, ("backtracks",), None),
            "dead_ends": _first(metrics, ("dead_ends", "deadends"), None),
            "visited": _first(metrics, ("visited", "visited_count"), None),
            "breadcrumb_writes": writes,
            "breadcrumb_reads": reads,
            "breadcrumb_overhead": overhead,
            "messages": _first(metrics, ("messages",), None),
            "replans": _first(metrics, ("replans",), None),
            "max_thread_length": _first(
                metrics, ("max_thread_length", "max_thread"), None
            ),
            "max_tension": _first(metrics, ("max_tension", "tension"), None),
            "stretch": _first(metrics, ("stretch",), None),
        }
    return normalised


def _mean(values):
    clean = [v for v in values if isinstance(v, (int, float))]
    return statistics.fmean(clean) if clean else None


def aggregate(runs):
    """Aggregate normalised per-seed runs: {scenario: {algorithm: stats}}.

    ``runs`` is {scenario: [ {algorithm: metrics}, ... ]}. Success rate is
    always reported next to step counts so a fast-but-often-dead algorithm
    cannot hide behind its average. Step/stretch means cover successful
    runs only and say so in their key names; other means cover all runs
    that reported the metric.
    """
    summary = {}
    for scenario, scenario_runs in runs.items():
        names = sorted({name for run in scenario_runs for name in run})
        summary[scenario] = {}
        for name in names:
            entries = [run[name] for run in scenario_runs if name in run]
            successes = [e for e in entries if e["success"]]
            tensions = [
                e["max_tension"]
                for e in entries
                if isinstance(e["max_tension"], (int, float))
            ]
            summary[scenario][name] = {
                "runs": len(entries),
                "successes": len(successes),
                "success_rate": (
                    len(successes) / len(entries) if entries else None
                ),
                "mean_steps_successful": _mean(
                    [e["steps"] for e in successes]
                ),
                "mean_backtracks": _mean([e["backtracks"] for e in entries]),
                "mean_dead_ends": _mean([e["dead_ends"] for e in entries]),
                "mean_visited": _mean([e["visited"] for e in entries]),
                "mean_breadcrumb_overhead": _mean(
                    [e["breadcrumb_overhead"] for e in entries]
                ),
                "mean_messages": _mean([e["messages"] for e in entries]),
                "mean_replans": _mean([e["replans"] for e in entries]),
                "mean_max_thread_length": _mean(
                    [e["max_thread_length"] for e in entries]
                ),
                "mean_max_tension": _mean(tensions),
                "overall_max_tension": max(tensions) if tensions else None,
                "mean_stretch_successful": _mean(
                    [e["stretch"] for e in successes]
                ),
            }
    return summary


def _jsonable(value):
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def run_benchmark(sim, seeds, width=None, height=None, ticks=None):
    """Run every scenario over ``seeds`` using labyrinth.sim.run_scenario."""
    run_scenario = sim.run_scenario
    params = inspect.signature(run_scenario).parameters
    accepts_kwargs = any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()
    )

    def call(seed, scenario):
        kwargs = {}
        for key, value in (
            ("width", width),
            ("height", height),
            ("ticks", ticks),
        ):
            if value is not None and (accepts_kwargs or key in params):
                kwargs[key] = value
        return run_scenario(seed, scenario, **kwargs)

    raw_runs = {}
    normalised_runs = {}
    for scenario in SCENARIOS:
        raw_runs[scenario] = []
        normalised_runs[scenario] = []
        for seed in seeds:
            raw = call(seed, scenario)
            raw_runs[scenario].append({"seed": seed, "result": _jsonable(raw)})
            normalised_runs[scenario].append(normalise_run(raw))
    return {
        "generated_by": "bench/run_bench.py (Labyrinth Protocol simulation; "
        "modelled messages, predetermined topology events, oracle is an "
        "upper bound — see SPEC.md)",
        "simulation": True,
        "scenarios": SCENARIO_DEFINITIONS,
        "seeds": list(seeds),
        "seed_count": len(list(seeds)),
        "width": width,
        "height": height,
        "ticks": ticks,
        "stretch_definition": "steps / initial shortest-path length in "
        "edges; descriptive only, not dynamic optimality (SPEC.md §10)",
        "summary": aggregate(normalised_runs),
        "runs": raw_runs,
    }


def build_parser():
    parser = BenchArgumentParser(
        prog="run_bench.py",
        description="Run Labyrinth Protocol benchmark scenarios "
        "(simulation). Refuses with exit 2 if the labyrinth core is absent.",
    )
    parser.add_argument(
        "--seeds",
        type=int,
        default=DEFAULT_SEED_COUNT,
        help=f"number of seeds per scenario (default {DEFAULT_SEED_COUNT})",
    )
    parser.add_argument(
        "--seed-start",
        type=int,
        default=DEFAULT_SEED_START,
        help=f"first seed (default {DEFAULT_SEED_START})",
    )
    parser.add_argument("--width", type=int, default=None)
    parser.add_argument("--height", type=int, default=None)
    parser.add_argument("--ticks", type=int, default=None)
    parser.add_argument(
        "--output",
        default=str(ROOT / "bench" / "results.json"),
        help="where to write results JSON (default bench/results.json)",
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.seeds < 1:
        parser.error("--seeds must be at least 1")
    sim, error = load_sim()
    if sim is None:
        print(
            "refusing to run benchmark: labyrinth core is absent or "
            f"unimportable ({error}); no results fabricated, nothing "
            "written.",
            file=sys.stderr,
        )
        return 2
    seeds = list(range(args.seed_start, args.seed_start + args.seeds))
    report = run_benchmark(
        sim, seeds, width=args.width, height=args.height, ticks=args.ticks
    )
    output = pathlib.Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for scenario in SCENARIOS:
        for name in sorted(report["summary"].get(scenario, {})):
            stats = report["summary"][scenario][name]
            print(
                f"{scenario:9s} {name:9s} "
                f"success {stats['successes']}/{stats['runs']} "
                f"mean_steps(successful)={stats['mean_steps_successful']} "
                f"mean_messages={stats['mean_messages']}"
            )
    print(f"wrote {output} (simulation results, see SPEC.md)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
