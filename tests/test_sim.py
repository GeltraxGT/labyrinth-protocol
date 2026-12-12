import unittest

from labyrinth import (
    ALGORITHMS,
    SCENARIOS,
    dijkstra_path,
    make_events,
    make_maze,
    normalise_edge,
    run_scenario,
)


class MakeEventsTests(unittest.TestCase):
    def setUp(self):
        self.maze = make_maze(21)
        self.ticks = 600

    def test_static_has_no_events(self):
        self.assertEqual(make_events(1, self.maze, "static", self.ticks), {})

    def test_deterministic_per_seed_and_scenario(self):
        for scenario in ("shifting", "minotaur"):
            first = make_events(5, self.maze, scenario, self.ticks)
            second = make_events(5, self.maze, scenario, self.ticks)
            self.assertEqual(first, second)
            self.assertNotEqual(
                first, make_events(6, self.maze, scenario, self.ticks)
            )

    def test_event_ticks_and_edges_valid(self):
        all_edges = set(self.maze.all_edges())
        for scenario in SCENARIOS:
            events = make_events(5, self.maze, scenario, self.ticks)
            for tick, edges in events.items():
                self.assertGreaterEqual(tick, 1)  # tick 0 sees the initial maze
                self.assertLess(tick, self.ticks)
                self.assertTrue(edges)
                for edge in edges:
                    self.assertIn(normalise_edge(*edge), all_edges)

    def test_tiny_budgets_have_no_events(self):
        for scenario in SCENARIOS:
            self.assertEqual(make_events(5, self.maze, scenario, 0), {})
            self.assertEqual(make_events(5, self.maze, scenario, 1), {})

    def test_caller_maze_not_mutated(self):
        before = self.maze.walls
        make_events(5, self.maze, "minotaur", self.ticks)
        self.assertEqual(self.maze.walls, before)

    def test_invalid_scenario_and_ticks(self):
        with self.assertRaises(ValueError):
            make_events(5, self.maze, "earthquake", self.ticks)
        with self.assertRaises(ValueError):
            make_events(5, self.maze, "shifting", -1)
        with self.assertRaises(ValueError):
            run_scenario(5, "earthquake")

    def test_minotaur_attacks_initial_route_and_compensates(self):
        events = make_events(5, self.maze, "minotaur", self.ticks)
        self.assertTrue(events)
        path = dijkstra_path(self.maze)
        route_edges = {
            normalise_edge(path[i], path[i + 1]) for i in range(len(path) - 1)
        }
        # Replay the schedule: at each event tick the first toggle closes an
        # edge that was open (usually on/near the initial route) and any
        # second toggle opens a compensating edge off the route.
        replay = self.maze.copy()
        route_closures = 0
        for tick in sorted(events):
            toggles = events[tick]
            self.assertLessEqual(len(toggles), 2)
            victim = toggles[0]
            self.assertTrue(replay.is_open(*victim), f"tick {tick}")
            if normalise_edge(*victim) in route_edges:
                route_closures += 1
            replay.toggle_wall(*victim)
            if len(toggles) == 2:
                gift = toggles[1]
                self.assertFalse(replay.is_open(*gift), f"tick {tick}")
                self.assertNotIn(normalise_edge(*gift), route_edges)
                replay.toggle_wall(*gift)
        self.assertGreater(route_closures, 0)

    def test_minotaur_schedule_is_algorithm_blind(self):
        # The schedule depends only on seed/maze/scenario/ticks, so every
        # algorithm in run_scenario faces the identical predetermined
        # schedule; regenerating it must reproduce it exactly.
        events = make_events(9, self.maze, "minotaur", self.ticks)
        self.assertEqual(events, make_events(9, self.maze, "minotaur", self.ticks))


class RunScenarioTests(unittest.TestCase):
    def test_static_scenario_all_succeed(self):
        report = run_scenario(3, "static", width=11, height=9)
        self.assertTrue(report["simulation"])
        self.assertEqual(report["event_ticks"], 0)
        self.assertEqual(report["events_scheduled"], 0)
        shortest = report["initial_shortest_length"]
        self.assertIsNotNone(shortest)
        for name in ALGORITHMS:
            summary = report["algorithms"][name]
            self.assertIs(summary, report[name])  # mirrored at top level
            self.assertTrue(summary["success"], name)
            self.assertEqual(summary["reason"], "ok")
            self.assertGreaterEqual(summary["stretch"], 1.0)
        self.assertEqual(report["oracle"]["stretch"], 1.0)
        self.assertEqual(report["static"]["messages"], 0)
        self.assertGreater(report["ariadne"]["breadcrumb_overhead"], 0)
        self.assertGreater(report["ariadne"]["max_tension"], 0)

    def test_report_shape_and_stretch_definition(self):
        report = run_scenario(3, "minotaur", width=11, height=9, ticks=400)
        self.assertEqual(report["seed"], 3)
        self.assertEqual(report["scenario"], "minotaur")
        self.assertEqual(report["ticks"], 400)
        self.assertIn("not dynamic optimality", report["stretch_definition"])
        expected_keys = {
            "success",
            "reason",
            "steps",
            "backtracks",
            "dead_ends",
            "visited",
            "breadcrumb_writes",
            "breadcrumb_reads",
            "breadcrumb_overhead",
            "messages",
            "replans",
            "max_thread_length",
            "max_tension",
            "events_applied",
            "thread_cuts",
            "stretch",
        }
        for name in ALGORITHMS:
            summary = report["algorithms"][name]
            self.assertTrue(expected_keys.issubset(summary.keys()), name)
            self.assertIn(
                summary["reason"],
                ("ok", "unreachable", "budget-exhausted", "blocked", "no-route"),
            )
            if not summary["success"]:
                self.assertIsNone(summary["stretch"])
            self.assertLessEqual(summary["events_applied"], report["events_scheduled"])

    def test_deterministic(self):
        first = run_scenario(12, "shifting", width=11, height=9, ticks=400)
        second = run_scenario(12, "shifting", width=11, height=9, ticks=400)
        self.assertEqual(first, second)

    def test_same_schedule_for_all_algorithms(self):
        # Rebuild the maze and schedule independently and check every
        # algorithm's summary matches a run given that one schedule.
        from labyrinth.core import ROUTES

        report = run_scenario(12, "minotaur", width=11, height=9, ticks=400)
        maze = make_maze(12, width=11, height=9)
        events = make_events(12, maze, "minotaur", 400)
        self.assertEqual(
            report["events_scheduled"], sum(len(v) for v in events.values())
        )
        for name in ALGORITHMS:
            result = ROUTES[name](maze, max_steps=400, events=events)
            summary = report[name]
            self.assertEqual(summary["success"], result.success, name)
            self.assertEqual(summary["steps"], result.steps, name)
            self.assertEqual(summary["messages"], result.messages, name)
            self.assertEqual(summary["events_applied"], result.events_applied, name)


if __name__ == "__main__":
    unittest.main()
