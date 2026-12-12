"""Seeded scenarios for the Labyrinth Protocol simulation.

A scenario is one generated maze plus one predetermined topology-event
schedule.  The schedule is built from the seed and the initial maze only —
never from which algorithm is running — and the identical schedule is handed
to every algorithm, so comparisons are fair.  Events may disconnect the
goal; that is a measured outcome, not hidden.  Everything here is a
simulation with modelled message counts (see ``labyrinth.core``).
"""

from __future__ import annotations

import random

from .core import (
    ALGORITHMS,
    ROUTES,
    Cell,
    Edge,
    Maze,
    RouteResult,
    dijkstra_path,
    make_maze,
    normalise_edge,
)

SCENARIOS = ("static", "shifting", "minotaur")


def _validate_ticks(ticks: int) -> int:
    if not isinstance(ticks, int) or isinstance(ticks, bool) or ticks < 0:
        raise ValueError(f"ticks must be a non-negative int, got {ticks!r}")
    return ticks


def make_events(
    seed: int, maze: Maze, scenario: str, ticks: int
) -> dict[int, tuple[Edge, ...]]:
    """Build the predetermined event schedule for a scenario.

    Scenarios:

    * ``static`` — no events; the maze never changes.
    * ``shifting`` — every few ticks, 1–3 seeded edges toggle open/closed.
    * ``minotaur`` — an adversary that knows the initial maze (but not which
      algorithm is running) periodically closes an edge on or near the
      initial shortest route and opens a compensating closed edge
      elsewhere, so the labyrinth is rearranged rather than simply sealed.
      Picks are made against a simulated copy of the topology as the
      schedule is built, so a "close" really closes and an "open" really
      opens at its tick.

    Event ticks lie in ``[1, ticks)``; tick 0 always sees the initial maze.
    Deterministic per ``(seed, maze, scenario, ticks)``.  The caller's maze
    is not mutated.
    """
    if scenario not in SCENARIOS:
        raise ValueError(f"scenario must be one of {SCENARIOS}, got {scenario!r}")
    ticks = _validate_ticks(ticks)
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError(f"seed must be an int, got {seed!r}")
    if ticks <= 1 or scenario == "static":
        return {}

    rng = random.Random(f"labyrinth-events:{seed}:{scenario}:{ticks}")
    all_edges = list(maze.all_edges())
    if not all_edges:
        return {}

    events: dict[int, tuple[Edge, ...]] = {}

    if scenario == "shifting":
        interval = max(3, min(12, ticks // 30))
        tick = interval
        while tick < ticks:
            count = rng.randint(1, 3)
            chosen = tuple(sorted(rng.sample(all_edges, min(count, len(all_edges)))))
            events[tick] = chosen
            tick += interval
        return events

    # minotaur
    initial_path = dijkstra_path(maze)
    route_cells: list[Cell] = list(initial_path) if initial_path else [maze.start]
    route_edges = {
        normalise_edge(route_cells[i], route_cells[i + 1])
        for i in range(len(route_cells) - 1)
    }
    near_edges = {
        e
        for e in all_edges
        if e not in route_edges and (e[0] in route_cells or e[1] in route_cells)
    }
    working = maze.copy()
    interval = max(4, min(16, ticks // 24))
    tick = interval
    while tick < ticks:
        toggles: list[Edge] = []
        # Close an edge on (usually) or near (sometimes) the initial route,
        # falling back to the other pool, then anywhere open.
        if near_edges and rng.random() < 0.25:
            pools = [sorted(near_edges), sorted(route_edges), all_edges]
        else:
            pools = [sorted(route_edges), sorted(near_edges), all_edges]
        open_pool: list[Edge] = []
        for pool in pools:
            open_pool = [e for e in pool if working.is_open(*e)]
            if open_pool:
                break
        if open_pool:
            victim = rng.choice(open_pool)
            working.toggle_wall(*victim)
            toggles.append(victim)
        # Open a compensating closed edge away from the initial route.
        closed_elsewhere = [
            e for e in all_edges if e not in route_edges and not working.is_open(*e)
        ]
        if closed_elsewhere:
            gift = rng.choice(closed_elsewhere)
            working.toggle_wall(*gift)
            toggles.append(gift)
        if toggles:
            events[tick] = tuple(toggles)
        tick += interval
    return events


def _summarise(result: RouteResult, initial_shortest: int | None) -> dict:
    stretch = None
    if result.success and initial_shortest:
        stretch = result.steps / initial_shortest
    return {
        "algorithm": result.algorithm,
        "success": result.success,
        "reason": result.reason,
        "steps": result.steps,
        "backtracks": result.backtracks,
        "dead_ends": result.dead_ends,
        "visited": result.visited,
        "breadcrumb_writes": result.breadcrumb_writes,
        "breadcrumb_reads": result.breadcrumb_reads,
        "breadcrumb_overhead": result.breadcrumb_overhead,
        "messages": result.messages,
        "replans": result.replans,
        "max_thread_length": result.max_thread_length,
        "final_thread_length": len(result.final_thread),
        "max_tension": result.max_tension,
        "events_applied": result.events_applied,
        "thread_cuts": result.thread_cuts,
        "stretch": stretch,
    }


def run_scenario(
    seed: int,
    scenario: str,
    width: int = 21,
    height: int = 15,
    ticks: int | None = None,
    extra_openings: int | None = None,
) -> dict:
    """Run all four algorithms on one seeded scenario (simulation).

    Every algorithm receives the same generated maze and the identical
    predetermined event schedule, with ``ticks`` as its tick budget
    (default ``6 * width * height``).  Returns scenario metadata plus a
    per-algorithm summary under ``"algorithms"`` (also mirrored at top
    level by algorithm name for convenience).

    ``stretch`` is ``steps / initial_shortest_length`` where the denominator
    is the shortest-path length in edges on the *pre-event* topology.  Under
    changing topology it is only a reference ratio — openings can push it
    below 1 and closures can force detours — never a claim of dynamic
    optimality.  It is ``None`` when the run failed or no initial route
    exists.
    """
    if scenario not in SCENARIOS:
        raise ValueError(f"scenario must be one of {SCENARIOS}, got {scenario!r}")
    maze = make_maze(seed, width=width, height=height, extra_openings=extra_openings)
    if ticks is None:
        ticks = 6 * width * height
    ticks = _validate_ticks(ticks)
    events = make_events(seed, maze, scenario, ticks)
    initial_path = dijkstra_path(maze)
    initial_shortest = len(initial_path) - 1 if initial_path else None

    algorithms = {}
    for name in ALGORITHMS:
        result = ROUTES[name](maze, max_steps=ticks, events=events)
        algorithms[name] = _summarise(result, initial_shortest)

    report: dict = {
        "simulation": True,
        "seed": seed,
        "scenario": scenario,
        "width": width,
        "height": height,
        "ticks": ticks,
        "start": maze.start,
        "goal": maze.goal,
        "initial_shortest_length": initial_shortest,
        "event_ticks": len(events),
        "events_scheduled": sum(len(v) for v in events.values()),
        "stretch_definition": (
            "steps / initial shortest-path edges on the pre-event topology; "
            "a reference ratio under changing topology, not dynamic optimality"
        ),
        "algorithms": algorithms,
    }
    for name in ALGORITHMS:
        report[name] = algorithms[name]
    return report
