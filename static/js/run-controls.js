'use strict';

/* ---------- 実行 ---------- */
$('runFab').onclick = () => {
  if (!$('run').disabled) $('run').click();
};
document.addEventListener('keydown', (e) => {
  // Enterキーでも実行（入力欄の操作中は除く）
  if (e.key === 'Enter' && !e.isComposing && !/^(INPUT|TEXTAREA|SELECT|BUTTON)$/.test(e.target.tagName || ''))
    $('runFab').click();
});
let MUDEC = null,
  rebuildTimer = null;
const STREAM_FRAMES = true; // true: 再生しながら計算する（地震を1件ずつ受け取って重ねる） / false: 従来どおり全計算してから再生
function cumBuild(v, keep) {
  const nf = v.nf;
  CUMV = new Int16Array(nf);
  CUMI = new Int32Array(nf);
  CUMV2 = new Int16Array(nf);
  CUMI2 = new Int32Array(nf);
  const oF = keep ? MUF : null,
    oE = keep ? MUEND : null,
    oD = keep ? MUDEC : null; // 再構築では、抽選済みの観測点の結果を引き継ぐ
  MUF = new Int32Array(N).fill(-1);
  MUEND = new Int32Array(N);
  MUDEC = new Uint8Array(N);
  MUFIRST = 1e9;
  MUI = -1;
  const pk = new Int16Array(N).fill(-128),
    on = new Int32Array(N).fill(-1);
  for (let f = 0; f < nf; f++) {
    const o = f * N;
    for (let i = 0; i < N; i++) {
      const x = Q[o + i];
      if (x > pk[i]) pk[i] = x;
      if (x >= 55 && on[i] < 0) on[i] = f;
    }
  }
  // 未入電: 計測震度5.5以上に達した陸上観測点が、確率 1-0.5^(計測震度-5.5) で未入電になる（6.5で1/2）。抽選は実行ごとに1回
  for (let i = 0; i < N; i++) {
    if (SEA && SEA[i]) continue;
    if (oD && oD[i]) {
      MUDEC[i] = 1;
      if (oF[i] >= 0) {
        MUF[i] = oF[i];
        MUEND[i] = oE[i];
        if (MUF[i] < MUFIRST) {
          MUFIRST = MUF[i];
          MUI = i;
        }
      }
      continue;
    }
    if (pk[i] < 55) continue;
    MUDEC[i] = 1;
    if (Math.random() < MU_PMAX * (1 - Math.pow(0.5, pk[i] / 10 - 5.5))) {
      MUF[i] = on[i];
      MUEND[i] = on[i] + Math.round((20 + Math.random() * 10) / v.dt);
      if (on[i] < MUFIRST) {
        MUFIRST = on[i];
        MUI = i;
      }
    }
  }
  let mv = -999,
    mi = -1,
    mv2 = -999,
    mi2 = -1; // 陸上観測点の累積最大（CUMV2は未入電の観測点を除く）
  for (let f = 0; f < nf; f++) {
    const o = f * N;
    for (let i = 0; i < N; i++) {
      if (SEA && SEA[i]) continue;
      const x = Q[o + i];
      if (x > mv) {
        mv = x;
        mi = i;
      }
      if (MUF[i] >= 0 && f >= MUF[i]) continue;
      if (x > mv2) {
        mv2 = x;
        mi2 = i;
      }
    }
    CUMV[f] = mv;
    CUMI[f] = mi;
    CUMV2[f] = mv2;
    CUMI2[f] = mi2;
  }
  MUPK = pk;
}
// 受け取った地震1件ぶんのフレームを、全地震の最大値として Q に重ねる（Overlay.add と同じ処理）
function qComposite(v, w) {
  const nf = Math.max(v.nf, w.d + w.n);
  if (nf > v.nf) {
    const Q2 = new Int8Array(nf * N);
    Q2.set(Q);
    const last = Q.subarray((v.nf - 1) * N, v.nf * N);
    for (let f = v.nf; f < nf; f++) Q2.set(last, f * N);
    Q = Q2;
    v.nf = nf;
  }
  const u = w.u,
    r0 = u.subarray(0, N),
    rl = u.subarray((w.n - 1) * N, w.n * N);
  for (let f = 0; f < w.d; f++) {
    const o = f * N;
    for (let i = 0; i < N; i++) if (r0[i] > Q[o + i]) Q[o + i] = r0[i];
  }
  for (let f = 0; f < w.n; f++) {
    const o = (w.d + f) * N,
      p = f * N;
    for (let i = 0; i < N; i++) if (u[p + i] > Q[o + i]) Q[o + i] = u[p + i];
  }
  for (let f = w.d + w.n; f < nf; f++) {
    const o = f * N;
    for (let i = 0; i < N; i++) if (rl[i] > Q[o + i]) Q[o + i] = rl[i];
  }
  PEAK = null;
  peakF = -1;
}
// まだ計算していない地震の、最も早い発生時刻。これより先は再生できない
function pendUpdate(v, bq) {
  v.pend = bq.length - v.quakes.length;
  let m = Infinity;
  for (let i = v.quakes.length; i < bq.length; i++) m = Math.min(m, Math.max(0, Math.round(bq[i].delay)));
  if (v.auto && v.auto.q.length) {
    v.pend += v.auto.q.length;
    m = Math.min(m, v.auto.q[0].delay);
  } // 自動余震の待ち行列
  v.pendT = m;
}
const monSec = () => Math.max(0, parseFloat($('monHours').value) || 0) * 3600; // 強震モニタの稼働時間（0=自動）
function extendEnd(v, seisEnd) {
  // seisEnd: 地震動の計算範囲の終わり。そのあとも、津波・地震情報の発表が終わるまで、かつ稼働時間まで、時間軸を延ばす
  v.tSeis = seisEnd;
  v.hasTsu = (v.tsuEnd || 0) > seisEnd + 1;
  const ext = Math.max(v.tsuEnd || 0, (v.info && v.info.end) || 0, monSec());
  v.tsuExt = ext > seisEnd + 1;
  v.tEnd = v.tsuExt ? ext : seisEnd;
  $('seek').max = v.tsuExt ? 2000 : Math.round(v.tEnd * 10);
}
$('monHours').onchange = () => {
  if (sim && sim.tSeis != null) extendEnd(sim, sim.tSeis);
};
function applyAgg(v, a) {
  ['final', 'max', 'maxCls', 'maxLabel', 'areas', 'tsuEnd', 'tsuPhase', 'info', 'ett'].forEach((k) => {
    v[k] = a[k];
  });
  for (const k in a.tsus) {
    const q = v.quakes[+k];
    if (q) q.tsu = a.tsus[k];
  }
  v.hasTsuWarn = undefined;
  v._tsuTl = null; // 件数が同じでもMなどの中身が変わることがあるので、津波の発表の流れを作り直す
  extendEnd(v, a.tEnd);
  v._aggNew = true;
  showResult(v);
}
function scheduleRebuild(v) {
  // 累積最大・未入電・情報の未入電反映は重いので、まとめて（約0.3秒に1回）作り直す
  if (rebuildTimer) return;
  rebuildTimer = setTimeout(() => {
    rebuildTimer = null;
    if (sim !== v) return;
    cumBuild(v, true);
    if (v._aggNew) {
      v._aggNew = false;
      muInfoPatch(v);
    }
  }, 300);
}
async function addQuake(m, bq) {
  const v = sim;
  if (!v) return;
  const w = m.w;
  const bin = atob(w.b);
  let u = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
  if (w.gz)
    u = new Uint8Array(
      await new Response(new Blob([u]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer()
    );
  if (sim !== v) return; // 待っている間に再実行された
  qComposite(v, { d: w.d, n: w.n, u: new Int8Array(u.buffer, u.byteOffset, u.length) });
  const qk = m.qm;
  qk.eew = { reports: [] };
  qk.eewUpto = 0;
  qk.eewDone = false;
  v.quakes.push(qk);
  pendUpdate(v, bq);
  if (m.agg) applyAgg(v, m.agg);
  scheduleRebuild(v);
}
function simMsg(m) {
  // EEWの各報（upto/report/final/none/done/error）の受け取り
  const k = m.k,
    v = m.v,
    qk = sim.quakes[m.q];
  if (!qk) return;
  const fin = () => {
    if (!sim.err && !sim.pend && sim.quakes.every((x) => x.eewDone))
      $('status').textContent = '完了（' + sim.nf + 'フレーム／リプレイ可）';
  };
  if (k === 'upto') {
    qk.eewUpto = v;
  } else if (k === 'report') {
    qk.eew.reports.push(v);
  } else if (k === 'final') {
    const r = qk.eew.reports.find((x) => x.no === v);
    if (r) r.final = true;
  } else if (k === 'cut') {
    // 後から起きた地震が、この発表の続報として合流する: その時刻以降の報を取り消し、発表を再び続行中にする
    if (qk.eew) {
      qk.eew.reports = qk.eew.reports.filter((r) => r.t < m.t);
      const L = qk.eew.reports;
      if (L.length) L[L.length - 1].final = false;
    }
    qk.eewDone = false;
    qk.eewUpto = Math.min(qk.eewUpto || 0, m.t);
  } else if (k === 'none') {
    qk.eew = null;
    qk.eewDone = true;
    fin();
  } else if (k === 'done') {
    qk.eewDone = true;
    fin();
  } else if (k === 'error') {
    qk.eewDone = true;
    sim.err = true;
    $('status').textContent = 'EEW演算エラー（地震' + (m.q + 1) + '）: ' + v;
  }
}
