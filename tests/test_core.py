import unittest

from labyrinth import (
    Maze,
    dijkstra_path,
    dijkstra_path_with_stats,
    make_maze,
    normalise_edge,
    route_ariadne,
    route_flooding,
    route_oracle,
    route_static,
)
from labyrinth.core import ROUTES


def maze_with_open(width, height, open_edges, start=(0, 0), goal=None):
    """Build a maze where exactly ``open_edges`` are traversable."""
    probe = Maze(width, height, start=start, goal=goal)
    open_set = {normalise_edge(a, b) for a, b in open_edges}
    walls = frozenset(e for e in probe.all_edges() if e not in open_set)
    return Maze(width, height, walls, start=start, goal=goal)


def assert_path_legal(test, maze, result):
    test.assertEqual(result.steps, len(result.path) - 1)
    test.assertEqual(result.path[0], maze.start)
    for a, b in zip(result.path, result.path[1:]):
        test.assertEqual(abs(a[0] - b[0]) + abs(a[1] - b[1]), 1)


class NormaliseEdgeTests(unittest.TestCase):
    def test_orders_cells(self):
        self.assertEqual(normalise_edge((1, 0), (0, 0)), ((0, 0), (1, 0)))
        self.assertEqual(normalise_edge((0, 1), (0, 0)), ((0, 0), (0, 1)))

    def test_rejects_non_adjacent(self):
        for a, b in [((0, 0), (0, 0)), ((0, 0), (1, 1)), ((0, 0), (2, 0))]:
            with self.assertRaises(ValueError):
                normalise_edge(a, b)

    def test_rejects_malformed_cells(self):
        with self.assertRaises(ValueError):
            normalise_edge((0, 0), (1,))  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            normalise_edge((0, 0), (True, 0))  # type: ignore[arg-type]


class MazeTests(unittest.TestCase):
    def test_default_goal_bottom_right(self):
        self.assertEqual(Maze(4, 3).goal, (3, 2))

    def test_validation(self):
        for kwargs in (
            {"width": 0, "height": 3},
            {"width": 3, "height": -1},
            {"width": 3.5, "height": 3},
            {"width": 3, "height": 3, "start": (3, 0)},
            {"width": 3, "height": 3, "goal": (0, -1)},
            {"width": 3, "height": 3, "walls": {((0, 0), (2, 0))}},
            {"width": 3, "height": 3, "walls": {((2, 0), (3, 0))}},
        ):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                Maze(**kwargs)

    def test_neighbours_open_only_deterministic_order(self):
        maze = Maze(3, 3, walls={((1, 1), (2, 1)), ((1, 0), (1, 1))})
        # east, south, west, north; east and north are walled here.
        self.assertEqual(maze.neighbours((1, 1)), ((1, 2), (0, 1)))
        self.assertEqual(maze.neighbours((0, 0)), ((1, 0), (0, 1)))

    def test_is_open_guards(self):
        maze = Maze(2, 2, walls={((0, 0), (1, 0))})
        self.assertFalse(maze.is_open((0, 0), (1, 0)))
        self.assertTrue(maze.is_open((0, 0), (0, 1)))
        self.assertFalse(maze.is_open((0, 0), (1, 1)))  # diagonal
        self.assertFalse(maze.is_open((0, 0), (5, 0)))  # out of bounds

    def test_toggle_and_copy_independence(self):
        maze = Maze(2, 2)
        clone = maze.copy()
        self.assertFalse(maze.toggle_wall((0, 0), (1, 0)))  # now closed
        self.assertTrue(clone.is_open((0, 0), (1, 0)))
        self.assertTrue(maze.toggle_wall((1, 0), (0, 0)))  # reopened
        with self.assertRaises(ValueError):
            maze.toggle_wall((0, 0), (1, 1))

    def test_open_and_all_edges_partition(self):
        maze = make_maze(7, width=6, height=5)
        self.assertEqual(
            sorted(maze.open_edges() + tuple(maze.walls)), list(maze.all_edges())
        )
        self.assertEqual(len(maze.all_edges()), 6 * 4 + 5 * 5)


class MakeMazeTests(unittest.TestCase):
    def test_deterministic_per_seed(self):
        self.assertEqual(make_maze(42), make_maze(42))
        self.assertNotEqual(make_maze(42).walls, make_maze(43).walls)

    def test_connected_for_many_seeds_and_sizes(self):
        for seed in range(10):
            for width, height in ((21, 15), (5, 5), (2, 9), (9, 2), (1, 6)):
                maze = make_maze(seed, width=width, height=height)
                self.assertIsNotNone(dijkstra_path(maze), (seed, width, height))

    def test_spanning_tree_then_extra_openings(self):
        tree = make_maze(3, width=8, height=6, extra_openings=0)
        self.assertEqual(len(tree.open_edges()), 8 * 6 - 1)  # tree: cells-1
        loopy = make_maze(3, width=8, height=6, extra_openings=5)
        self.assertEqual(len(loopy.open_edges()), 8 * 6 - 1 + 5)
        capped = make_maze(3, width=4, height=4, extra_openings=10_000)
        self.assertEqual(capped.walls, frozenset())  # bounded by remaining walls

    def test_rejects_bad_arguments(self):
        with self.assertRaises(ValueError):
            make_maze(1, extra_openings=-1)
        with self.assertRaises(ValueError):
            make_maze("x")  # type: ignore[arg-type]


class DijkstraTests(unittest.TestCase):
    def test_open_grid_is_manhattan(self):
        path = dijkstra_path(Maze(5, 4))
        self.assertIsNotNone(path)
        self.assertEqual(len(path) - 1, 4 + 3)

    def test_detour_and_unreachable(self):
        maze = maze_with_open(
            3,
            2,
            [((0, 0), (1, 0)), ((1, 0), (1, 1)), ((1, 1), (2, 1))],
        )
        self.assertEqual(
            dijkstra_path(maze), ((0, 0), (1, 0), (1, 1), (2, 1))
        )
        sealed = maze_with_open(3, 2, [((0, 0), (1, 0))])
        self.assertIsNone(dijkstra_path(sealed))

    def test_custom_endpoints_and_stats(self):
        maze = Maze(4, 4)
        path, inspected = dijkstra_path_with_stats(maze, (3, 0), (0, 3))
        self.assertEqual(len(path) - 1, 6)
        self.assertGreater(inspected, 0)
        self.assertEqual(dijkstra_path(maze, (1, 1), (1, 1)), ((1, 1),))


class AriadneTests(unittest.TestCase):
    def test_reaches_goal_in_static_connected_mazes(self):
        for seed in range(8):
            maze = make_maze(seed)
            result = route_ariadne(maze)
            self.assertTrue(result.success, (seed, result.reason))
            self.assertEqual(result.reason, "ok")
            self.assertEqual(result.path[-1], maze.goal)
            assert_path_legal(self, maze, result)
            for a, b in zip(result.path, result.path[1:]):
                self.assertTrue(maze.is_open(a, b))

    def test_thread_and_breadcrumb_invariants(self):
        maze = make_maze(11)
        result = route_ariadne(maze)
        # Thread is a simple path ending at the goal.
        self.assertEqual(len(set(result.final_thread)), len(result.final_thread))
        self.assertEqual(result.final_thread[0], maze.start)
        self.assertEqual(result.final_thread[-1], maze.goal)
        for a, b in zip(result.final_thread, result.final_thread[1:]):
            self.assertTrue(maze.is_open(a, b))
        self.assertGreaterEqual(result.max_thread_length, len(result.final_thread))
        # One breadcrumb write per arrival, including the start cell.
        self.assertEqual(result.breadcrumb_writes, result.steps + 1)
        self.assertEqual(
            result.messages, result.breadcrumb_writes + result.breadcrumb_reads
        )
        self.assertEqual(result.visited, len(set(result.path)))
        self.assertEqual(result.replans, 0)
        self.assertEqual(result.thread_cuts, 0)

    def test_dead_end_backtracking(self):
        # Compass ties lure Ariadne down the (1,1)-(1,2) dead branch first.
        maze = maze_with_open(
            3,
            3,
            [
                ((0, 0), (1, 0)),
                ((1, 0), (2, 0)),
                ((2, 0), (2, 1)),
                ((2, 1), (2, 2)),
                ((1, 0), (1, 1)),
                ((1, 1), (1, 2)),
            ],
        )
        result = route_ariadne(maze)
        self.assertTrue(result.success)
        self.assertGreaterEqual(result.backtracks, 2)
        self.assertGreaterEqual(result.dead_ends, 1)
        self.assertIn((1, 2), result.path)

    def test_tension_bounds(self):
        maze = make_maze(5)
        result = route_ariadne(maze)
        self.assertGreaterEqual(result.max_tension, 1.0)
        self.assertLessEqual(result.max_tension, maze.width * maze.height)

    def test_wall_closing_behind_cuts_thread(self):
        corridor = maze_with_open(
            3, 1, [((0, 0), (1, 0)), ((1, 0), (2, 0))]
        )
        result = route_ariadne(corridor, events={1: [((0, 0), (1, 0))]})
        self.assertTrue(result.success)
        self.assertEqual(result.thread_cuts, 1)
        self.assertEqual(result.final_thread, ((1, 0), (2, 0)))
        self.assertEqual(result.events_applied, 1)

    def test_wall_closing_ahead_reroutes_locally(self):
        maze = Maze(2, 2)  # fully open
        result = route_ariadne(maze, events={0: [((0, 0), (1, 0))]})
        self.assertTrue(result.success)
        self.assertEqual(result.path, ((0, 0), (0, 1), (1, 1)))

    def test_cut_and_stranded_is_blocked_not_teleported(self):
        corridor = maze_with_open(
            3, 1, [((0, 0), (1, 0)), ((1, 0), (2, 0))]
        )
        # Both edges around the agent close at tick 1.
        result = route_ariadne(
            corridor, events={1: [((0, 0), (1, 0)), ((1, 0), (2, 0))]}
        )
        self.assertFalse(result.success)
        self.assertEqual(result.reason, "blocked")
        self.assertEqual(result.path, ((0, 0), (1, 0)))
        self.assertEqual(result.thread_cuts, 1)

    def test_unreachable_and_budget_failures(self):
        sealed = maze_with_open(3, 3, [((0, 0), (1, 0))])
        result = route_ariadne(sealed)
        self.assertFalse(result.success)
        self.assertEqual(result.reason, "unreachable")

        maze = make_maze(2)
        starved = route_ariadne(maze, max_steps=1)
        self.assertFalse(starved.success)
        self.assertEqual(starved.reason, "budget-exhausted")
        self.assertLessEqual(starved.steps, 1)
        zero = route_ariadne(maze, max_steps=0)
        self.assertEqual(zero.reason, "budget-exhausted")
        self.assertEqual(zero.steps, 0)

    def test_waits_for_wall_to_open(self):
        corridor = Maze(2, 1, walls={((0, 0), (1, 0))})
        result = route_ariadne(corridor, max_steps=10, events={3: [((0, 0), (1, 0))]})
        self.assertTrue(result.success)
        self.assertEqual(result.steps, 1)
        self.assertEqual(result.events_applied, 1)

    def test_deterministic(self):
        maze = make_maze(9)
        events = {4: [maze.open_edges()[0]], 9: [maze.open_edges()[5]]}
        self.assertEqual(
            route_ariadne(maze, events=events), route_ariadne(maze, events=events)
        )


class BaselineTests(unittest.TestCase):
    def test_oracle_static_is_shortest_with_no_replans(self):
        maze = make_maze(4)
        result = route_oracle(maze)
        self.assertTrue(result.success)
        self.assertEqual(result.steps, len(dijkstra_path(maze)) - 1)
        self.assertEqual(result.replans, 0)
        self.assertGreater(result.messages, 0)
        self.assertEqual(result.breadcrumb_overhead, 0)
        self.assertEqual(result.final_thread, ())

    def test_oracle_replans_around_closure(self):
        maze = Maze(2, 2)
        # Oracle heads via (0,1) on tie-break; that exit closes at tick 1.
        result = route_oracle(maze, events={1: [((0, 1), (1, 1))]})
        self.assertTrue(result.success)
        self.assertGreaterEqual(result.replans, 1)
        assert_path_legal(self, maze, result)

    def test_oracle_unreachable_and_waiting(self):
        sealed = Maze(2, 1, walls={((0, 0), (1, 0))})
        self.assertEqual(route_oracle(sealed).reason, "unreachable")
        opened = route_oracle(sealed, max_steps=10, events={2: [((0, 0), (1, 0))]})
        self.assertTrue(opened.success)

    def test_flooding_discovers_and_refloods(self):
        maze = make_maze(6)
        result = route_flooding(maze)
        self.assertTrue(result.success)
        self.assertEqual(result.steps, len(dijkstra_path(maze)) - 1)
        self.assertGreater(result.messages, 0)
        self.assertEqual(result.replans, 0)

        open22 = Maze(2, 2)
        # Flooding discovers via (1, 0) first; that exit closes at tick 1.
        reflooded = route_flooding(open22, events={1: [((1, 0), (1, 1))]})
        self.assertTrue(reflooded.success)
        self.assertGreaterEqual(reflooded.replans, 1)

    def test_flooding_unreachable(self):
        sealed = Maze(3, 1, walls={((1, 0), (2, 0))})
        result = route_flooding(sealed)
        self.assertFalse(result.success)
        self.assertEqual(result.reason, "unreachable")
        self.assertGreater(result.messages, 0)  # the flood still cost copies

    def test_static_blocked_and_no_route(self):
        open22 = Maze(2, 2)
        blocked = route_static(open22, events={1: [((0, 1), (1, 1))]})
        self.assertFalse(blocked.success)
        self.assertEqual(blocked.reason, "blocked")
        self.assertEqual(blocked.messages, 0)
        self.assertEqual(blocked.steps, 1)

        sealed = Maze(2, 1, walls={((0, 0), (1, 0))})
        no_route = route_static(sealed, events={1: [((0, 0), (1, 0))]})
        self.assertEqual(no_route.reason, "no-route")  # no adaptation

        fine = route_static(make_maze(8))
        self.assertTrue(fine.success)
        self.assertEqual(fine.messages, 0)
        self.assertEqual(fine.replans, 0)

    def test_start_equals_goal(self):
        maze = Maze(1, 1)
        for route in ROUTES.values():
            result = route(maze)
            self.assertTrue(result.success)
            self.assertEqual(result.steps, 0)

    def test_caller_maze_never_mutated(self):
        maze = make_maze(13)
        before = maze.walls
        events = {2: [maze.open_edges()[0]], 3: [sorted(maze.walls)[0]]}
        for route in ROUTES.values():
            route(maze, max_steps=500, events=events)
            self.assertEqual(maze.walls, before)

    def test_event_and_budget_validation(self):
        maze = Maze(3, 3)
        with self.assertRaises(ValueError):
            route_ariadne(maze, events={-1: [((0, 0), (1, 0))]})
        with self.assertRaises(ValueError):
            route_oracle(maze, events={1: [((0, 0), (2, 0))]})
        with self.assertRaises(ValueError):
            route_static(maze, max_steps=-5)

    def test_no_closed_edge_traversal_under_events(self):
        # Replay each run tick by tick: events toggle before the move at
        # that tick, and these schedules never make an algorithm wait, so
        # path[i] -> path[i+1] is the move at tick i.
        maze = make_maze(17, width=11, height=9)
        shortest = dijkstra_path(maze)
        mid_edge = (shortest[len(shortest) // 2], shortest[len(shortest) // 2 + 1])
        events = {3: [mid_edge], 6: [maze.open_edges()[10]]}
        for name, route in ROUTES.items():
            result = route(maze, max_steps=1000, events=events)
            replay = maze.copy()
            for tick, (a, b) in enumerate(zip(result.path, result.path[1:])):
                for edge in events.get(tick, ()):
                    replay.toggle_wall(*edge)
                self.assertTrue(
                    replay.is_open(a, b), f"{name} crossed closed {a}->{b} at {tick}"
                )


if __name__ == "__main__":
    unittest.main()
