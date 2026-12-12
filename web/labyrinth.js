"use strict";
/*
 * Labyrinth Protocol — in-browser simulation.
 *
 * This mirrors the core rules in spirit (local exploration, breadcrumbs,
 * an Ariadne thread stack, backtracking, scheduled wall moves) but it is
 * NOT byte-identical to the Python implementation and produces no
 * benchmark numbers. Everything runs locally; there are no external
 * resources.
 */

var WIDTH = 21;
var HEIGHT = 15;
var MAX_STEPS = 1500;
var DIRECTIONS = [
  { name: "north", dx: 0, dy: -1 },
  { name: "east", dx: 1, dy: 0 },
  { name: "south", dx: 0, dy: 1 },
  { name: "west", dx: -1, dy: 0 }
];

function mulberry32(seed) {
  var a = seed >>> 0;
  return function () {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    var t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function cellKey(cell) { return cell[0] + "," + cell[1]; }
function edgeKey(a, b) {
  var ka = cellKey(a), kb = cellKey(b);
  return ka < kb ? ka + "|" + kb : kb + "|" + ka;
}
function parseEdge(key) {
  return key.split("|").map(function (part) {
    var bits = part.split(",");
    return [Number(bits[0]), Number(bits[1])];
  });
}
function manhattan(a, b) { return Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]); }
function inBounds(cell) {
  return cell[0] >= 0 && cell[0] < WIDTH && cell[1] >= 0 && cell[1] < HEIGHT;
}
function allInternalEdges() {
  var edges = [];
  for (var y = 0; y < HEIGHT; y++) {
    for (var x = 0; x < WIDTH; x++) {
      if (x + 1 < WIDTH) edges.push([[x, y], [x + 1, y]]);
      if (y + 1 < HEIGHT) edges.push([[x, y], [x, y + 1]]);
    }
  }
  return edges;
}

function generateMaze(seed) {
  var rng = mulberry32(seed);
  var open = new Set();
  var visited = new Set([cellKey([0, 0])]);
  var stack = [[0, 0]];
  while (stack.length) {
    var current = stack[stack.length - 1];
    var options = [];
    DIRECTIONS.forEach(function (d) {
      var next = [current[0] + d.dx, current[1] + d.dy];
      if (inBounds(next) && !visited.has(cellKey(next))) options.push(next);
    });
    if (!options.length) { stack.pop(); continue; }
    var chosen = options[Math.floor(rng() * options.length)];
    open.add(edgeKey(current, chosen));
    visited.add(cellKey(chosen));
    stack.push(chosen);
  }
  // A bounded number of extra openings create loops, so a moved wall is
  // sometimes (not always) survivable.
  var edges = allInternalEdges();
  var added = 0, guard = 0;
  while (added < 18 && guard < 400) {
    guard++;
    var e = edges[Math.floor(rng() * edges.length)];
    var k = edgeKey(e[0], e[1]);
    if (!open.has(k)) { open.add(k); added++; }
  }
  return open;
}

function openNeighbours(open, cell) {
  var result = [];
  DIRECTIONS.forEach(function (d, index) {
    var next = [cell[0] + d.dx, cell[1] + d.dy];
    if (inBounds(next) && open.has(edgeKey(cell, next))) {
      result.push({ cell: next, direction: d.name, order: index });
    }
  });
  return result;
}

/* Shortest path, used ONLY to schedule the minotaur's predetermined wall
 * moves and to report the initial route length for scale. The exploring
 * agent itself never sees it: it decides from its current cell, open
 * neighbours, breadcrumbs, thread, and the goal compass bearing. */
function shortestPath(open, start, goal) {
  var prev = new Map();
  var seen = new Set([cellKey(start)]);
  var queue = [start];
  while (queue.length) {
    var current = queue.shift();
    if (cellKey(current) === cellKey(goal)) break;
    openNeighbours(open, current).forEach(function (n) {
      var k = cellKey(n.cell);
      if (!seen.has(k)) { seen.add(k); prev.set(k, current); queue.push(n.cell); }
    });
  }
  if (!seen.has(cellKey(goal))) return null;
  var path = [goal];
  while (cellKey(path[0]) !== cellKey(start)) path.unshift(prev.get(cellKey(path[0])));
  return path;
}

function makeEvents(seed, scenario, open, start, goal) {
  var events = {}; // tick -> [edgeKey, ...], applied before movement
  if (scenario === "static") return events;
  var rng = mulberry32((seed ^ 0x9e3779b9) >>> 0);
  var edges = allInternalEdges();
  function randomEdgeKey() {
    var e = edges[Math.floor(rng() * edges.length)];
    return edgeKey(e[0], e[1]);
  }
  if (scenario === "shifting") {
    [16, 36, 56, 76, 96, 116, 136, 156].forEach(function (tick) {
      events[tick] = [randomEdgeKey()];
    });
    return events;
  }
  // minotaur: predetermined schedule. At fixed ticks it closes an edge on
  // the initial shortest route and opens a compensating wall elsewhere.
  // It does not know or adapt to which algorithm is running, and it may
  // disconnect the goal — that is a measured outcome, shown in words.
  var path = shortestPath(open, start, goal) || [];
  var pathEdges = [];
  for (var i = 2; i + 1 < path.length; i++) pathEdges.push(edgeKey(path[i], path[i + 1]));
  var ticks = [18, 42, 66, 90, 114, 138];
  var used = new Set();
  ticks.forEach(function (tick, idx) {
    if (!pathEdges.length) return;
    var pick = pathEdges[Math.floor((idx + 1) * pathEdges.length / (ticks.length + 1))];
    if (used.has(pick)) return;
    used.add(pick);
    var compensating = randomEdgeKey();
    var guard = 0;
    while ((open.has(compensating) || used.has(compensating)) && guard < 200) {
      compensating = randomEdgeKey(); guard++;
    }
    used.add(compensating);
    events[tick] = [pick, compensating];
  });
  return events;
}

function createSimulation(seed, scenario) {
  var start = [0, 0];
  var goal = [WIDTH - 1, HEIGHT - 1];
  var open = generateMaze(seed);
  var initial = shortestPath(open, start, goal);
  var state = {
    seed: seed,
    scenario: scenario,
    width: WIDTH,
    height: HEIGHT,
    start: start,
    goal: goal,
    open: open,
    events: makeEvents(seed, scenario, open, start, goal),
    initialShortest: initial ? initial.length - 1 : null,
    current: start.slice(),
    thread: [start.slice()],
    breadcrumbs: new Map([[cellKey(start), 1]]),
    visited: new Set([cellKey(start)]),
    tick: 0,
    steps: 0,
    backtracks: 0,
    deadEnds: 0,
    breadcrumbWrites: 1,
    breadcrumbReads: 0,
    wallsMoved: 0,
    threadCuts: 0,
    maxThreadLength: 0,
    maxTension: 0,
    lastMoved: [],        // [{edge:[a,b], opened:boolean}]
    lastDeadEnd: null,
    lastAction: "At the entrance. The thread is tied and the first breadcrumb is down.",
    finished: false,
    success: false,
    reason: "running"
  };
  updateTension(state);
  return state;
}

function threadLength(state) { return Math.max(0, state.thread.length - 1); }
function tension(state) {
  return threadLength(state) / Math.max(1, manhattan(state.start, state.current));
}
function updateTension(state) {
  state.maxThreadLength = Math.max(state.maxThreadLength, threadLength(state));
  state.maxTension = Math.max(state.maxTension, tension(state));
}
function currentlyCutSegments(state) {
  var cuts = 0;
  for (var i = 0; i + 1 < state.thread.length; i++) {
    if (!state.open.has(edgeKey(state.thread[i], state.thread[i + 1]))) cuts++;
  }
  return cuts;
}

function arrive(state, cell) {
  state.current = cell.slice();
  var k = cellKey(cell);
  state.breadcrumbs.set(k, (state.breadcrumbs.get(k) || 0) + 1);
  state.breadcrumbWrites++;
  state.visited.add(k);
  updateTension(state);
}

function finish(state, success, reason, message) {
  state.finished = true;
  state.success = success;
  state.reason = reason;
  state.lastAction = message;
}

function applyEvents(state) {
  var scheduled = state.events[state.tick];
  state.lastMoved = [];
  if (!scheduled) return;
  var notes = [];
  scheduled.forEach(function (key) {
    var wasOpen = state.open.has(key);
    if (wasOpen) state.open.delete(key); else state.open.add(key);
    state.wallsMoved++;
    var edge = parseEdge(key);
    state.lastMoved.push({ edge: edge, opened: !wasOpen });
    var who = state.scenario === "minotaur" ? "Minotaur" : "Shifting walls";
    notes.push(who + (wasOpen ? " closed" : " opened") +
      " the passage between (" + edge[0][0] + "," + edge[0][1] + ") and (" +
      edge[1][0] + "," + edge[1][1] + ").");
    if (wasOpen) {
      for (var i = 0; i + 1 < state.thread.length; i++) {
        if (edgeKey(state.thread[i], state.thread[i + 1]) === key) {
          state.threadCuts++;
          notes.push("That wall cut the Ariadne thread; the break is drawn dashed and is not silently repaired.");
        }
      }
    }
  });
  if (notes.length) state.lastAction = notes.join(" ");
}

function stepSimulation(state) {
  if (state.finished) return state;
  if (state.steps >= MAX_STEPS) {
    finish(state, false, "budget-exhausted",
      "Failure: budget-exhausted — the step budget of " + MAX_STEPS + " was used up before reaching the goal.");
    return state;
  }

  applyEvents(state);
  var eventNote = state.lastMoved.length ? state.lastAction + " " : "";

  var neighbours = openNeighbours(state.open, state.current);
  state.breadcrumbReads += neighbours.length;
  var previous = state.thread.length > 1 ? state.thread[state.thread.length - 2] : null;
  var onThread = new Set(state.thread.map(cellKey));

  var forward = neighbours.filter(function (n) {
    return !previous || cellKey(n.cell) !== cellKey(previous);
  });
  forward.sort(function (a, b) {
    var aThread = onThread.has(cellKey(a.cell)) ? 1 : 0;
    var bThread = onThread.has(cellKey(b.cell)) ? 1 : 0;
    if (aThread !== bThread) return aThread - bThread;
    var aCrumbs = state.breadcrumbs.get(cellKey(a.cell)) || 0;
    var bCrumbs = state.breadcrumbs.get(cellKey(b.cell)) || 0;
    if (aCrumbs !== bCrumbs) return aCrumbs - bCrumbs;
    var aDist = manhattan(a.cell, state.goal);
    var bDist = manhattan(b.cell, state.goal);
    if (aDist !== bDist) return aDist - bDist;
    return a.order - b.order;
  });

  var best = forward[0];
  // Forward means new ground: a neighbour with no breadcrumbs yet. If
  // every forward neighbour already has breadcrumbs, the agent backtracks
  // instead of re-entering explored ground — otherwise it would walk
  // straight back into the dead end it just escaped. A side effect, stated
  // on the page: a wall that opens into already-explored ground is not
  // re-entered, which can cost the run when walls move.
  if (best && !onThread.has(cellKey(best.cell)) &&
      !(state.breadcrumbs.get(cellKey(best.cell)) > 0)) {
    state.thread.push(best.cell.slice());
    state.steps++;
    state.tick++;
    arrive(state, best.cell);
    if (cellKey(state.current) === cellKey(state.goal)) {
      finish(state, true, "ok",
        eventNote + "Success: reached the goal in " + state.steps +
        " steps. The thread still leads back toward the entrance" +
        (currentlyCutSegments(state) ? ", though " + currentlyCutSegments(state) +
          " thread segment(s) are currently cut by moved walls." : "."));
    } else {
      state.lastAction = eventNote + "Moved " + best.direction + " to (" +
        state.current[0] + "," + state.current[1] + "), leaving a breadcrumb and paying out thread.";
    }
    return state;
  }

  // No new ground ahead. A true dead end has no open passage except the
  // way back; a junction whose branches all carry breadcrumbs is an
  // exhausted branch. Either way, backtrack along the thread if that
  // edge is still open.
  if (state.thread.length > 1) {
    var target = state.thread[state.thread.length - 2];
    var from = state.current.slice();
    var isDeadEnd = neighbours.length <= 1 &&
      cellKey(state.current) !== cellKey(state.start);
    if (isDeadEnd) {
      state.deadEnds++;
      state.lastDeadEnd = state.current.slice();
    }
    if (!state.open.has(edgeKey(state.current, target))) {
      finish(state, false, "blocked",
        eventNote + "Failure: blocked — no new ground from (" + state.current[0] + "," +
        state.current[1] + ") and the thread back to (" + target[0] + "," + target[1] +
        ") is cut by a closed wall. The agent does not teleport or cross closed walls.");
      return state;
    }
    state.thread.pop();
    state.steps++;
    state.backtracks++;
    state.tick++;
    arrive(state, target);
    state.lastAction = eventNote + (isDeadEnd
      ? "Dead end at (" + from[0] + "," + from[1] + ") — backtracked along the thread to ("
      : "Every forward passage from (" + from[0] + "," + from[1] +
        ") already has breadcrumbs — backtracked along the thread to (") +
      state.current[0] + "," + state.current[1] + "), winding the thread in.";
    return state;
  }

  finish(state, false, "unreachable",
    eventNote + "Failure: unreachable — back at the entrance with no open forward passage. " +
    "Moved walls may have disconnected the goal; that outcome is shown, not hidden.");
  return state;
}

/* ------------------------------------------------------------------ */
/* Browser UI (skipped when loaded outside a page, e.g. by Node).     */
/* ------------------------------------------------------------------ */

function initDemo() {
  var canvas = document.getElementById("maze");
  if (!canvas) return;
  var ctx = canvas.getContext("2d");
  var els = {};
  ["loading", "status", "outcome", "seed-label", "scenario", "speed",
   "step-btn", "run-btn", "reset-btn", "new-maze-btn",
   "counter-steps", "counter-backtracks", "counter-dead-ends",
   "counter-breadcrumbs", "counter-breadcrumb-reads", "counter-thread",
   "counter-tension", "counter-walls", "counter-visited",
   "counter-initial", "reduced-motion-note"].forEach(function (id) {
    els[id] = document.getElementById(id);
  });

  var reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  // Default seed chosen so the first run visibly exercises dead ends,
  // backtracking, thread cuts, and minotaur wall moves, yet succeeds.
  var seed = 26;
  var state = createSimulation(seed, els.scenario.value);
  var timer = null;

  function speedMs() {
    var base = Number(els.speed.value);
    // Reduced motion: never step faster than a calm, readable pace.
    return reducedMotion.matches ? Math.max(base, 300) : base;
  }

  function stopRunning() {
    if (timer !== null) { window.clearInterval(timer); timer = null; }
    els["run-btn"].textContent = "Run";
    els["run-btn"].setAttribute("aria-pressed", "false");
  }

  function render() {
    draw();
    els.status.textContent = state.lastAction;
    els.outcome.textContent = state.finished
      ? (state.success ? "Outcome: success (ok)" : "Outcome: failure (" + state.reason + ")")
      : "Outcome: still exploring";
    els["seed-label"].textContent = "Maze seed " + state.seed + " · scenario: " + state.scenario;
    els["counter-steps"].textContent = String(state.steps);
    els["counter-backtracks"].textContent = String(state.backtracks);
    els["counter-dead-ends"].textContent = String(state.deadEnds);
    els["counter-breadcrumbs"].textContent = String(state.breadcrumbWrites);
    els["counter-breadcrumb-reads"].textContent = String(state.breadcrumbReads);
    els["counter-thread"].textContent = threadLength(state) +
      " edges (longest " + state.maxThreadLength + ")" +
      (currentlyCutSegments(state) ? " · " + currentlyCutSegments(state) + " segment(s) currently cut" : "");
    els["counter-tension"].textContent = tension(state).toFixed(2) +
      " (peak " + state.maxTension.toFixed(2) + ") — a cost signal, not physical force";
    els["counter-walls"].textContent = String(state.wallsMoved) +
      (state.threadCuts ? " · thread cut " + state.threadCuts + " time(s)" : "");
    els["counter-visited"].textContent = state.visited.size + " of " + (WIDTH * HEIGHT) + " cells";
    els["counter-initial"].textContent = state.initialShortest === null
      ? "no initial route"
      : state.initialShortest + " edges (for scale only; the agent never uses it)";
    els["step-btn"].disabled = state.finished;
    if (state.finished) stopRunning();
  }

  function draw() {
    var rect = canvas.getBoundingClientRect();
    var dpr = window.devicePixelRatio || 1;
    var w = Math.max(280, Math.round(rect.width));
    var h = Math.round(w * HEIGHT / WIDTH);
    if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      canvas.style.height = h + "px";
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    var cell = w / WIDTH;
    function cx(x) { return (x + 0.5) * cell; }
    function cy(y) { return (y + 0.5) * cell; }

    ctx.fillStyle = "#fffdf4";
    ctx.fillRect(0, 0, w, h);

    // faint grid
    ctx.strokeStyle = "#eee3c8";
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (var gx = 1; gx < WIDTH; gx++) { ctx.moveTo(gx * cell, 0); ctx.lineTo(gx * cell, h); }
    for (var gy = 1; gy < HEIGHT; gy++) { ctx.moveTo(0, gy * cell); ctx.lineTo(w, gy * cell); }
    ctx.stroke();

    // breadcrumbs: amber dots, larger where revisited
    state.breadcrumbs.forEach(function (count, key) {
      var bits = key.split(",");
      var x = Number(bits[0]), y = Number(bits[1]);
      ctx.fillStyle = "#d9930d";
      ctx.beginPath();
      ctx.arc(cx(x), cy(y), Math.min(cell * 0.22, 2 + count * 1.1), 0, Math.PI * 2);
      ctx.fill();
    });

    // Ariadne thread; cut segments are dashed so the break is visible
    ctx.lineWidth = Math.max(2, cell * 0.12);
    ctx.lineCap = "round";
    for (var i = 0; i + 1 < state.thread.length; i++) {
      var a = state.thread[i], b = state.thread[i + 1];
      var cut = !state.open.has(edgeKey(a, b));
      ctx.strokeStyle = cut ? "#b00020" : "#c2183f";
      ctx.setLineDash(cut ? [4, 4] : []);
      ctx.beginPath();
      ctx.moveTo(cx(a[0]), cy(a[1]));
      ctx.lineTo(cx(b[0]), cy(b[1]));
      ctx.stroke();
    }
    ctx.setLineDash([]);

    // entrance and goal, labelled with letters, not colour alone
    function marker(cellPos, fill, letter) {
      ctx.fillStyle = fill;
      var pad = cell * 0.08;
      ctx.fillRect(cellPos[0] * cell + pad, cellPos[1] * cell + pad,
        cell - pad * 2, cell - pad * 2);
      ctx.fillStyle = "#ffffff";
      ctx.font = "bold " + Math.round(cell * 0.55) + "px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(letter, cx(cellPos[0]), cy(cellPos[1]) + 1);
    }
    marker(state.start, "#2456a6", "S");
    marker(state.goal, "#1e7d46", "G");

    // last dead end: an X marker
    if (state.lastDeadEnd &&
        cellKey(state.lastDeadEnd) !== cellKey(state.current)) {
      var d = state.lastDeadEnd, r = cell * 0.28;
      ctx.strokeStyle = "#6a1b9a";
      ctx.lineWidth = Math.max(2, cell * 0.1);
      ctx.beginPath();
      ctx.moveTo(cx(d[0]) - r, cy(d[1]) - r); ctx.lineTo(cx(d[0]) + r, cy(d[1]) + r);
      ctx.moveTo(cx(d[0]) + r, cy(d[1]) - r); ctx.lineTo(cx(d[0]) - r, cy(d[1]) + r);
      ctx.stroke();
    }

    // walls
    ctx.strokeStyle = "#23202b";
    ctx.lineWidth = Math.max(2, cell * 0.09);
    ctx.beginPath();
    ctx.strokeRect(ctx.lineWidth / 2, ctx.lineWidth / 2,
      w - ctx.lineWidth, h - ctx.lineWidth);
    for (var y = 0; y < HEIGHT; y++) {
      for (var x = 0; x < WIDTH; x++) {
        if (x + 1 < WIDTH && !state.open.has(edgeKey([x, y], [x + 1, y]))) {
          ctx.moveTo((x + 1) * cell, y * cell);
          ctx.lineTo((x + 1) * cell, (y + 1) * cell);
        }
        if (y + 1 < HEIGHT && !state.open.has(edgeKey([x, y], [x, y + 1]))) {
          ctx.moveTo(x * cell, (y + 1) * cell);
          ctx.lineTo((x + 1) * cell, (y + 1) * cell);
        }
      }
    }
    ctx.stroke();

    // most recently moved walls, highlighted over the wall layer
    state.lastMoved.forEach(function (moved) {
      var a = moved.edge[0], b = moved.edge[1];
      ctx.lineWidth = Math.max(3, cell * 0.18);
      if (moved.opened) {
        ctx.strokeStyle = "#1e7d46";
        ctx.setLineDash([5, 4]);
        ctx.beginPath();
        ctx.moveTo(cx(a[0]), cy(a[1]));
        ctx.lineTo(cx(b[0]), cy(b[1]));
        ctx.stroke();
        ctx.setLineDash([]);
      } else {
        ctx.strokeStyle = "#d81b9a";
        ctx.beginPath();
        if (a[0] !== b[0]) {
          var vx = Math.max(a[0], b[0]) * cell;
          ctx.moveTo(vx, a[1] * cell); ctx.lineTo(vx, (a[1] + 1) * cell);
        } else {
          var hy = Math.max(a[1], b[1]) * cell;
          ctx.moveTo(a[0] * cell, hy); ctx.lineTo((a[0] + 1) * cell, hy);
        }
        ctx.stroke();
      }
    });

    // current position (offset on the S/G markers so the letter stays visible)
    var onMarker = cellKey(state.current) === cellKey(state.start) ||
      cellKey(state.current) === cellKey(state.goal);
    var px = cx(state.current[0]) + (onMarker ? cell * 0.24 : 0);
    var py = cy(state.current[1]) + (onMarker ? cell * 0.24 : 0);
    ctx.fillStyle = "#111111";
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(px, py, cell * (onMarker ? 0.2 : 0.3), 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = "#ffffff";
    ctx.beginPath();
    ctx.arc(px, py, cell * 0.09, 0, Math.PI * 2);
    ctx.fill();
  }

  function reset(newSeed) {
    stopRunning();
    if (typeof newSeed === "number") seed = newSeed;
    state = createSimulation(seed, els.scenario.value);
    render();
  }
  function doStep() {
    if (state.finished) { stopRunning(); return; }
    stepSimulation(state);
    render();
  }
  function toggleRun() {
    if (timer !== null) { stopRunning(); return; }
    if (state.finished) reset();
    els["run-btn"].textContent = "Pause";
    els["run-btn"].setAttribute("aria-pressed", "true");
    timer = window.setInterval(doStep, speedMs());
  }

  els["step-btn"].addEventListener("click", function () { stopRunning(); doStep(); });
  els["run-btn"].addEventListener("click", toggleRun);
  els["reset-btn"].addEventListener("click", function () { reset(); });
  els["new-maze-btn"].addEventListener("click", function () {
    reset(Math.floor(Math.random() * 1000000000));
  });
  els.scenario.addEventListener("change", function () { reset(); });
  els.speed.addEventListener("change", function () {
    if (timer !== null) { stopRunning(); toggleRun(); }
  });
  window.addEventListener("resize", draw);

  document.addEventListener("keydown", function (event) {
    var tag = (event.target && event.target.tagName) || "";
    if (tag === "SELECT" || tag === "INPUT" || tag === "TEXTAREA") return;
    if (event.key === " " && tag !== "BUTTON") {
      event.preventDefault(); toggleRun();
    } else if (event.key === "ArrowRight" || event.key === "n" || event.key === "N") {
      event.preventDefault(); stopRunning(); doStep();
    } else if (event.key === "r" || event.key === "R") {
      reset();
    } else if (event.key === "m" || event.key === "M") {
      reset(Math.floor(Math.random() * 1000000000));
    }
  });

  if (reducedMotion.matches) {
    els["reduced-motion-note"].hidden = false;
    els.speed.value = "300";
  }
  render();
  els.loading.hidden = true;
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initDemo);
  } else {
    initDemo();
  }
}
if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    createSimulation: createSimulation,
    stepSimulation: stepSimulation,
    tension: tension,
    threadLength: threadLength,
    currentlyCutSegments: currentlyCutSegments
  };
}
