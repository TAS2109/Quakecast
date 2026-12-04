'use strict';

/* ---------- シミュレーション状態 ---------- */
let PEAK = null,
  PEAKV = null,
  peakF = -1; // 観測点ごとの「その時点までの最大震度」(×10)
let CUMV = null,
  CUMI = null; // フレームごとの「その時点までの最大震度(×10)」と観測点
let CUMV2 = null,
  CUMI2 = null; // 同上（未入電になった観測点を除く）
let MUF = null,
  MUEND = null,
  MUPK = null,
  FX = [],
  MUFIRST = 1e9,
  MUI = -1; // 観測点ごとの未入電になるフレーム(-1=ならない)／最初の未入電の時刻と観測点
const MU_PMAX = 0.2; // 未入電確率の上限係数（計測震度5.5で0、6.0で約6%、6.5で約10%、7.0で約13%）。大きくするほど未入電が増える
const muOn = () => {
  const e = document.getElementById('muOn');
  return !!(e && e.checked);
};
let sim = null,
  Q = null,
  tcur = 0,
  playing = false,
  lastTs = 0,
  runCtl = null,
  waitFlag = false;
// EEWの演算が追いついていない地震があれば、その地震の確定済み時刻までしか再生しない
const limT = () => {
  if (!sim) return 0;
  let lim = sim.pend > 0 ? Math.max(sim.tEnd, sim.pendT) : sim.tEnd; // 次の余震までの静かな時間は、tEndを越えて進める
  for (const q of sim.quakes) if (!q.eewDone) lim = Math.min(lim, q.eewUpto || 0);
  if (sim.pend > 0) lim = Math.min(lim, sim.pendT);
  return lim;
};

function valuesAt(t) {
  const nf = sim.nf;
  let f = t / sim.dt;
  if (f < 0) f = 0;
  if (f > nf - 1) f = nf - 1;
  const f0 = Math.floor(f),
    f1 = Math.min(f0 + 1, nf - 1),
    a = f - f0,
    o0 = f0 * N,
    o1 = f1 * N;
  const tk = Math.floor(t * 6);
  for (let i = 0; i < N; i++) {
    let v = (Q[o0 + i] * (1 - a) + Q[o1 + i] * a) * 0.1;
    if (v < -2.3) v += (frac(Math.sin(i * 12.9898 + tk * 78.233) * 43758.5453) - 0.5) * 0.14; // 微小ノイズの揺らぎ
    VALS[i] = v;
  }
}
function interp(arr, t) {
  const f = Math.min(Math.max(t / sim.dt, 0), arr.length - 1),
    f0 = Math.floor(f),
    f1 = Math.min(f0 + 1, arr.length - 1);
  return arr[f0] + (arr[f1] - arr[f0]) * (f - f0);
}
