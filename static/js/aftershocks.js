'use strict';

/* ---------- 余震を自動生成（本震から経験則で余震列を作り、地震リストに足す） ---------- */
function allQuakes() {
  // サーバーへ送る形。生成した余震は aft:true と、親の地震の番号 parent を持つ（par は保存データ用の同じ値）
  const idx = new Map(QS.map((q, i) => [q.uid, i]));
  return QS.map((q) => {
    const o = {
      lat: q.lat,
      lon: q.lon,
      mag: q.mag,
      depth: q.depth,
      delay: q.delay,
      plum: plumOf(q),
      uid: q.uid,
      col: q.col
    };
    if (isChild(q)) {
      o.aft = true;
      o.from = q.from;
      o.parent = idx.has(q.from) ? idx.get(q.from) : 0;
      o.par = o.parent;
    }
    return o;
  });
}
const aftNum = (id, d) => {
  const v = parseFloat($(id).value);
  return isFinite(v) ? v : d;
};
function renderAftParents() {
  const sel = $('aftParent'),
    cur = sel.value,
    mains = [];
  QS.forEach((q, i) => {
    if (!isChild(q)) mains.push([q, i]);
  });
  sel.innerHTML = mains
    .map(
      ([q, i]) =>
        '<option value="' +
        q.uid +
        '">地震' +
        (i + 1) +
        '（M' +
        q.mag.toFixed(1) +
        '・深さ' +
        Math.round(q.depth) +
        'km・' +
        q.delay +
        '秒後）</option>'
    )
    .join('');
  const s = QS[selQ],
    pick = s && !isChild(s) ? s : mains.length ? mains[0][0] : null;
  sel.value = mains.some(([q]) => String(q.uid) === cur) ? cur : pick ? String(pick.uid) : '';
}
async function aftGenerate(roll) {
  const p = QS.find((q) => String(q.uid) === $('aftParent').value);
  if (!p) return;
  if (roll) $('aftSeed').value = Math.floor(Math.random() * 1e6);
  const keep = QS.filter((q) => q.from !== p.uid),
    room = MAX_TOTAL - keep.length; // 同じ地震の余震は置き換える
  if (room <= 0) {
    $('status').textContent = '地震は合計' + MAX_TOTAL + '件までです。不要な地震を削除してください';
    return;
  }
  const body = {
    parent: { lat: p.lat, lon: p.lon, mag: p.mag, depth: p.depth, delay: p.delay },
    dM: aftNum('aftDM', 1.2),
    mmin: aftNum('aftMmin', 3),
    minutes: aftNum('aftMin', 60),
    p: aftNum('aftP', 1),
    c: aftNum('aftC', 5),
    b: aftNum('aftB', 1),
    max: Math.min(aftNum('aftMax', MAX_AFT), room),
    seed: Math.round(aftNum('aftSeed', 1))
  };
  $('status').textContent = '余震を生成中…';
  try {
    const r = await fetch('/api/aftershocks', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    const j = await r.json();
    if (!r.ok) {
      $('status').textContent = j.error || '余震の生成に失敗しました';
      return;
    }
    const fit = fitHeavy(j.aftershocks, MAX_HEAVY - heavyN(keep));
    const kids = fit.ks.map((a) => mkQ(a, p.uid, p.col));
    const cur = QS[selQ];
    QS = keep;
    QS.splice(QS.indexOf(p) + 1, 0, ...kids);
    const k = QS.indexOf(cur);
    selQ = k >= 0 ? k : QS.indexOf(p);
    renderQuakes();
    syncMarkers();
    const mx = kids.reduce((m, a) => Math.max(m, a.mag), 0);
    $('status').textContent = kids.length
      ? '余震を' +
        kids.length +
        '件、地震リストに追加しました（最大M' +
        mx.toFixed(1) +
        (j.info.t_start >= 60 ? '・本震の約' + Math.round(j.info.t_start / 60) + '分後から' : '') +
        '）。実行すると再現します' +
        (fit.cut
          ? '（M' +
            LITE_MAG +
            '以上は計算が重いため、大きい順に' +
            kids.filter((a) => a.mag >= LITE_MAG).length +
            '件に絞りました）'
          : '')
      : 'この条件では余震が出ませんでした（最小Mを下げるか、期間を延ばしてください）';
  } catch (e) {
    $('status').textContent = '通信エラー: ' + e;
  }
}
$('aftGen').onclick = () => aftGenerate(false);
$('aftRoll').onclick = () => aftGenerate(true);
$('aftClr').onclick = () => {
  const cur = QS[selQ];
  QS = QS.filter((q) => !isChild(q));
  const k = QS.indexOf(cur);
  selQ = k >= 0 ? k : 0;
  renderQuakes();
  syncMarkers();
};
['focus', 'mousedown'].forEach((ev) => $('aftParent').addEventListener(ev, renderAftParents));
renderQuakes();
syncMarkers();
