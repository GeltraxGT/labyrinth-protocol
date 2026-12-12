# Labyrinth Protocol

Maze routing with an Ariadne thread: a request enters without a global map,
leaves breadcrumbs, keeps a thread back toward the entrance, backtracks from
dead ends, and tries to reach the goal while a minotaur moves the walls.

**Live demo:** https://geltraxgt.github.io/labyrinth-protocol/  
**Spec:** [SPEC.md](SPEC.md) (RFC-style, explicitly not IETF)

![Maze, Ariadne thread, breadcrumbs and counters mid-run](docs/screenshots/demo.png)
![Thread paying out, backtracking and reaching the goal](docs/screenshots/thread.gif)
![Finished run with the thread still leading back toward the entrance](docs/screenshots/finished.png)

Simulation throughout, labelled everywhere. Python standard library only.
The browser demo mirrors the core rules in JavaScript; it is not
byte-identical to the Python implementation and produces no benchmark numbers.

## How it works

- **Local knowledge only.** Ariadne knows its current cell, which neighbouring
  passages are open, breadcrumb counts, its thread, and a compass bearing
  toward the goal. It does not inspect the rest of the maze and never calls
  Dijkstra or BFS.
- **Breadcrumbs.** Every arrival writes a breadcrumb. Neighbour breadcrumb
  counts are read before choosing a move; writes plus reads are the modelled
  message overhead.
- **Thread.** Forward moves push cells onto a stack; dead ends and exhausted
  branches pop it during backtracking. Thread length is the current stack
  depth. Thread tension is `thread length / max(1, Manhattan distance from
  start)` — a cost signal for a long, indirect thread, not physical force.
- **Forward rule.** Prefer an unvisited neighbour, then lower breadcrumb
  count, lower Manhattan distance to the goal, and a deterministic tie-break.
  If every forward passage is already explored, backtrack rather than
  re-entering explored ground. That prevents dead-end loops, but has a real
  cost when walls move: a newly opened passage into explored ground is never
  re-entered, so the agent can become stranded even when a route exists.
- **Moving walls.** Topology events toggle edges before movement at their
  scheduled tick. No router crosses a closed edge or teleports. If a wall
  closes across the thread, the cut is counted and the thread is truncated to
  the agent-side segment; it is never silently repaired with global knowledge.
- **Minotaur.** A predetermined adversarial schedule closes edges on or near
  the initial shortest route and opens compensating edges elsewhere. The
  schedule is identical for every algorithm and does not know which algorithm
  is running. It can disconnect the goal; that outcome is measured, not hidden.

## Baselines

- **Oracle:** global-knowledge Dijkstra replanning when topology changes.
  Modelled messages are inspected edges. This is an upper-bound comparator,
  not deployable local routing.
- **Flooding:** BFS packet-copy discovery from the current cell, following the
  discovered path and re-flooding if the next edge closes. Modelled messages
  are packet-copy edge traversals. This is a simplified model, not a network
  stack.
- **Static:** one initial Dijkstra path, followed without adaptation. A later
  wall on that path produces `blocked`; zero modelled messages.

## Benchmark (real run, `bench/results.json`)

20 seeds (0–19), 21×15 mazes, identical predetermined event schedule for all
algorithms in each scenario. Steps and stretch below are means over successful
runs only; messages, backtracks and breadcrumb overhead are means over all
runs. Stretch is `steps / initial shortest-path edges` on the pre-event
topology — a reference ratio under changing topology, not dynamic optimality.

| scenario | algorithm | success | mean steps | stretch | backtracks | breadcrumbs | modelled messages |
|---|---|---:|---:|---:|---:|---:|---:|
| static | Ariadne | **20/20** | 126.5 | 2.083 | 22.3 | 280.5 | 280.5 |
| static | flooding | **20/20** | **60.2** | **1.000** | 0.0 | 0.0 | 279.9 |
| static | oracle | **20/20** | **60.2** | **1.000** | 0.0 | 0.0 | 542.9 |
| static | static route | **20/20** | **60.2** | **1.000** | 0.0 | 0.0 | **0.0** |
| shifting | Ariadne | 15/20 | 110.4 | 1.909 | 33.6 | 718.2 | **718.2** |
| shifting | flooding | 18/20 | 64.3 | 1.109 | 0.0 | 0.0 | 2,611.2 |
| shifting | oracle | **19/20** | **59.4** | **1.005** | 0.0 | 0.0 | 5,941.1 |
| shifting | static route | 13/20 | 54.8 | 1.000 | 0.0 | 0.0 | **0.0** |
| minotaur | Ariadne | 13/20 | 113.4 | 2.028 | 41.1 | 965.1 | **965.1** |
| minotaur | flooding | **17/20** | 70.2 | 1.204 | 0.0 | 0.0 | 2,790.3 |
| minotaur | oracle | 16/20 | **62.0** | **1.064** | 0.0 | 0.0 | 8,732.5 |
| minotaur | static route | 8/20 | 51.8 | 1.000 | 0.0 | 0.0 | **0.0** |

Ariadne's mean maximum thread length was 85.3 edges in static mazes, 62.1
under shifting walls, and 63.7 against the minotaur. Mean maximum tension was
13.80, 10.89 and 8.95 respectively; the largest observed tension was 92.0 in
a static maze, when a long thread had wound back near the entrance.

### Honest reading

**Ariadne is not the best router here.** In a static maze it always succeeds,
but takes about 2.1× the shortest route and its breadcrumb overhead is about
the same as one flood (280.5 vs 279.9 modelled messages), while a static route
needs no messages at all. If the topology is known and stable, use Dijkstra.

Under moving walls, Ariadne is the cheapest adaptive method by modelled
messages — about 3.6× cheaper than flooding when walls shift and 2.9× cheaper
against the minotaur — but it succeeds less often (15/20 and 13/20) and walks
roughly twice the initial shortest route when it does succeed. Flooding is the
most successful adaptive baseline against the minotaur (17/20); the oracle
walks the shortest successful routes but pays thousands of modelled inspected
edges for global knowledge. The static route's low mean steps are survivorship:
it only averages the runs where the original path stayed open, and it fails
most often when the minotaur attacks that path (8/20).

The thread buys local recoverability and an explicit way back, not optimality.
Its weaknesses are structural: breadcrumbs record visits rather than routes,
explored ground is not re-entered, a cut thread cannot be navigated through,
and a lying goal compass would mislead the heuristic. Those limits are part
of the protocol model, not implementation accidents to hide.

## Run it

```sh
./bin/labyrinth demo --seed 26 --scenario minotaur
./bin/labyrinth route --seed 0 --scenario minotaur --algorithm ariadne
./bin/labyrinth bench          # writes bench/results.json
python3 -m unittest discover -s tests -v
```

Exit codes: `0` success, `2` refusal or no route, `1` usage error. The bench
and CLI refuse with exit 2 if the core is absent rather than fabricating
numbers.

## Honest limits

- Grid-maze simulation only: no real network, latency, loss, concurrency,
  authentication, or deployment measurement.
- The goal compass is assumed truthful. Breadcrumb spoofing/erasure, thread
  cutting, wall-moving denial of service and compass lying are discussed in
  [SPEC.md](SPEC.md), not solved.
- Topology events are predetermined. The minotaur attacks the initial route,
  but does not react to the individual algorithm's choices.
- Message counts are modelled accounting units with different meanings per
  algorithm; they are not measured packets or bytes.
- Flooding is simplified BFS packet-copy accounting. The oracle has global
  knowledge and is an upper bound, not a fair deployable competitor.
- Breadcrumbs reveal where a request has been. Privacy and multi-request
  interference are not modelled.
- The demo is a labelled in-browser simulation mirroring the rules, not a
  second byte-identical implementation.

## Future work

Route-recording breadcrumbs, safe re-entry into explored ground after wall
moves, thread repair with local probes, authenticated breadcrumbs, reactive
minotaur policies, multi-request thread interference, and a second
implementation against the SPEC.
