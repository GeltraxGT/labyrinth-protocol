"""Core model and routing algorithms for the Labyrinth Protocol simulation.

This is a grid simulation.  ``messages`` everywhere is a modelled
control-plane count (breadcrumb reads/writes, inspected edges, or packet-copy
edge traversals), not measured network traffic, and thread "tension" is a
dimensionless cost signal, not a physical force.

Shared semantics for every ``route_*`` function:

* The caller's maze is never mutated; each run works on a private copy.
* ``events`` is an optional predetermined schedule mapping a tick to edges
  whose open/closed state toggles *before* movement at that tick.  Every
  algorithm in a comparison can therefore be given the identical schedule.
* ``max_steps`` is the tick budget.  In each tick an algorithm either makes
  one successful cell-to-cell move or, when no move is currently possible
  but a future event inside the budget might change that, waits one tick.
  ``steps`` counts only successful moves (including backtracking), so
  ``steps <= max_steps`` always.  The default budget is ``20 * width *
  height`` ticks, comfortably above a full depth-first traversal.
* No algorithm ever crosses a closed edge, and all are deterministic.
* Failure ``reason`` is one of ``ok``, ``unreachable``, ``budget-exhausted``,
  ``blocked``, or ``no-route``.
"""

from __future__ import annotations

import heapq
import random
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

Cell = tuple[int, int]
Edge = tuple[Cell, Cell]

# Deterministic neighbour scan order: east, south, west, north.
_DIRECTIONS: tuple[Cell, ...] = ((1, 0), (0, 1), (-1, 0), (0, -1))

REASONS = ("ok", "unreachable", "budget-exhausted", "blocked", "no-route")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_cell(cell: object, name: str = "cell") -> Cell:
    if (
        not isinstance(cell, tuple)
        or len(cell) != 2
        or not _is_int(cell[0])
        or not _is_int(cell[1])
    ):
        raise ValueError(f"{name} must be a tuple of two ints, got {cell!r}")
    return (cell[0], cell[1])


def normalise_edge(a: Cell, b: Cell) -> Edge:
    """Return the canonical (sorted) edge between adjacent cells ``a``/``b``.

    Raises ``ValueError`` for identical or non-orthogonally-adjacent cells.
    """
    a = _validate_cell(a, "a")
    b = _validate_cell(b, "b")
    if abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1:
        raise ValueError(f"cells {a!r} and {b!r} are not orthogonally adjacent")
    return (a, b) if a < b else (b, a)


def _manhattan(a: Cell, b: Cell) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


class Maze:
    """A rectangular grid maze.  A wall is a closed edge between two cells.

    ``walls`` is an iterable of edges (each a pair of adjacent in-bounds
    cells); it is normalised and stored as a frozenset-like set internally.
    The default goal is the bottom-right cell.  Instances are mutable only
    through :meth:`toggle_wall`; routing functions copy before use.
    """

    __slots__ = ("width", "height", "start", "goal", "_walls")

    def __init__(
        self,
        width: int,
        height: int,
        walls: Iterable[Edge] = frozenset(),
        start: Cell = (0, 0),
        goal: Cell | None = None,
    ) -> None:
        if not _is_int(width) or width < 1:
            raise ValueError(f"width must be a positive int, got {width!r}")
        if not _is_int(height) or height < 1:
            raise ValueError(f"height must be a positive int, got {height!r}")
        self.width = width
        self.height = height
        self.start = _validate_cell(start, "start")
        self.goal = (
            (width - 1, height - 1) if goal is None else _validate_cell(goal, "goal")
        )
        for name, cell in (("start", self.start), ("goal", self.goal)):
            if not self.in_bounds(cell):
                raise ValueError(f"{name} {cell!r} is out of bounds")
        normalised: set[Edge] = set()
        for edge in walls:
            if not isinstance(edge, tuple) or len(edge) != 2:
                raise ValueError(f"wall must be a pair of cells, got {edge!r}")
            e = normalise_edge(edge[0], edge[1])
            if not (self.in_bounds(e[0]) and self.in_bounds(e[1])):
                raise ValueError(f"wall {e!r} is out of bounds")
            normalised.add(e)
        self._walls = normalised

    @property
    def walls(self) -> frozenset[Edge]:
        """The current walls as an immutable frozenset of normalised edges."""
        return frozenset(self._walls)

    def in_bounds(self, cell: Cell) -> bool:
        return (
            isinstance(cell, tuple)
            and len(cell) == 2
            and _is_int(cell[0])
            and _is_int(cell[1])
            and 0 <= cell[0] < self.width
            and 0 <= cell[1] < self.height
        )

    def is_open(self, a: Cell, b: Cell) -> bool:
        """True if ``a``/``b`` are adjacent in-bounds cells with no wall.

        Non-adjacent or out-of-bounds pairs are simply not open (``False``),
        which makes this safe to use as a traversal guard.
        """
        if not (self.in_bounds(a) and self.in_bounds(b)):
            return False
        if _manhattan(a, b) != 1:
            return False
        return ((a, b) if a < b else (b, a)) not in self._walls

    def neighbours(self, cell: Cell) -> tuple[Cell, ...]:
        """Open neighbours of ``cell`` in east, south, west, north order."""
        cell = _validate_cell(cell)
        if not self.in_bounds(cell):
            raise ValueError(f"cell {cell!r} is out of bounds")
        result = []
        for dx, dy in _DIRECTIONS:
            nxt = (cell[0] + dx, cell[1] + dy)
            if 0 <= nxt[0] < self.width and 0 <= nxt[1] < self.height:
                edge = (cell, nxt) if cell < nxt else (nxt, cell)
                if edge not in self._walls:
                    result.append(nxt)
        return tuple(result)

    def toggle_wall(self, a: Cell, b: Cell) -> bool:
        """Toggle the edge between adjacent in-bounds cells.

        Returns ``True`` if the edge is open after the toggle.
        """
        edge = normalise_edge(a, b)
        if not (self.in_bounds(edge[0]) and self.in_bounds(edge[1])):
            raise ValueError(f"edge {edge!r} is out of bounds")
        if edge in self._walls:
            self._walls.discard(edge)
            return True
        self._walls.add(edge)
        return False

    def copy(self) -> Maze:
        return Maze(self.width, self.height, self._walls, self.start, self.goal)

    def all_edges(self) -> tuple[Edge, ...]:
        """Every internal adjacent pair, sorted."""
        edges = []
        for y in range(self.height):
            for x in range(self.width):
                if x + 1 < self.width:
                    edges.append(((x, y), (x + 1, y)))
                if y + 1 < self.height:
                    edges.append(((x, y), (x, y + 1)))
        return tuple(sorted(edges))

    def open_edges(self) -> tuple[Edge, ...]:
        """Every traversable edge, sorted."""
        return tuple(e for e in self.all_edges() if e not in self._walls)

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Maze)
            and self.width == other.width
            and self.height == other.height
            and self.start == other.start
            and self.goal == other.goal
            and self._walls == other._walls
        )

    def __repr__(self) -> str:
        return (
            f"Maze({self.width}, {self.height}, walls={len(self._walls)} edges, "
            f"start={self.start!r}, goal={self.goal!r})"
        )


def make_maze(
    seed: int,
    width: int = 21,
    height: int = 15,
    extra_openings: int | None = None,
) -> Maze:
    """Build a deterministic connected maze for ``seed``.

    A randomised depth-first spanning tree guarantees every cell is
    reachable; then ``extra_openings`` additional walls (chosen with the
    same seeded RNG) are removed to create loops.  The default is about one
    extra opening per sixteen cells.  ``extra_openings`` is bounded: values
    above the number of remaining walls are capped, negative values raise.
    Start is top-left, goal bottom-right.
    """
    if not _is_int(seed):
        raise ValueError(f"seed must be an int, got {seed!r}")
    if not _is_int(width) or width < 1:
        raise ValueError(f"width must be a positive int, got {width!r}")
    if not _is_int(height) or height < 1:
        raise ValueError(f"height must be a positive int, got {height!r}")
    cells = width * height
    if extra_openings is None:
        extra_openings = cells // 16
    if not _is_int(extra_openings) or extra_openings < 0:
        raise ValueError(
            f"extra_openings must be a non-negative int, got {extra_openings!r}"
        )

    rng = random.Random(f"labyrinth-maze:{seed}:{width}x{height}")
    # Start from every internal edge walled, carve a spanning tree.
    probe = Maze(width, height)
    walls: set[Edge] = set(probe.all_edges())
    visited: set[Cell] = {(0, 0)}
    stack: list[Cell] = [(0, 0)]
    while stack:
        cell = stack[-1]
        options = []
        for dx, dy in _DIRECTIONS:
            nxt = (cell[0] + dx, cell[1] + dy)
            if probe.in_bounds(nxt) and nxt not in visited:
                options.append(nxt)
        if not options:
            stack.pop()
            continue
        nxt = rng.choice(options)
        walls.discard(normalise_edge(cell, nxt))
        visited.add(nxt)
        stack.append(nxt)

    remaining = sorted(walls)
    rng.shuffle(remaining)
    for edge in remaining[:extra_openings]:
        walls.discard(edge)
    return Maze(width, height, frozenset(walls))


@dataclass(frozen=True)
class RouteResult:
    """Outcome of one routing run (simulation; see module docstring).

    ``path`` is every cell actually occupied, in order, including repeats
    and backtracks, so ``steps == len(path) - 1``.  ``visited`` counts
    distinct cells occupied.  ``final_thread`` is Ariadne's thread at the
    end (empty for the baselines, which carry no thread); likewise
    ``max_thread_length``/``max_tension`` are zero for baselines.
    ``replans`` counts plans computed after the first (oracle replans,
    flooding re-floods).  ``thread_cuts`` counts topology events that closed
    an edge of Ariadne's thread.
    """

    algorithm: str
    success: bool
    reason: str
    path: tuple[Cell, ...]
    final_thread: tuple[Cell, ...] = ()
    steps: int = 0
    backtracks: int = 0
    dead_ends: int = 0
    visited: int = 0
    breadcrumb_writes: int = 0
    breadcrumb_reads: int = 0
    messages: int = 0
    replans: int = 0
    max_thread_length: int = 0
    max_tension: float = 0.0
    events_applied: int = 0
    thread_cuts: int = 0

    @property
    def breadcrumb_overhead(self) -> int:
        return self.breadcrumb_writes + self.breadcrumb_reads

    @property
    def final_cell(self) -> Cell | None:
        return self.path[-1] if self.path else None


def dijkstra_path_with_stats(
    maze: Maze, start: Cell | None = None, goal: Cell | None = None
) -> tuple[tuple[Cell, ...] | None, int]:
    """Shortest path plus the number of edges inspected while finding it.

    ``inspected`` counts each open edge examined when relaxing from a settled
    cell; it is the modelled message cost charged to the oracle.  Ties are
    broken deterministically by cell coordinates.
    """
    start = maze.start if start is None else _validate_cell(start, "start")
    goal = maze.goal if goal is None else _validate_cell(goal, "goal")
    for name, cell in (("start", start), ("goal", goal)):
        if not maze.in_bounds(cell):
            raise ValueError(f"{name} {cell!r} is out of bounds")
    if start == goal:
        return (start,), 0
    dist: dict[Cell, int] = {start: 0}
    parent: dict[Cell, Cell] = {}
    heap: list[tuple[int, Cell]] = [(0, start)]
    settled: set[Cell] = set()
    inspected = 0
    while heap:
        d, cell = heapq.heappop(heap)
        if cell in settled:
            continue
        settled.add(cell)
        if cell == goal:
            break
        for nxt in maze.neighbours(cell):
            inspected += 1
            nd = d + 1
            if nxt not in dist or nd < dist[nxt]:
                dist[nxt] = nd
                parent[nxt] = cell
                heapq.heappush(heap, (nd, nxt))
    if goal not in dist:
        return None, inspected
    path = [goal]
    while path[-1] != start:
        path.append(parent[path[-1]])
    path.reverse()
    return tuple(path), inspected


def dijkstra_path(
    maze: Maze, start: Cell | None = None, goal: Cell | None = None
) -> tuple[Cell, ...] | None:
    """Shortest open path from ``start`` to ``goal``, or ``None``."""
    return dijkstra_path_with_stats(maze, start, goal)[0]


# ---------------------------------------------------------------------------
# Shared run scaffolding
# ---------------------------------------------------------------------------


@dataclass
class _Run:
    """Mutable per-run state shared by the routing algorithms."""

    maze: Maze  # private working copy
    events: dict[int, tuple[Edge, ...]]
    max_steps: int
    path: list[Cell] = field(default_factory=list)
    events_applied: int = 0

    @property
    def current(self) -> Cell:
        return self.path[-1]

    def apply_events(self, tick: int) -> tuple[Edge, ...]:
        """Toggle this tick's scheduled edges; return edges that closed."""
        closed = []
        for a, b in self.events.get(tick, ()):
            now_open = self.maze.toggle_wall(a, b)
            self.events_applied += 1
            if not now_open:
                closed.append(normalise_edge(a, b))
        return tuple(closed)

    def has_future_event(self, tick: int) -> bool:
        return any(tick < t < self.max_steps for t in self.events)

    def move_to(self, cell: Cell) -> None:
        if not self.maze.is_open(self.current, cell):
            raise AssertionError(f"refusing to cross closed edge to {cell!r}")
        self.path.append(cell)

    def result(self, algorithm: str, success: bool, reason: str, **kw) -> RouteResult:
        return RouteResult(
            algorithm=algorithm,
            success=success,
            reason=reason,
            path=tuple(self.path),
            steps=len(self.path) - 1,
            visited=len(set(self.path)),
            events_applied=self.events_applied,
            **kw,
        )


def _prepare(
    maze: Maze,
    max_steps: int | None,
    events: Mapping[int, Sequence[Edge]] | None,
) -> _Run:
    if not isinstance(maze, Maze):
        raise ValueError(f"maze must be a Maze, got {type(maze).__name__}")
    if max_steps is None:
        max_steps = 20 * maze.width * maze.height
    if not _is_int(max_steps) or max_steps < 0:
        raise ValueError(f"max_steps must be a non-negative int, got {max_steps!r}")
    normalised: dict[int, tuple[Edge, ...]] = {}
    if events:
        for tick, edges in events.items():
            if not _is_int(tick) or tick < 0:
                raise ValueError(f"event tick must be a non-negative int, got {tick!r}")
            checked = []
            for edge in edges:
                if not isinstance(edge, tuple) or len(edge) != 2:
                    raise ValueError(f"event edge must be a pair of cells, got {edge!r}")
                e = normalise_edge(edge[0], edge[1])
                if not (maze.in_bounds(e[0]) and maze.in_bounds(e[1])):
                    raise ValueError(f"event edge {e!r} is out of bounds")
                checked.append(e)
            if checked:
                normalised[tick] = tuple(checked)
    run = _Run(maze=maze.copy(), events=normalised, max_steps=max_steps)
    run.path.append(maze.start)
    return run


# ---------------------------------------------------------------------------
# Ariadne: local exploration with breadcrumbs and a thread
# ---------------------------------------------------------------------------


def route_ariadne(
    maze: Maze,
    max_steps: int | None = None,
    events: Mapping[int, Sequence[Edge]] | None = None,
) -> RouteResult:
    """Route with only local knowledge: the Ariadne thread and breadcrumbs.

    The agent knows its current cell, which neighbouring edges are open, the
    goal coordinates (a compass heuristic), its thread (the stack of cells
    from the entrance — or from the last thread cut — to the current cell),
    and breadcrumb counts left on cells it has occupied.  It never inspects
    non-neighbour topology and never runs a global search.

    Each tick it leaves a breadcrumb on arrival (counted as a write) and
    reads the breadcrumb count of every open neighbour not currently on the
    thread (counted as reads).  Forward neighbours are ranked by
    (breadcrumb count, Manhattan distance to goal, cell coordinates), but
    only an unvisited neighbour (breadcrumb count zero) is ever preferred
    over backtracking: re-entering an already-explored subtree instead of
    unwinding the thread would loop forever.  With no unvisited forward
    neighbour it backtracks along the thread, counting a dead end.  This is
    depth-first exploration guided by marks and compass, so in a static
    connected maze it always reaches the goal within twice the number of
    open edges.  A consequence, reported honestly in results, is that
    breadcrumbs record visits, not routes: after a thread cut the agent
    cannot navigate back through already-visited cells to territory it
    explored earlier.

    Tension at a point is ``len(thread) / max(1, Manhattan(start, current))``
    — a dimensionless cost signal for how much thread is paid out relative
    to straight-line progress.  It is uncapped; because the thread is a
    simple path from its base, tension is at least 1 and at most the number
    of cells.  The maximum over the run is reported.

    If a topology event closes an edge of the thread, the thread is cut:
    each such closure is counted in ``thread_cuts`` and only the segment
    from the cut nearest the agent to the agent is kept.  The lost segment
    is *not* silently repaired — breadcrumbs remain, but the way back along
    the thread is gone.  If the agent is then stuck with no forward
    neighbour and no thread to backtrack along, it waits for a future event
    inside the budget, else fails ``blocked`` (``unreachable`` when it
    exhausts exploration from the entrance without ever being cut off).
    """
    run = _prepare(maze, max_steps, events)
    start, goal = maze.start, maze.goal
    thread: list[Cell] = [start]
    breadcrumbs: dict[Cell, int] = {start: 1}
    writes = 1
    reads = 0
    backtracks = 0
    dead_ends = 0
    thread_cuts = 0
    max_thread = 1
    max_tension = 1.0

    def tension() -> float:
        return len(thread) / max(1, _manhattan(start, run.current))

    def finish(success: bool, reason: str) -> RouteResult:
        return run.result(
            "ariadne",
            success,
            reason,
            final_thread=tuple(thread),
            backtracks=backtracks,
            dead_ends=dead_ends,
            breadcrumb_writes=writes,
            breadcrumb_reads=reads,
            messages=writes + reads,
            max_thread_length=max_thread,
            max_tension=max_tension,
            thread_cuts=thread_cuts,
        )

    if start == goal:
        return finish(True, "ok")

    for tick in range(run.max_steps):
        closed = run.apply_events(tick)
        if closed and len(thread) > 1:
            thread_edges = {
                normalise_edge(thread[i], thread[i + 1]): i
                for i in range(len(thread) - 1)
            }
            cut_points = [thread_edges[e] for e in closed if e in thread_edges]
            if cut_points:
                thread_cuts += len(cut_points)
                # Keep only the segment on the agent's side of the cut
                # nearest the agent; the rest of the thread is lost.
                del thread[: max(cut_points) + 1]
        max_tension = max(max_tension, tension())

        on_thread = set(thread)
        neighbours = [c for c in run.maze.neighbours(run.current) if c not in on_thread]
        reads += len(neighbours)
        candidates = [c for c in neighbours if breadcrumbs.get(c, 0) == 0]
        if candidates:
            nxt = min(
                candidates,
                key=lambda c: (breadcrumbs.get(c, 0), _manhattan(c, goal), c),
            )
            run.move_to(nxt)
            thread.append(nxt)
            breadcrumbs[nxt] = breadcrumbs.get(nxt, 0) + 1
            writes += 1
        elif len(thread) > 1:
            # Dead end of exploration: backtrack along the thread.  The
            # thread edge is open by construction (cuts truncate above).
            dead_ends += 1
            backtracks += 1
            nxt = thread[-2]
            run.move_to(nxt)
            thread.pop()
            breadcrumbs[nxt] = breadcrumbs.get(nxt, 0) + 1
            writes += 1
        elif run.has_future_event(tick):
            continue  # wait one tick; a wall may open
        else:
            reason = "blocked" if thread_cuts or thread[0] != start else "unreachable"
            return finish(False, reason)

        max_thread = max(max_thread, len(thread))
        max_tension = max(max_tension, tension())
        if run.current == goal:
            return finish(True, "ok")

    return finish(False, "budget-exhausted")


# ---------------------------------------------------------------------------
# Baselines
# ---------------------------------------------------------------------------


def route_oracle(
    maze: Maze,
    max_steps: int | None = None,
    events: Mapping[int, Sequence[Edge]] | None = None,
) -> RouteResult:
    """Global-knowledge comparator: Dijkstra replanning as topology changes.

    The oracle replans on the first tick and on any tick where topology
    events were applied, then moves one cell along the fresh shortest path.
    Modelled messages are the edges inspected by those Dijkstra runs.
    ``replans`` counts plans after the first.  This is an upper-bound
    comparator with a global map, not deployable local routing.  If no path
    currently exists it waits for a future event inside the budget, else
    fails ``unreachable``.
    """
    run = _prepare(maze, max_steps, events)
    goal = maze.goal
    plan: tuple[Cell, ...] | None = None
    plans = 0
    messages = 0

    def finish(success: bool, reason: str) -> RouteResult:
        return run.result(
            "oracle",
            success,
            reason,
            messages=messages,
            replans=max(0, plans - 1),
        )

    if run.current == goal:
        return finish(True, "ok")

    for tick in range(run.max_steps):
        applied_before = run.events_applied
        run.apply_events(tick)
        topology_changed = run.events_applied != applied_before
        if plans == 0 or topology_changed:
            plan, inspected = dijkstra_path_with_stats(run.maze, run.current, goal)
            plans += 1
            messages += inspected
        if plan is None:
            if run.has_future_event(tick):
                continue
            return finish(False, "unreachable")
        # plan[0] is the current cell; step to plan[1].
        run.move_to(plan[1])
        plan = plan[1:]
        if run.current == goal:
            return finish(True, "ok")

    return finish(False, "budget-exhausted")


def _flood(maze: Maze, start: Cell, goal: Cell) -> tuple[tuple[Cell, ...] | None, int]:
    """Breadth-first flood discovery; return (path, copy traversals).

    Model: each reached cell forwards a packet copy along every open edge
    except the one the copy arrived on.  Every such forwarding counts one
    modelled message, including copies that arrive at already-reached
    cells.  Discovery stops the moment a copy reaches the goal.  This is a
    simplified accounting model, not a radio or network stack.
    """
    if start == goal:
        return (start,), 0
    parent: dict[Cell, Cell | None] = {start: None}
    queue: list[Cell] = [start]
    messages = 0
    found = False
    while queue and not found:
        cell = queue.pop(0)
        for nxt in maze.neighbours(cell):
            if nxt == parent[cell]:
                continue
            messages += 1
            if nxt not in parent:
                parent[nxt] = cell
                if nxt == goal:
                    found = True
                    break
                queue.append(nxt)
    if goal not in parent:
        return None, messages
    path = [goal]
    while path[-1] != start:
        prev = parent[path[-1]]
        assert prev is not None
        path.append(prev)
    path.reverse()
    return tuple(path), messages


def route_flooding(
    maze: Maze,
    max_steps: int | None = None,
    events: Mapping[int, Sequence[Edge]] | None = None,
) -> RouteResult:
    """Flood/BFS discovery baseline.

    When no valid discovered path remains, the agent floods from its current
    cell (packet-copy edge traversals counted as modelled messages),
    follows the discovered path one cell per tick, and re-floods if the
    next edge has closed.  ``replans`` counts floods after the first.  If a
    flood finds no path, it waits for a future event inside the budget
    before flooding again, else fails ``unreachable``.  This does not model
    a real radio/network stack.
    """
    run = _prepare(maze, max_steps, events)
    goal = maze.goal
    plan: tuple[Cell, ...] | None = None
    floods = 0
    messages = 0
    needs_flood = True

    def finish(success: bool, reason: str) -> RouteResult:
        return run.result(
            "flooding",
            success,
            reason,
            messages=messages,
            replans=max(0, floods - 1),
        )

    if run.current == goal:
        return finish(True, "ok")

    for tick in range(run.max_steps):
        applied_before = run.events_applied
        run.apply_events(tick)
        topology_changed = run.events_applied != applied_before
        if plan is not None and not run.maze.is_open(run.current, plan[1]):
            plan = None
            needs_flood = True
        if plan is None and topology_changed:
            needs_flood = True
        if needs_flood:
            plan, copies = _flood(run.maze, run.current, goal)
            floods += 1
            messages += copies
            needs_flood = False
        if plan is None:
            if run.has_future_event(tick):
                continue  # wait; re-flood only once topology changes
            return finish(False, "unreachable")
        run.move_to(plan[1])
        plan = plan[1:]
        if run.current == goal:
            return finish(True, "ok")

    return finish(False, "budget-exhausted")


def route_static(
    maze: Maze,
    max_steps: int | None = None,
    events: Mapping[int, Sequence[Edge]] | None = None,
) -> RouteResult:
    """Static-route baseline: one initial Dijkstra path, no adaptation.

    The path is computed on the initial topology (before any events) and
    followed one cell per tick while events toggle around it.  If a wall
    closes across the next edge the run fails ``blocked``; if no initial
    path exists it fails ``no-route`` even if a later event would open one.
    Modelled messages are zero: a static route does no control-plane work.
    """
    run = _prepare(maze, max_steps, events)
    goal = maze.goal
    plan = dijkstra_path(maze, maze.start, goal)

    def finish(success: bool, reason: str) -> RouteResult:
        return run.result("static", success, reason)

    if run.current == goal:
        return finish(True, "ok")
    if plan is None:
        return finish(False, "no-route")

    for tick in range(run.max_steps):
        run.apply_events(tick)
        if not run.maze.is_open(run.current, plan[1]):
            return finish(False, "blocked")
        run.move_to(plan[1])
        plan = plan[1:]
        if run.current == goal:
            return finish(True, "ok")

    return finish(False, "budget-exhausted")


ALGORITHMS = ("ariadne", "oracle", "flooding", "static")

ROUTES = {
    "ariadne": route_ariadne,
    "oracle": route_oracle,
    "flooding": route_flooding,
    "static": route_static,
}
