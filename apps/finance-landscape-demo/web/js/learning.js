// The mathematics of the quantum-features workload, for drawing it. It follows the workload's own module
// (examples/lib/quantum_features.py) line for line, so the page shows the comparison the workload makes, and can make
// it here when it has no server. A test holds the two to the same numbers.
//
// Each observation's two features are scaled (on training rows), turned into angles, and a fixed two-qubit circuit's
// five expectation values become its quantum features. A logistic regression, with C of 0.1, 1 or 10 chosen on
// validation rows, predicts its label from the original features, a quadratic map, or the quantum features; a constant
// probability is the baseline; the test rows are used once.

export const OBSERVABLES = ['iz', 'zi', 'ix', 'xi', 'zz'];
export const C_VALUES = [0.1, 1, 10];
export const REPRESENTATIONS = ['original', 'quadratic', 'quantum'];

// ------------------------------------------------------------------------------------------ the data
// rows: [x1, x2, label, set], set 0 training, 1 validation, 2 test
export function scaler(rows) {
  const n = rows.length, mean = [0, 1].map((j) => rows.reduce((t, r) => t + r[j], 0) / n);
  const scale = [0, 1].map((j) => { const s = Math.sqrt(rows.reduce((t, r) => t + (r[j] - mean[j]) ** 2, 0) / n); return s > 0 ? s : 1; });
  return { mean, scale };
}
export function prepare(points) {
  const s = scaler(points.filter((r) => r[3] === 0));
  const scaled = points.map((r) => [(r[0] - s.mean[0]) / s.scale[0], (r[1] - s.mean[1]) / s.scale[1]]);
  return { scaler: s, scaled, angles: scaled.map(anglesOf) };
}
export function anglesOf([u, v]) {
  const a = (Math.PI / 2) * Math.tanh(u), b = (Math.PI / 2) * Math.tanh(v);
  return [a, b, a * b];
}

// ------------------------------------------------------------------------------------------ the circuit
// RY(a) on q0, RY(b) on q1, CX (q0 controls q1), RZ(a·b) on q1, RY(b/2) on q0; index bit 0 is qubit 0.
export function exactFeatures([a, b, ab]) {
  let re = [1, 0, 0, 0], im = [0, 0, 0, 0];
  const ry = (q, t) => {
    const c = Math.cos(t / 2), s = Math.sin(t / 2), bit = 1 << q, r2 = re.slice(), i2 = im.slice();
    for (let k = 0; k < 4; k++) if (!(k & bit)) {
      r2[k] = c * re[k] - s * re[k | bit]; i2[k] = c * im[k] - s * im[k | bit];
      r2[k | bit] = s * re[k] + c * re[k | bit]; i2[k | bit] = s * im[k] + c * im[k | bit];
    }
    re = r2; im = i2;
  };
  ry(0, a); ry(1, b);
  [re[1], re[3]] = [re[3], re[1]]; [im[1], im[3]] = [im[3], im[1]];          // CX
  for (let k = 0; k < 4; k++) {                                              // RZ(ab) on q1
    const t = (k & 2 ? 1 : -1) * ab / 2, c = Math.cos(t), s = Math.sin(t), r = re[k], i = im[k];
    re[k] = r * c - i * s; im[k] = r * s + i * c;
  }
  ry(0, b / 2);
  const p = re.map((r, k) => r * r + im[k] * im[k]);
  const cross = (j, k) => 2 * (re[j] * re[k] + im[j] * im[k]);               // 2 Re(conj(s_j) s_k)
  return [p[0] - p[1] + p[2] - p[3], p[0] + p[1] - p[2] - p[3], cross(0, 1) + cross(2, 3), cross(0, 2) + cross(1, 3),
    p[0] - p[1] - p[2] + p[3]];
}

// ------------------------------------------------------------------------------------------ the comparison
export function quadratic([a, b]) { return [a, b, a * a, a * b, b * b]; }
const sigmoid = (z) => (z >= 0 ? 1 / (1 + Math.exp(-z)) : Math.exp(z) / (1 + Math.exp(z)));
const logaddexp0 = (z) => (z > 0 ? z + Math.log1p(Math.exp(-z)) : Math.log1p(Math.exp(z)));

function solve(A, b) {                         // Gaussian elimination with partial pivoting
  const n = b.length, M = A.map((row, i) => [...row, b[i]]);
  for (let c = 0; c < n; c++) {
    let p = c; for (let r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
    [M[c], M[p]] = [M[p], M[c]];
    for (let r = c + 1; r < n; r++) { const f = M[r][c] / M[c][c]; for (let k = c; k <= n; k++) M[r][k] -= f * M[c][k]; }
  }
  const x = new Array(n).fill(0);
  for (let r = n - 1; r >= 0; r--) { let t = M[r][n]; for (let k = r + 1; k < n; k++) t -= M[r][k] * x[k]; x[r] = t / M[r][r]; }
  return x;
}
// L2-regularised logistic regression, as scikit-learn's LogisticRegression(C): minimise ½|w|² + C · sum of log
// losses, the intercept unpenalised, by Newton's method with a backtracking step. -> { weights, intercept }
export function fitLogistic(X, y, C, iterations = 100) {
  const n = X.length, d = X[0].length, A = X.map((r) => [...r, 1]), pen = [...new Array(d).fill(1), 0];
  let theta = new Array(d + 1).fill(0);
  const objective = (t) => {
    let v = 0; for (let j = 0; j <= d; j++) v += 0.5 * pen[j] * t[j] * t[j];
    for (let i = 0; i < n; i++) { const z = A[i].reduce((s, a, j) => s + a * t[j], 0); v += C * (logaddexp0(z) - y[i] * z); }
    return v;
  };
  for (let it = 0; it < iterations; it++) {
    const p = A.map((row) => sigmoid(row.reduce((s, a, j) => s + a * theta[j], 0)));
    const g = theta.map((t, j) => pen[j] * t + C * A.reduce((s, row, i) => s + row[j] * (p[i] - y[i]), 0));
    if (Math.max(...g.map(Math.abs)) < 1e-10) break;
    const H = Array.from({ length: d + 1 }, (_, j) => Array.from({ length: d + 1 }, (_, k) =>
      (j === k ? pen[j] : 0) + C * A.reduce((s, row, i) => s + row[j] * row[k] * p[i] * (1 - p[i]), 0) + (j === k ? 1e-12 : 0)));
    const step = solve(H, g), now = objective(theta);
    let size = 1;
    while (objective(theta.map((t, j) => t - size * step[j])) > now && size > 1e-8) size /= 2;
    theta = theta.map((t, j) => t - size * step[j]);
  }
  return { weights: theta.slice(0, d), intercept: theta[d] };
}
export function logLoss(y, p) {
  const eps = 2.220446049250313e-16;
  return -y.reduce((t, yi, i) => { const q = Math.min(Math.max(p[i], eps), 1 - eps); return t + yi * Math.log(q) + (1 - yi) * Math.log(1 - q); }, 0) / y.length;
}
export function predict(model, features) {
  const z = features.reduce((t, f, j) => t + ((f - model.scaler.mean[j]) / model.scaler.scale[j]) * model.weights[j], model.intercept);
  return sigmoid(z);
}
function fitModel(features, y, sets) {
  const train = features.filter((_, i) => sets[i] === 0);
  const n = train.length, d = train[0].length;
  const mean = Array.from({ length: d }, (_, j) => train.reduce((t, r) => t + r[j], 0) / n);
  const scale = mean.map((m, j) => { const s = Math.sqrt(train.reduce((t, r) => t + (r[j] - m) ** 2, 0) / n); return s > 0 ? s : 1; });
  const Z = features.map((r) => r.map((v, j) => (v - mean[j]) / scale[j]));
  const pick = (k) => Z.map((r, i) => [r, y[i], sets[i]]).filter((t) => t[2] === k);
  const found = C_VALUES.map((C) => {
    const tr = pick(0), { weights, intercept } = fitLogistic(tr.map((t) => t[0]), tr.map((t) => t[1]), C);
    const va = pick(1), loss = logLoss(va.map((t) => t[1]), va.map((t) => sigmoid(t[0].reduce((s, v, j) => s + v * weights[j], intercept))));
    return { C, loss, weights, intercept };
  });
  const best = found.reduce((a, b) => (b.loss < a.loss || (b.loss === a.loss && b.C < a.C) ? b : a));
  const model = { C: best.C, validation_log_loss: best.loss, scaler: { mean, scale }, weights: best.weights, intercept: best.intercept };
  return { model, probabilities: features.map((f) => predict(model, f)), tried: found.map(({ C, loss }) => ({ C, loss })) };
}
// The tuning: each representation's validation log loss at each C, as the workload's fit tries them (exact features)
export function tuning(points) {
  const { scaled, angles } = prepare(points), y = points.map((r) => r[2]), sets = points.map((r) => r[3]);
  const features = { original: scaled, quadratic: scaled.map(quadratic), quantum: angles.map(exactFeatures) };
  return Object.fromEntries(REPRESENTATIONS.map((name) => [name, fitModel(features[name], y, sets).tried]));
}
function scores(y, p) {
  return { test_log_loss: logLoss(y, p), test_brier: p.reduce((t, q, i) => t + (q - y[i]) ** 2, 0) / y.length,
    test_accuracy: p.filter((q, i) => (q >= 0.5) === (y[i] === 1)).length / y.length };
}
// The workload's fit(): -> the results the workload returns, from the measured features of every observation
export function fit(points, measured) {
  const { scaled, angles } = prepare(points), y = points.map((r) => r[2]), sets = points.map((r) => r[3]);
  const exact = angles.map(exactFeatures);
  const features = { original: scaled, quadratic: scaled.map(quadratic), quantum: measured };
  const test = (arr) => arr.filter((_, i) => sets[i] === 2), yt = test(y);
  const results = REPRESENTATIONS.map((name) => {
    const { model, probabilities } = fitModel(features[name], y, sets);
    return { representation: name, dimensions: features[name][0].length, ...model, ...scores(yt, test(probabilities)) };
  });
  const rate = y.filter((_, i) => sets[i] === 0).reduce((a, b) => a + b, 0) / sets.filter((s) => s === 0).length;
  const constant = { representation: 'constant', dimensions: 0, probability: rate, ...scores(yt, yt.map(() => rate)) };
  const noiseless = fitModel(exact, y, sets);
  let error = 0; measured.forEach((r, i) => r.forEach((v, j) => { error += Math.abs(v - exact[i][j]); }));
  return {
    results: [...results, constant], quantum_log_loss: results[2].test_log_loss, constant_log_loss: constant.test_log_loss,
    exact_quantum_log_loss: scores(yt, test(noiseless.probabilities)).test_log_loss,
    feature_error: error / (measured.length * OBSERVABLES.length),
    sizes: { train: sets.filter((s) => s === 0).length, validation: sets.filter((s) => s === 1).length, test: yt.length },
  };
}
// A run here, as the ideal simulator makes it: the exact features
export function computeRun(points) { return fit(points, prepare(points).angles.map(exactFeatures)); }
