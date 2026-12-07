// The mathematics of the MaxCut workload (examples/15-maxcut-vqe.qwl.yaml), for drawing it.
//
// The circuit is one RY(theta_i) per qubit and nothing else (layers: 0), so its state is a product state:
// qubit i reads 1 with probability sin^2(theta_i / 2). That makes every picture here exact, not a sketch:
// how far each node leans to a side, how likely each edge is to be cut, and the distribution the readout
// samples (before noise). Node i's bit is the side it is on: side 0 or side 1.

export const MIN_NODES = 3;
export const MAX_NODES = 8;

export function edgesOf(graph) {
  return graph.map(([i, j, w]) => ({ i, j, w: w === undefined ? 1 : w }));
}

export function totalWeight(graph) {
  return edgesOf(graph).reduce((s, e) => s + e.w, 0);
}

export function leanings(x) {                       // P(node i on side 1), from its angle
  return x.map((t) => Math.sin(t / 2) ** 2);
}

export function cutOf(bits, graph) {                // bits[i] is node i's side
  return edgesOf(graph).reduce((s, e) => s + (bits[e.i] !== bits[e.j] ? e.w : 0), 0);
}

export function expectedCut(p, graph) {             // each edge is cut when its ends differ
  return edgesOf(graph).reduce((s, e) => s + e.w * (p[e.i] * (1 - p[e.j]) + p[e.j] * (1 - p[e.i])), 0);
}

export function energy(x, graph) {                  // <sum w/2 Z_i Z_j> on the product state
  const z = x.map(Math.cos);
  return edgesOf(graph).reduce((s, e) => s + (e.w / 2) * z[e.i] * z[e.j], 0);
}

export function assignments(n) {                    // every assignment, as arrays of 0 and 1
  const out = [];
  for (let k = 0; k < 2 ** n; k++) out.push(Array.from({ length: n }, (_, i) => (k >> i) & 1));
  return out;
}

export function largestCut(nodes, graph) {
  return Math.max(...assignments(nodes).map((b) => cutOf(b, graph)));
}

export function bitstring(bits) {                   // Qiskit's order: qubit 0 last
  return bits.slice().reverse().join('');
}

// The distribution the readout samples from, before noise: the most likely assignments first.
export function distribution(p, graph, top = 6) {
  const largest = largestCut(p.length, graph);
  return assignments(p.length)
    .map((bits) => ({
      bits,
      label: bitstring(bits),
      prob: bits.reduce((s, b, i) => s * (b ? p[i] : 1 - p[i]), 1),
      cut: cutOf(bits, graph),
    }))
    .map((d) => ({ ...d, largest: d.cut === largest }))
    .sort((a, b) => b.prob - a.prob)
    .slice(0, top);
}

export function isConnected(nodes, graph) {
  const seen = new Set([0]);
  const todo = [0];
  const edges = edgesOf(graph);
  while (todo.length) {
    const a = todo.pop();
    for (const e of edges) {
      const b = e.i === a ? e.j : e.j === a ? e.i : -1;
      if (b >= 0 && !seen.has(b)) { seen.add(b); todo.push(b); }
    }
  }
  return seen.size === nodes;
}

// A seeded random source, so a stand-in run repeats exactly.
export function rng(seed) {
  let s = seed % 2147483647 || 1;
  return () => (s = (s * 16807) % 2147483647) / 2147483647;
}

// A stand-in for the service, for a graph that has no recorded run: the same cost, circuit and number of
// evaluations, minimized in the browser. Its optimizer is a simple pattern search that starts, as COBYLA
// does, by stepping each angle by 1 radian; it is not COBYLA. The page says so wherever it uses it.
export function standIn(nodes, graph, evaluations = 30, shots = 2000) {
  const rand = rng(5 + nodes * 31 + graph.length * 7);
  let x = Array.from({ length: nodes }, () => 1.1 + 0.9 * rand());
  let fx = energy(x, graph);
  const steps = [{ x: x.slice(), value: fx }];
  let step = 1;
  let k = 0;
  while (steps.length < evaluations) {
    const i = k % nodes;
    for (const dir of [1, -1]) {
      if (steps.length >= evaluations) break;
      const y = x.slice();
      y[i] += dir * step;
      const fy = energy(y, graph);
      steps.push({ x: y.slice(), value: fy });
      if (fy < fx) { x = y; fx = fy; break; }
    }
    k++;
    if (k % nodes === 0) step *= 0.5;
  }
  const p = leanings(x);
  const counts = new Map();
  for (let s = 0; s < shots; s++) {
    const bits = p.map((q) => (rand() < q ? 1 : 0));
    const key = bitstring(bits);
    counts.set(key, (counts.get(key) || 0) + 1);
  }
  const largest = largestCut(nodes, graph);
  let best = null;
  let sum = 0;
  let onLargest = 0;
  for (const [key, c] of counts) {
    const bits = key.split('').reverse().map(Number);
    const cut = cutOf(bits, graph);
    sum += cut * c;
    if (cut === largest) onLargest += c;
    if (!best || cut > best.cut || (cut === best.cut && c > best.c)) best = { bits, cut, c };
  }
  return {
    steps: steps.map((s) => ({ x: s.x, value: s.value })),
    outputs: {
      cut: best.cut,
      partition: [0, 1].map((side) => best.bits.map((b, i) => (b === side ? i : -1)).filter((i) => i >= 0)),
      largest_cut: largest,
      mean_cut: sum / shots,
      share_on_largest: onLargest / shots,
      energy: fx,
      evaluations,
    },
    tasks: { search: { start: 0.1, end: 0.25 }, readout: { start: 0.25, end: 0.9 }, answer: { start: 0.9, end: 0.91 } },
    seconds: 0.91,
    standIn: true,
  };
}
