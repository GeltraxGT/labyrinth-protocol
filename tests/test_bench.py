"""Slice B tests: SPEC, bench refusal/aggregation, CLI exit codes.

These tests never fabricate benchmark results. Without the core package
they assert the refusal paths (exit 2, nothing written). With the core
present they run the real bench/CLI on a small seed count into a temp
directory. Aggregation is unit-tested with a clearly synthetic fixture
that is not presented as a benchmark result anywhere.
"""

import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = ROOT / "bin" / "labyrinth"
BENCH = ROOT / "bench" / "run_bench.py"


def core_present():
    return (ROOT / "labyrinth" / "__init__.py").is_file()


def run_cli(*args):
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=120,
    )


def run_bench(*args):
    return subprocess.run(
        [sys.executable, str(BENCH), *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=300,
    )


def load_bench_module():
    spec = importlib.util.spec_from_file_location("run_bench_under_test", BENCH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SpecTests(unittest.TestCase):
    def test_spec_exists_and_is_honest(self):
        text = (ROOT / "SPEC.md").read_text(encoding="utf-8")
        for phrase in (
            "not an IETF",
            "simulation",
            "breadcrumb",
            "thread tension",
            "minotaur",
            "oracle",
            "flooding",
            "static",
            "Message accounting",
            "spoofing",
            "erasure",
            "thread cutting",
            "denial of service",
            "compass",
            "privacy",
            "Honest limits",
            "upper bound",
        ):
            self.assertIn(phrase.lower(), text.lower(), phrase)


class BenchModuleTests(unittest.TestCase):
    def test_defaults_cover_contract(self):
        module = load_bench_module()
        self.assertEqual(module.SCENARIOS, ("static", "shifting", "minotaur"))
        self.assertGreaterEqual(module.DEFAULT_SEED_COUNT, 20)
        for scenario in module.SCENARIOS:
            self.assertIn(scenario, module.SCENARIO_DEFINITIONS)

    def test_aggregation_math_on_synthetic_fixture(self):
        # Synthetic fixture for the aggregator only; not a benchmark result.
        module = load_bench_module()
        runs = {
            "static": [
                module.normalise_run(
                    {
                        "algorithms": {
                            "ariadne": {
                                "success": True,
                                "steps": 30,
                                "backtracks": 4,
                                "breadcrumb_writes": 20,
                                "breadcrumb_reads": 10,
                                "messages": 30,
                                "max_tension": 2.0,
                                "stretch": 1.5,
                            },
                            "static": {
                                "success": True,
                                "steps": 20,
                                "messages": 0,
                                "stretch": 1.0,
                            },
                        }
                    }
                ),
                module.normalise_run(
                    {
                        "ariadne": {
                            "success": False,
                            "reason": "budget-exhausted",
                            "steps": 99,
                            "backtracks": 8,
                            "breadcrumb_overhead": 12,
                            "messages": 12,
                            "max_tension": 3.0,
                        }
                    }
                ),
            ]
        }
        summary = module.aggregate(runs)
        ariadne = summary["static"]["ariadne"]
        self.assertEqual(ariadne["runs"], 2)
        self.assertEqual(ariadne["successes"], 1)
        self.assertEqual(ariadne["success_rate"], 0.5)
        # Failed run's 99 steps must not pollute the successful mean.
        self.assertEqual(ariadne["mean_steps_successful"], 30.0)
        self.assertEqual(ariadne["mean_backtracks"], 6.0)
        self.assertEqual(ariadne["mean_breadcrumb_overhead"], 21.0)
        self.assertEqual(ariadne["overall_max_tension"], 3.0)
        self.assertEqual(summary["static"]["static"]["mean_messages"], 0.0)


class BenchBehaviourTests(unittest.TestCase):
    def test_bench_usage_error_exits_1(self):
        proc = run_bench("--seeds", "0")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        proc = run_bench("--nonsense")
        self.assertEqual(proc.returncode, 1, proc.stderr)

    def test_bench_refuses_without_core_or_writes_real_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = pathlib.Path(tmp) / "results.json"
            proc = run_bench(
                "--seeds", "2", "--output", str(output)
            )
            if not core_present():
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn("refusing", proc.stderr.lower())
                self.assertFalse(
                    output.exists(), "refusal must not write results"
                )
            else:
                self.assertEqual(proc.returncode, 0, proc.stderr)
                report = json.loads(output.read_text(encoding="utf-8"))
                self.assertTrue(report["simulation"])
                self.assertEqual(report["seed_count"], 2)
                self.assertIn("generated_by", report)
                for scenario in ("static", "shifting", "minotaur"):
                    self.assertIn(scenario, report["scenarios"])
                    self.assertIn(scenario, report["summary"])
                    self.assertTrue(report["summary"][scenario])


class CliTests(unittest.TestCase):
    def test_cli_is_executable(self):
        self.assertTrue(CLI.is_file())
        self.assertTrue(os.access(CLI, os.X_OK), "bin/labyrinth needs +x")

    def test_usage_errors_exit_1(self):
        self.assertEqual(run_cli().returncode, 1)
        self.assertEqual(run_cli("frobnicate").returncode, 1)
        self.assertEqual(run_cli("route", "--algorithm", "nope").returncode, 1)
        self.assertEqual(run_cli("bench", "--seeds", "0").returncode, 1)

    def test_help_exits_0_and_names_commands(self):
        proc = run_cli("--help")
        self.assertEqual(proc.returncode, 0)
        for word in ("demo", "bench", "route"):
            self.assertIn(word, proc.stdout)

    def test_demo_and_route_refuse_without_core(self):
        if core_present():
            demo = run_cli("demo", "--seed", "0")
            self.assertIn(demo.returncode, (0, 2), demo.stderr)
            self.assertIn("simulation", demo.stdout.lower())
            route = run_cli("route", "--seed", "0")
            self.assertIn(route.returncode, (0, 2), route.stderr)
            self.assertIn("outcome", route.stdout.lower())
        else:
            for args in (("demo",), ("route",), ("bench", "--seeds", "1")):
                proc = run_cli(*args)
                self.assertEqual(proc.returncode, 2, (args, proc.stderr))
                self.assertIn("refusing", proc.stderr.lower())


if __name__ == "__main__":
    unittest.main()
