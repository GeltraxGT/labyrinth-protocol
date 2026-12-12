# CONTRACT — Labyrinth Protocol (binding)

Maze routing with an Ariadne thread: a request enters without a global map,
leaves breadcrumbs, keeps a thread (stack) back toward the entrance, explores
locally, and backtracks from dead ends. A minotaur adversary moves walls while
the request is inside. Thread tension is modelled from thread length and slack;
it is a cost signal, not physical force. Simulation, labelled everywhere.
Python standard library only. Identity
GeltraxGT <88043201+GeltraxGT@users.noreply.github.com>. Real PRs/issues, no
backdating, never credentials. Geltrax69 untouched.

Owner confirmation relayed verbatim to every worker:
"I confirm you may go ahead in all ten crazy-slate-6 clones despite the execution-risk check: write and run code, PRs, merge, benchmarks, deploy Pages" (2026-12-13).

## Shared model and vocabulary

- Cells are `(x, y)` integer tuples in a rectangular grid.
- An edge is a normalised pair of orthogonally adjacent cells.
- A wall is a closed edge. Open edges can be traversed in either direction.
- Topology events are scheduled by tick: before movement at that tick, each
  listed edge toggles open/closed. Every algorithm in a comparison receives
  the same initial maze and the same predetermined event schedule.
- `steps` counts successful cell-to-cell moves, including backtracking.
- `messages` is a modelled control-plane count, not measured network traffic:
  breadcrumb writes/reads for Ariadne, inspected edges for oracle replans,
  packet-copy edge traversals for flooding, and zero for a static route.
- Success means reaching the goal within the tick budget. Failure reasons are
  words: `ok`, `unreachable`, `budget-exhausted`, `blocked`, or `no-route`.
- No algorithm may mutate the caller's maze.

## Slice A (core) — clone ~/workspace/labyrinth-protocol-a, branch slice-a-core

Package `labyrinth/`:

- `core.py`:
  - `Cell = tuple[int, int]` and `Edge = tuple[Cell, Cell]`.
  - `normalise_edge(a, b) -> Edge`, rejecting non-adjacent cells.
  - `Maze(width, height, walls=frozenset(), start=(0, 0), goal=None)` with
    validation, `in_bounds(cell)`, `neighbours(cell)` (open neighbours only,
    deterministic order), `is_open(a, b)`, `toggle_wall(a, b)`, `copy()`,
    `open_edges()`, and `all_edges()`. Default goal is bottom-right.
  - `make_maze(seed, width=21, height=15, extra_openings=...) -> Maze`:
    deterministic connected maze (spanning-tree passages plus a bounded number
    of extra loops), start top-left and goal bottom-right.
  - `RouteResult` dataclass with at least: `algorithm`, `success`, `reason`,
    `path` (cells actually traversed, including repeats/backtracks),
    `final_thread`, `steps`, `backtracks`, `dead_ends`, `visited`,
    `breadcrumb_writes`, `breadcrumb_reads`, `messages`, `replans`,
    `max_thread_length`, `max_tension`, `events_applied`.
  - `dijkstra_path(maze, start=None, goal=None) -> tuple[Cell, ...] | None`
    and a stats-returning helper if needed for oracle message accounting.
  - `route_ariadne(maze, max_steps=None, events=None) -> RouteResult`:
    local exploration only. It may use current cell, open neighbours, goal
    coordinates as a compass heuristic, its thread, and breadcrumb counts. It
    must not call Dijkstra/BFS or inspect non-neighbour topology. Prefer
    neighbours not currently on the thread, then lower breadcrumb count, then
    lower Manhattan distance to goal, with deterministic tie-breaking. Leave
    a breadcrumb on arrival, count neighbour breadcrumb reads, push/pop the
    thread, backtrack when no forward neighbour is available, and handle a
    wall closing behind/ahead without teleporting or crossing a closed edge.
    Tension at a point is `len(thread) / max(1, Manhattan(start, current))`
    capped/documented in code; report the maximum. If the thread is cut by a
    topology event, count/handle it explicitly rather than silently repairing
    global knowledge.
  - `route_oracle(...)`: global-knowledge Dijkstra replanning as topology
    changes; move one cell per tick; count replans and inspected edges as
    modelled messages. This is an upper-bound comparator, not deployable
    local routing.
  - `route_flooding(...)`: flood/BFS discovery from the current cell when no
    valid discovered path remains; count packet-copy edge traversals as
    messages, follow the discovered path, and re-flood if the next edge has
    closed. Do not claim this models a real radio/network stack.
  - `route_static(...)`: compute one initial Dijkstra path and follow it;
    if a later wall blocks it, fail with `blocked` (no adaptation).
  - All route functions accept the same optional predetermined
    `events: Mapping[int, Sequence[Edge]]` and `max_steps`, apply events at
    tick boundaries, never cross closed edges, and are deterministic.
- `sim.py`:
  - `make_events(seed, maze, scenario, ticks) -> dict[int, tuple[Edge, ...]]`
    for scenarios `static`, `shifting`, and `minotaur`. `shifting` toggles
    seeded edges periodically. `minotaur` adversarially closes edges on/near
    the initial shortest route at predetermined ticks and opens compensating
    edges elsewhere; it must not know which algorithm is running. Events may
    disconnect the goal — that is a measured outcome, not hidden.
  - `run_scenario(seed, scenario, width=21, height=15, ticks=...) -> dict`
    returning scenario metadata plus per-algorithm success, steps, backtracks,
    dead ends, visited, breadcrumb overhead, messages, replans, max thread,
    max tension, initial shortest length, and stretch where meaningful.
    Stretch must be defined carefully under changing topology (for example
    steps / initial shortest edges) and never presented as dynamic optimality.
  - Deterministic per seed; identical schedule for all algorithms.
- `__init__.py` exports the public API.
- Tests `tests/test_core.py` and `tests/test_sim.py` (unittest): maze
  validation/connectivity/determinism, Dijkstra correctness, Ariadne reaches
  goal in static connected mazes, dead-end backtracking, breadcrumbs/thread
  invariants, no closed-edge traversal under events, oracle/flooding/static
  behaviour, minotaur schedule determinism/fairness, caller maze unmutated,
  unreachable/budget failures, and tension bounds.

## Slice B (SPEC + bench + CLI) — clone ~/workspace/labyrinth-protocol-b, branch slice-b-spec-bench

- `SPEC.md`, RFC-style and explicitly not IETF: terminology, maze/thread/
  breadcrumb model, local decision rule, backtracking, thread tension,
  topology-event timing, minotaur adversary, oracle/flooding/static baselines,
  message accounting, failure modes, attacks (breadcrumb spoofing/erasure,
  thread cutting, wall-moving denial of service, goal-compass lying), privacy
  (breadcrumbs reveal routes), and honest limits (grid simulation, compass
  heuristic, predetermined events, modelled messages, oracle is an upper
  bound, flooding model is simplified).
- `bench/run_bench.py`: imports `labyrinth.sim`; if core is absent, exits 2
  and refuses to fabricate. Runs scenarios `static`, `shifting`, `minotaur`
  over at least 20 seeds, aggregates success/steps/backtracks/messages/
  breadcrumb overhead/max tension/stretch, and writes `bench/results.json`
  with generated-by metadata and scenario definitions. Do not commit
  `results.json` in the slice PR; integration generates real numbers.
- `bin/labyrinth` executable CLI: `demo|bench|route` as appropriate, exit
  codes 0 success / 2 refusal or no route / 1 usage error. Demo prints a small
  maze/thread walkthrough and refuses with exit 2 if core is absent. Exec bit
  `100755` in git.
- Tests `tests/test_bench.py`: refusal/skip paths without core, CLI usage and
  exit-code behaviour where possible without fabricating benchmark results.

## Slice C (demo) — clone ~/workspace/labyrinth-protocol-c, branch slice-c-demo

- `web/index.html` + `web/labyrinth.js` (CSS inline acceptable): canvas or
  DOM maze, entrance/goal, Ariadne thread drawn as a line, breadcrumbs,
  current position, dead-end/backtrack indication, minotaur wall moves, and
  controls for step, run/pause, reset/new maze, scenario selection, and speed.
  Counters in words: steps, backtracks, breadcrumbs, thread length/tension,
  walls moved, success/failure. Optional oracle/flooding comparison counters
  only if clearly labelled as an in-browser simulation.
- Honest label: in-browser simulation mirroring the core rules, not
  byte-identical to Python. Loading state, keyboard controls, visible focus,
  status in words not colour alone, `prefers-reduced-motion`, responsive
  layout, zero external resources.
- Root `index.html` redirects to `web/`.
- Tests `tests/test_demo.py`: files exist, no external URLs/resources,
  simulation label and key controls/status text present.

## Integration (coordinator)

Merge slice PRs only after green CI (Python 3.10 + 3.12). Generate real
benchmark results, capture screenshots/GIF with headless Chromium on a unique
port plus ffmpeg, write the full README with honest losses, fix exec bits if
API push drops them, verify a fresh clone and final-main CI, and confirm live
Pages returns 200. Close slice/integration issues through real PRs.
