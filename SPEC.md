# Labyrinth Protocol — Specification

Status: Experimental simulation specification. This document is written in an
RFC style for readability. It is **explicitly not an IETF RFC**, not an
Internet Standard, and not a proposal to any standards body. No IANA registry
is requested or implied.

This is a simulation, labelled everywhere it appears. Nothing here is a
deployable network protocol, and no result from the accompanying code should
be read as a measurement of a real network, radio, or routing system.

## Abstract

Labyrinth Protocol models maze routing with an Ariadne thread. A request
enters a rectangular grid maze without a global map, leaves breadcrumbs in
cells it visits, keeps a thread (a stack) back toward the entrance, explores
locally, and backtracks out of dead ends. While the request is inside, a
"minotaur" adversary may move walls according to a predetermined schedule.
Thread tension is modelled from thread length and slack; it is a cost signal,
not a physical force.

Three comparators bound the idea: an oracle with global knowledge that
replans with Dijkstra's algorithm, a flooding/BFS discovery model, and a
static route that never adapts.

## 1. Terminology

The key words "must", "must not", and "should" in this document describe
invariants of the simulation, not interoperability requirements.

- **Cell**: an `(x, y)` pair of integers in a rectangular grid of a given
  width and height. `(0, 0)` is the top-left cell.
- **Edge**: a normalised pair of orthogonally adjacent cells. Normalised
  means the pair is stored in a canonical order, so the edge between two
  cells has one representation regardless of traversal direction.
  Non-adjacent cells do not form an edge and must be rejected.
- **Wall**: a closed edge. An **open edge** can be traversed in either
  direction. There are no one-way edges and no weighted edges.
- **Entrance / start**: the cell a request starts in, by default `(0, 0)`.
- **Goal**: the cell the request must reach, by default the bottom-right
  cell.
- **Thread**: the stack of cells on the current route back toward the
  entrance. Pushing records forward progress; popping is backtracking.
- **Breadcrumb**: a per-cell visit count left by the request. Breadcrumbs
  are local memory stored in the maze, not messages sent anywhere.
- **Tick**: one discrete time step. In one tick a request makes at most one
  successful cell-to-cell move.
- **Topology event**: a scheduled wall change (see Section 6).
- **Minotaur**: the adversary that moves walls (see Section 7).
- **Steps**: the count of successful cell-to-cell moves, including
  backtracking moves. Failed attempts to cross a closed edge are not steps;
  a correct implementation never attempts one.
- **Messages**: a modelled control-plane count, defined per algorithm in
  Section 9. Messages are not measured network traffic.
- **Stretch**: steps divided by the initial shortest-path length in edges.
  See Section 10 for why this must not be read as dynamic optimality.

Failure and success are reported in words, one of: `ok`, `unreachable`,
`budget-exhausted`, `blocked`, or `no-route`.

## 2. Maze model

A maze is a rectangular grid with a set of walls (closed edges), a start,
and a goal. Implementations must validate dimensions and that start and goal
are in bounds. Neighbours of a cell are its open neighbours only, returned
in a deterministic order so that every run with the same seed is identical.

Generated mazes are deterministic per seed: a spanning-tree set of passages
guarantees the maze is connected, plus a bounded number of extra openings
that create loops. Connectivity of the *initial* maze is guaranteed;
connectivity after topology events is not (Section 6).

No algorithm may mutate the caller's maze. Routing works on its own copy;
topology events change that copy, never the original.

## 3. The Ariadne algorithm (local exploration)

Ariadne is the subject of this specification. It is a local algorithm: at
each tick it may use only

- its current cell,
- which of the current cell's edges are open,
- the goal coordinates, as a compass heuristic (Manhattan distance),
- its thread, and
- breadcrumb counts of neighbouring cells.

It must not run Dijkstra, BFS, or any other global search, and must not
inspect the topology of non-neighbouring cells. The compass is a heuristic,
not knowledge: Manhattan distance ignores walls, so it can and does lead
the request into dead ends. That is the point of the exercise.

### 3.1 Local decision rule

On arrival at a cell, Ariadne leaves a breadcrumb (incrementing that cell's
count) and pushes the cell onto the thread. To choose the next move it
considers the open neighbours and prefers, in order:

1. neighbours not currently on the thread (forward progress over retreat),
2. lower breadcrumb count (less-visited cells first),
3. lower Manhattan distance to the goal (the compass),
4. a deterministic tie-break (for example, coordinate order).

Reading a neighbour's breadcrumb count is counted (Section 9). The chosen
neighbour is entered only if the edge to it is open at movement time.

### 3.2 Backtracking and dead ends

If no forward neighbour is available — every open neighbour is on the
thread or has been exhausted — the request backtracks: it pops the thread
and moves to the new top of the stack, provided that edge is still open.
A cell with no forward neighbour is a dead end and is counted as such.
Backtracking moves count as steps, exactly like forward moves; hiding them
would flatter the algorithm.

In a static connected maze this rule is a depth-first exploration with a
compass bias, and it reaches the goal. The cost is the backtracking, which
is reported, not hidden.

### 3.3 Walls closing ahead and behind

Topology events can close the edge the request intended to take, or the
edge behind it on the thread. Ariadne must handle both without teleporting
and without crossing a closed edge:

- If the intended forward edge has closed, the request re-chooses among the
  currently open neighbours using the same local rule.
- If the edge back along the thread has closed, the thread is **cut**. The
  implementation must count and handle this explicitly — for example by
  treating the severed portion as unreachable and continuing local
  exploration from the current cell — rather than silently repairing the
  thread with global knowledge it is not allowed to have. A cut thread
  means the guaranteed way home is gone; pretending otherwise would be
  fabricating a capability.

## 4. Thread tension

Thread tension is a cost signal derived from how much thread is out versus
how far the request has actually got from the entrance:

```
tension = len(thread) / max(1, Manhattan(start, current))
```

A tension near 1 means the thread is nearly taut: the route back is about
as long as the straight-line distance. Higher tension means slack,
detours, and dead-end excursions are stored in the thread. The maximum
tension over a run is reported. Tension is capped/documented in code so it
stays finite at the entrance, where the Manhattan distance is zero.

Tension is not a physical force, not a latency, and not a measured
quantity. It is a dimensionless ratio invented for this simulation to make
"how tangled is the route home" visible as one number.

## 5. Breadcrumbs

Each arrival increments the current cell's breadcrumb count. Neighbour
counts are read when choosing a move. Breadcrumb writes and reads are
counted separately and together form the breadcrumb overhead reported by
benchmarks.

Breadcrumbs are the algorithm's only memory in the maze itself, and they
are also its privacy problem: a breadcrumb trail reveals where the request
has been (Section 12).

## 6. Topology events and timing

Topology events are scheduled by tick. Before movement at a tick, each edge
listed for that tick toggles: open becomes closed, closed becomes open.
Only then does the request move. This ordering is part of the model; an
implementation that moves first and toggles second is simulating a
different, easier problem.

Every algorithm in a comparison receives the same initial maze and the same
predetermined event schedule. The schedule is fixed before any algorithm
runs and does not adapt to what an algorithm does (the minotaur of
Section 7 is predetermined too, even though it is adversarial in design).

Events may disconnect the goal. That is a measured outcome, reported as a
failure reason in words, not an error to be hidden or a run to be
discarded.

Success means reaching the goal within the tick/step budget. Exhausting
the budget is `budget-exhausted`; a goal that cannot be reached is
`unreachable` or `no-route`; a static route stopped by a wall is
`blocked`.

## 7. The minotaur adversary

Three scenarios exercise the algorithms:

- **static**: no topology events. The maze never changes.
- **shifting**: seeded edges toggle periodically. The changes are random
  with respect to the route; nobody is aiming at the request.
- **minotaur**: an adversary closes edges on or near the initial shortest
  route at predetermined ticks and opens compensating edges elsewhere, so
  the maze stays interesting rather than simply sealing shut.

The minotaur schedule is computed from the initial maze and the seed only.
It must not know which algorithm is running, and the identical schedule is
replayed against every algorithm. An adversary that watched the request
and reacted would be a stronger (and different) model; this one is
deliberately predetermined so comparisons stay fair and reproducible. That
is a limitation, stated plainly: a real adaptive adversary would do worse
things than this minotaur.

## 8. Baselines

Baselines exist to bound Ariadne, not to flatter it.

### 8.1 Oracle (upper bound)

The oracle has global knowledge of the current maze and replans with
Dijkstra's algorithm as topology changes, moving one cell per tick. It
counts replans, and inspected edges as modelled messages. The oracle is an
upper-bound comparator: it shows what perfect information buys. It is not
deployable local routing, and beating or losing to it must be described in
those terms.

### 8.2 Flooding

Flooding discovers a path by BFS-style packet copies from the current cell
when no valid discovered path remains, follows the discovered path, and
re-floods if the next edge has closed. Packet-copy edge traversals are
counted as messages. This is a simplified model of flooding; it does not
model a real radio, MAC layer, or network stack, and its message count
must not be compared against real protocol overheads.

### 8.3 Static route

The static baseline computes one initial Dijkstra path and follows it with
no adaptation. If a later wall blocks the path, it fails with `blocked`.
It sends zero modelled messages. In a static maze it is optimal and
Ariadne will lose to it on steps; under a minotaur it fails where adaptive
algorithms may succeed. Both halves of that sentence matter.

## 9. Message accounting

`messages` is a modelled control-plane count, defined per algorithm:

| Algorithm | Modelled messages |
| --- | --- |
| Ariadne | breadcrumb writes + breadcrumb reads |
| Oracle | inspected edges across all replans |
| Flooding | packet-copy edge traversals during discovery |
| Static | 0 |

These counts are bookkeeping inside one simulation. They are not bytes,
not packets on a wire, and not comparable to any real system's overhead.
Their only legitimate use is comparing the four algorithms inside this
model, on identical mazes and identical event schedules.

## 10. Metrics and stretch

Per run, implementations report at least: success and reason in words,
steps (including backtracks), backtracks, dead ends, visited cells,
breadcrumb writes and reads, modelled messages, replans, maximum thread
length, maximum tension, events applied, the initial shortest-path length,
and stretch where meaningful.

Stretch is steps divided by the initial shortest-path length in edges.
Under changing topology there is no single "optimal" denominator — the
shortest path itself moves — so stretch against the *initial* shortest
path is a descriptive ratio, never a claim of dynamic optimality. A
stretch below 1 is impossible in a static maze and would indicate a bug;
under topology events an opened shortcut can make the initial denominator
stale, which is one more reason to treat the number descriptively.

Benchmarks aggregate these metrics over at least 20 seeds per scenario and
report success rates alongside step counts, so a fast-but-often-dead
algorithm cannot hide behind its average.

## 11. Failure modes

- **Unreachable goal**: events disconnect the goal, or the maze never
  connected it. Reported, not retried away.
- **Budget exhausted**: exploration (especially backtracking) uses the
  whole step budget before reaching the goal.
- **Blocked**: the static route's next edge closes and it has no plan B.
- **Cut thread**: a wall closes behind the request; the way home recorded
  in the thread is severed (Section 3.3).
- **Compass trap**: the Manhattan heuristic repeatedly prefers a region
  that walls make a cul-de-sac; breadcrumbs eventually outvote the compass,
  but the detour is paid for in steps.
- **Looping under shifting walls**: edges reopen behind the request and
  breadcrumb counts are the only thing discouraging re-exploration.

## 12. Security and privacy considerations

This is a simulation, but the model has honest analogues worth naming:

- **Breadcrumb spoofing**: if another party can write breadcrumbs, it can
  make attractive cells look visited and unattractive cells look fresh,
  steering the request. Ariadne trusts breadcrumb counts completely.
- **Breadcrumb erasure**: deleting breadcrumbs removes the only
  anti-looping memory; the request can be made to re-explore indefinitely
  and exhaust its budget.
- **Thread cutting**: an adversary that closes edges on the thread (the
  minotaur aims near the route, not at the thread itself) can strand the
  request without a recorded way home.
- **Wall-moving denial of service**: toggling edges faster than the
  request can traverse them can deny progress entirely; no local rule
  fixes a maze that changes adversarially every tick.
- **Goal-compass lying**: the compass assumes the goal coordinates are
  true and that Manhattan distance is meaningful. A lying compass, or a
  goal that moves, turns the heuristic into a liability.
- **Privacy**: breadcrumbs reveal the route. Anyone who can read the maze
  afterwards can reconstruct where the request went, including its dead
  ends. The thread is the same disclosure in stack form. A real system
  built on these ideas would need to treat breadcrumbs as sensitive
  location history, expire them, and authenticate who may write them.
  This simulation does none of that.

## 13. Honest limits

- This is a grid simulation. Cells, orthogonal edges, and one move per
  tick are modelling choices, not properties of any real network.
- The compass heuristic gives Ariadne goal coordinates for free. Real
  local routing rarely has even that.
- Topology events and the minotaur are predetermined schedules, identical
  for every algorithm. A reactive adversary is out of scope.
- Messages are modelled counts (Section 9), not measured traffic.
- The oracle is an upper bound with global knowledge, not a competitor.
- The flooding model is simplified BFS discovery, not a network stack.
- Tension is an invented dimensionless ratio (Section 4).
- Benchmark numbers describe this code on these seeds and maze sizes.
  They generalise to nothing else without further evidence.

## 14. References

- The myth of Ariadne's thread, which this simulation borrows as a metaphor
  and nothing more.
- Dijkstra's algorithm, used by the oracle and static baselines.
- `CONTRACT.md` in this repository, which binds the implementation slices
  to this specification.
