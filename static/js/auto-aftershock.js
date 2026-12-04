'use strict';

/* ---------- 自動余震（ON/OFF）----------
   ONの間、各地震が sim に載ったら、余震パネルの設定で余震列を1回だけ生成して待ち行列に入れる（その地震から生成した余震がリストにあれば対象外）。
   再生が発生時刻に近づいたものを、上と同じ経路（liveInject）でまとめて足す。再生は、次の余震の発生時刻の手前で待つ。
   乱数のシードは「シード＋地震の番号」。連鎖（余震の余震）は扱わない。
   OFFにすると待ち行列を捨てる。再びONにすると、いまより先の分だけを作り直す（すでに足した分は足さない）。 */
function setAutoAft(on) {
  $('aftAuto').checked = on;
  const b = $('aftAutoBar');
  b.classList.toggle('on', on);
  b.textContent = '余震自動：' + (on ? 'ON' : 'OFF');
  const v = sim;
  if (!on && v && v.auto) {
    v.auto.q = [];
    v.auto.gen = {};
    pendUpdate(v, v.bq);
  }
  $('status').textContent = on
    ? v
      ? '自動余震をONにしました。以降、各地震の余震を自動で足します'
      : '自動余震をONにしました。実行すると、再生中に各地震の余震を自動で足します'
    : v
      ? '自動余震をOFFにしました。まだ起きていない余震は発生しません'
      : '自動余震をOFFにしました';
}
$('aftAuto').onchange = () => setAutoAft($('aftAuto').checked);
$('aftAutoBar').onclick = () => setAutoAft(!$('aftAuto').checked);
async function autoGenerate(v, i) {
  const p = v.quakes[i],
    b = v.bq[i];
  if (!p || !b) return;
  const room = MAX_TOTAL - v.bq.length - v.auto.q.length;
  if (room <= 0) return;
  const body = {
    parent: { lat: p.lat, lon: p.lon, mag: p.mag, depth: p.depth, delay: p.delay },
    dM: aftNum('aftDM', 1.2),
    mmin: aftNum('aftMmin', 3),
    minutes: aftNum('aftMin', 60),
    p: aftNum('aftP', 1),
    c: aftNum('aftC', 5),
    b: aftNum('aftB', 1),
    max: Math.min(aftNum('aftMax', MAX_AFT), room),
    seed: Math.round(aftNum('aftSeed', 1)) + i
  };
  try {
    const r = await fetch('/api/aftershocks', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    const j = await r.json();
    if (!r.ok || sim !== v || !$('aftAuto').checked) return;
    const t0 = Math.max(0, tcur - 5),
      key = (a) => a.delay + '|' + a.lat + '|' + a.lon + '|' + a.mag,
      have = new Set(v.bq.map(key));
    const ks = [];
    j.aftershocks.forEach((a) => {
      const d = Math.min(MAX_DELAY, Math.round(a.delay));
      if (d >= t0 && !have.has(key({ ...a, delay: d })))
        ks.push({
          lat: a.lat,
          lon: a.lon,
          mag: a.mag,
          depth: a.depth,
          delay: d,
          aft: true,
          parent: i,
          from: b.uid,
          col: b.col,
          auto: true
        });
    }); // すでに過ぎた分・足し済みの分は作らない
    const fit = fitHeavy(ks, MAX_HEAVY - heavyN(v.bq) - heavyN(v.auto.q));
    fit.ks.forEach((q) => v.auto.q.push(q));
    v.auto.q.sort((x, y) => x.delay - y.delay);
    pendUpdate(v, v.bq);
    if (fit.ks.length)
      $('status').textContent =
        '自動余震: 地震' +
        (i + 1) +
        'の余震を' +
        fit.ks.length +
        '件生成しました' +
        (fit.cut ? '（M' + LITE_MAG + '以上は大きい順に絞りました）' : '');
  } catch (e) {}
}
function autoAftTick() {
  const v = sim;
  if (!v || !v.bq || !STREAM_FRAMES || !$('aftAuto').checked) return;
  if (!v.auto) v.auto = { gen: {}, q: [] };
  v.quakes.forEach((q, i) => {
    if (q.aft || v.auto.gen[i]) return;
    v.auto.gen[i] = 1;
    const b = v.bq[i];
    if (b && !v.bq.some((c) => c.from === b.uid && !c.auto)) autoGenerate(v, i);
  });
  if (!v.auto.q.length || liveInflight(v) || liveBusy) return;
  const horizon =
    Math.ceil(tcur) + Math.max(20, 2 * (($('speed').value === 'auto' ? 30 : parseFloat($('speed').value)) || 1));
  const room = MAX_TOTAL - v.bq.length,
    roomH = MAX_HEAVY - heavyN(v.bq),
    ready = [];
  let hh = 0;
  while (v.auto.q.length && v.auto.q[0].delay <= horizon && ready.length < Math.min(8, room)) {
    const q = v.auto.q.shift();
    if (q.mag >= LITE_MAG) {
      if (hh >= roomH) continue;
      hh++;
    }
    ready.push(q);
  }
  if (room <= 0) v.auto.q = [];
  if (!ready.length) {
    pendUpdate(v, v.bq);
    return;
  }
  const t0 = Math.ceil(tcur) + 2;
  ready.forEach((q) => {
    if (q.delay < t0) q.delay = t0;
  }); // 計算が間に合わなかった分は、いまの時刻の少し先にずらす
  const okR = ready.filter((q) => q.delay <= MAX_DELAY);
  if (!okR.length) {
    pendUpdate(v, v.bq);
    return;
  }
  liveInject(okR, { save: false, auto: true });
}
setInterval(autoAftTick, 400);
