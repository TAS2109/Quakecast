'use strict';

const BKT = Array.from({ length: LUT_N }, () => []);
function draw(ts) {
  const s = map.getSize();
  ctx.clearRect(0, 0, s.x, s.y);
  if (!N) return;
  updatePoints(); // 毎フレーム再投影（ズーム/パン中も地図とずれない）
  // 強震モニタは、地震動の計算範囲が終わっても（津波フェーズに入っても）画面を消さず、稼働時間の終わりまで動かし続ける
  // （津波の表示は、津波タブで見る）。地震動が無い間は、静かな状態（観測点の最終フレーム）のまま進む。
  const clr = false;
  let fcur = 0;
  if (sim) {
    fcur = Math.round(tcur / sim.dt);
    if (fcur < 0) fcur = 0;
    if (fcur > sim.nf - 1) fcur = sim.nf - 1;
  }
  const muEn = !!(sim && MUF && muOn());
  if (sim) valuesAt(tcur);
  else {
    const tk = Math.floor((ts || 0) / 160);
    for (let i = 0; i < N; i++) VALS[i] = -3.1 + (frac(Math.sin(i * 12.9898 + tk * 78.233) * 43758.5453) - 0.5) * 0.14;
  }

  let DV = VALS; // 地図に描く値（既定は現在値）
  if (sim && $('showObs').checked) {
    // 各観測点の「その時点までの最大震度」を保持して表示
    if (!PEAK || PEAK.length !== N) {
      PEAK = new Int8Array(N).fill(-128);
      PEAKV = new Float32Array(N);
      peakF = -1;
    }
    const nf = sim.nf;
    let f = Math.round(tcur / sim.dt);
    if (f < 0) f = 0;
    if (f > nf - 1) f = nf - 1;
    if (f < peakF) {
      PEAK.fill(-128);
      peakF = -1;
    } // 巻き戻し時は最初から積み直す
    for (let g = peakF + 1; g <= f; g++) {
      const o = g * N;
      for (let i = 0; i < N; i++) {
        const x = Q[o + i];
        if (x > PEAK[i]) PEAK[i] = x;
      }
    }
    peakF = f;
    for (let i = 0; i < N; i++) PEAKV[i] = PEAK[i] * 0.1;
    DV = PEAKV;
  }
  const z = map.getZoom(),
    r0 = Math.max(2.0, (z - 3.6) * 0.95);
  const buckets = BKT;
  for (let k = 0; k < LUT_N; k++) buckets[k].length = 0; // 配列は使い回す（毎フレームの確保とGCを避ける）
  let vmax = -99;
  AM.fill(-99);
  const muList = []; // 未入電になっている観測点
  for (let i = 0; i < N; i++) {
    const v = VALS[i];
    const isSea = !!(SEA && SEA[i]);
    const mu = muEn && !isSea && MUF[i] >= 0 && fcur >= MUF[i]; // 未入電の観測点
    if (!isSea) {
      // 海底観測点は最大・ランキングに含めない
      if (mu) {
        if (fcur < MUEND[i]) muList.push(i);
      } // 未入電の表示は発生から20〜30秒で消える（集計からは除外したまま）
      else {
        if (v > vmax) {
          vmax = v;
        }
        const ar = AREA[i];
        if (v > AM[ar]) AM[ar] = v;
      }
    }
    if (isSea && seaMode !== 'normal') continue; // 海底は「薄く/非表示」のとき通常描画から外す
    if (mu) continue; // 未入電は下で別に描く
    buckets[lutK(DV[i])].push(i);
  }
  // EEWの予想震度で地図を薄く塗りつぶす（観測点ごとの予想震度の階級色。高い階級を上に重ねる）
  {
    const fm = $('fillMode').value;
    if (sim && !clr && fm !== 'off') {
      const pv = fm === 'warn' ? null : mergedPred(),
        wa = fm === 'pred' ? null : warnAreaSet();
      if (pv || (wa && wa.size)) drawPredFill(pv, z, wa, fm);
    }
  }
  // 海底震度計: 薄く（数字・縁取りなし、小さめ）。陸上の観測点より先に描いて下に敷く
  if (!clr && seaMode === 'thin' && SEAIDX.length) {
    ctx.save();
    ctx.globalAlpha = 0.3;
    for (const i of SEAIDX) {
      const v = DV[i];
      const k = lutK(v);
      const rr = v >= 0.49 ? Math.max(2.5, Math.min(16, 5.5 + (z - 4) * 1.2) * 0.5) : r0 * 0.7;
      ctx.fillStyle = LUT[k];
      ctx.beginPath();
      ctx.arc(PX[i], PY[i], rr, 0, 6.2832);
      ctx.fill();
    }
    ctx.restore();
  }
  // 震度1以上の観測点は「円の中に震度階級の数字」で表示（ズームに応じて円を拡大）
  const rn = Math.min(16, 5.5 + (z - 4) * 1.2),
    showTxt = rn >= 6.5;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  for (let k = 0; k < LUT_N; k++) {
    const b = buckets[k];
    if (clr || !b.length) continue;
    const v = LUT_MIN + k * LUT_STEP;
    const num = v >= 0.49,
      cl = num ? shindoCls(v + 0.01) : 0;
    const zero = !num && v >= -0.05; // 震度0（計測震度0〜0.5未満）: 震度1以上と同じ大きさの灰色の円（数字なし）
    const r = num ? rn * (cl >= 5 ? 1.2 : 1.0) : zero ? rn : r0 * (v < 0 ? 0.85 : 1.0);
    ctx.fillStyle = zero ? '#7f8896' : LUT[k];
    ctx.beginPath();
    for (let j = 0; j < b.length; j++) {
      const i = b[j];
      ctx.moveTo(PX[i] + r, PY[i]);
      ctx.arc(PX[i], PY[i], r, 0, 6.2832);
    }
    ctx.fill();
    if (num || zero) {
      ctx.strokeStyle = 'rgba(255,255,255,.85)';
      ctx.lineWidth = 1;
      ctx.stroke();
      if (num && showTxt) {
        ctx.font = 'bold ' + Math.round(r * (cl >= 5 ? 1.0 : 1.25)) + 'px sans-serif';
        ctx.fillStyle = cl === 2 || cl === 3 ? '#111' : '#fff';
        const t = NUM_LABEL[cl];
        for (let j = 0; j < b.length; j++) {
          const i = b[j];
          ctx.fillText(t, PX[i], PY[i] + 0.5);
        }
      }
    }
  }
  if (!clr && muList.length) {
    // 未入電: 5弱と同じ色で数字なしの円
    const r = rn * 1.2;
    ctx.fillStyle = clsColor(5);
    ctx.beginPath();
    for (const i of muList) {
      ctx.moveTo(PX[i] + r, PY[i]);
      ctx.arc(PX[i], PY[i], r, 0, 6.2832);
    }
    ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,.85)';
    ctx.lineWidth = 1;
    ctx.stroke();
  }
  if (!clr && FX.length) {
    // 最大震度更新時の発光エフェクト（約3.5秒）
    const now = performance.now();
    ctx.save();
    for (let k = FX.length - 1; k >= 0; k--) {
      const e = FX[k],
        age = (now - e.t0) / 1000;
      if (age > 3.5) {
        FX.splice(k, 1);
        continue;
      }
      const a = 1 - age / 3.5,
        x = PX[e.i],
        y = PY[e.i],
        col = clsColor(e.c),
        r0 = rn * 1.2;
      ctx.globalAlpha = 0.55 * a;
      ctx.shadowColor = col;
      ctx.shadowBlur = 26;
      ctx.fillStyle = col;
      ctx.beginPath();
      ctx.arc(x, y, r0 * (1.5 + 0.35 * Math.sin(age * 9)), 0, 6.2832);
      ctx.fill();
      ctx.shadowBlur = 0;
      ctx.lineWidth = 3;
      ctx.strokeStyle = '#fff';
      for (let j = 0; j < 2; j++) {
        const p = (age * 0.9 + j * 0.5) % 1;
        ctx.globalAlpha = a * (1 - p);
        ctx.beginPath();
        ctx.arc(x, y, r0 + p * 46, 0, 6.2832);
        ctx.stroke();
      }
    }
    ctx.restore();
  }
  const setDisp = (el, v) => {
    if (el._d !== v) {
      el.style.display = v;
      el._d = v;
    }
  };
  setDisp($('rank'), clr ? 'none' : '');
  setDisp($('eewcards'), clr ? 'none' : '');
  if (!clr) updateRank(ts);
  if (sim) {
    if (!clr) updateEew();

    if (!clr)
      sim.quakes.forEach((q) => {
        // 各地震の実際のP波・S波（発生後のみ）
        const tl = tcur - q.delay;
        if (tl < 0 || ((q.aft || q.mag < LITE_MAG) && tl > q.tEnd)) return;
        if (q.eew && q.eew.reports.length && tcur >= infoCutT(q)) return; // EEWが消えたら、実際のP波・S波の円も消す      // 余震・小さい地震は、波が日本を通り過ぎたら描かない（多数の円で重くならないように。小さい地震は計算も打ち切っている）
        drawCircle(q.lat, q.lon, interp(q.P, tl), 'rgba(90,200,255,.95)', 1.6);
        drawCircle(q.lat, q.lon, interp(q.S, tl), 'rgba(255,95,95,.98)', 2.2);
      });
    if (!clr)
      eewCurs.forEach((cur) => {
        if (!cur) return;
        if (sim.ett && cur.t0 != null) {
          // EEW推定震源から見たP波・S波（推定、薄く破線）
          const tt = sim.ett[cur.depth],
            tau = tcur - cur.t0;
          if (tt && tau > 0) {
            drawCircleAt(cur.lat, cur.lon, interp(tt[0], tau), 'rgba(90,200,255,.38)', 1.3, [6, 5]);
            drawCircleAt(cur.lat, cur.lon, interp(tt[1], tau), 'rgba(255,120,120,.45)', 1.6, [6, 5]);
          }
        }
        const p = map.latLngToContainerPoint([cur.lat, cur.lon]);
        ctx.strokeStyle = '#ffd23b';
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        ctx.arc(p.x, p.y, 9, 0, 6.2832);
        ctx.moveTo(p.x - 14, p.y);
        ctx.lineTo(p.x + 14, p.y);
        ctx.moveTo(p.x, p.y - 14);
        ctx.lineTo(p.x, p.y + 14);
        ctx.stroke();
      });
    $('hT').textContent = tcur.toFixed(1);
    const hv = (f) => {
      // 大きい地震は常に、余震・小さい地震は揺れている間だけ表示（最大4件まで）
      const act = sim.quakes.filter(
        (q) => !(q.aft || q.mag < LITE_MAG) || (tcur - q.delay >= 0 && tcur - q.delay <= q.tEnd)
      );
      if (!act.length) return '—';
      const s = act
        .slice(0, 4)
        .map((q) => {
          const tl = tcur - q.delay;
          return tl < 0 ? '-' : interp(q[f], tl).toFixed(0);
        })
        .join('／');
      return act.length > 4 ? s + '／…' : s;
    };
    $('hP').textContent = clr ? '—' : hv('P');
    $('hS').textContent = clr ? '—' : hv('S');
    const hm = $('hM');
    const m = Math.max(vmax, -3);
    if (clr)
      $('obs').style.display = 'none'; // updateObs が display を直接触るため setDisp は使わない
    else {
      const nf = sim.nf;
      let f = Math.round(tcur / sim.dt);
      if (f < 0) f = 0;
      if (f > nf - 1) f = nf - 1;
      if (CUMV && CUMV.length === nf) {
        if (muEn) updateObs(CUMV2[f] * 0.1, CUMI2[f], f >= MUFIRST);
        else updateObs(CUMV[f] * 0.1, CUMI[f], false);
      } else updateObs(-9, -1, false);
    }
    updateMxIcon(vmax, !clr, muList.length > 0); // その瞬間の最大震度（陸上観測点の現在値の最大）
    if (clr) {
      hm.textContent = '—';
      hm.style.color = '#93a0b8';
    } else if (m < 0.5) {
      hm.textContent = '—';
      hm.style.color = '#93a0b8';
    } else {
      hm.textContent = fx1(m) + '（' + CLASS_LABEL[shindoCls(m)] + '）';
      hm.style.color = clsColor(shindoCls(m));
    }
  }
}
