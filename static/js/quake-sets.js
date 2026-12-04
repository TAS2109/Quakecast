'use strict';

/* ---------- 地震セットの保存・読込（localStorage＋JSONファイル） ---------- */
const SL_KEY = 'quakeSets_v1';
function slAll() {
  try {
    const o = JSON.parse(localStorage.getItem(SL_KEY) || '{}');
    return o && typeof o === 'object' ? o : {};
  } catch (_) {
    return {};
  }
}
function slPut(o) {
  try {
    localStorage.setItem(SL_KEY, JSON.stringify(o));
    return true;
  } catch (_) {
    $('status').textContent = '保存できませんでした（ブラウザの保存が無効）';
    return false;
  }
}
function slClean(a) {
  // 入力検証（最大MAX_TOTAL件・範囲に丸める）。aft:true の地震は、par（リスト内の親の番号）を持つ
  if (!Array.isArray(a)) return null;
  const out = [];
  for (const q of a) {
    if (out.length >= MAX_TOTAL) break;
    const lat = +q.lat,
      lon = +q.lon,
      mag = +q.mag,
      dep = +q.depth,
      dl = +(q.delay || 0);
    if (![lat, lon, mag, dep, dl].every(isFinite)) continue;
    const o = {
      lat: clampN(lat, -90, 90),
      lon: clampN(lon, -180, 180),
      mag: clampN(mag, 0, 15),
      depth: clampN(dep, 0, 699),
      delay: Math.round(clampN(dl, 0, MAX_DELAY)),
      plum: plumOf(q)
    };
    if (q.aft === true) {
      o.aft = true;
      o.par = Math.max(0, parseInt(q.par) || 0);
    } // 旧形式（本震→余震の順で、par=本震の番号）もそのまま読める
    out.push(o);
  }
  if (!out.some((x) => !x.aft)) return null;
  return out;
}
function slRefresh(sel) {
  const o = slAll(),
    names = Object.keys(o),
    box = $('slSel');
  box.innerHTML = '';
  if (!names.length) {
    const op = document.createElement('option');
    op.value = '';
    op.textContent = '（保存なし）';
    box.appendChild(op);
    return;
  }
  names.forEach((n) => {
    const na = o[n].filter((x) => x && x.aft).length;
    const op = document.createElement('option');
    op.value = n;
    op.textContent = n + '（' + o[n].length + '件' + (na ? '・うち余震' + na : '') + '）';
    box.appendChild(op);
  });
  if (sel && o[sel]) box.value = sel;
}
function slApply(list) {
  const objs = list.map((q) => mkQ(q, null, null));
  list.forEach((q, i) => {
    // 余震は、親の地震（par番号）にひも付け直す。色も親と同じにする
    const p = q.aft && q.par !== i ? objs[q.par] : null;
    if (p && !list[q.par].aft) {
      objs[i].from = p.uid;
      objs[i].col = p.col;
    }
  });
  QS = objs;
  selQ = 0;
  renderQuakes();
  syncMarkers();
  const q = QS[0];
  if (q) map.panTo([q.lat, q.lon]);
}
const slKids = (l) => l.filter((x) => x.aft).length;
const slForm = (l) =>
  l.map((q) => {
    const o = { ...q };
    delete o.uid;
    delete o.col;
    delete o.from;
    return o;
  });
$('slSave').onclick = () => {
  const o = slAll(),
    cur = $('slSel').value;
  const nm = (
    prompt('保存名を入力（同じ名前は上書き）', cur || '地震セット' + (Object.keys(o).length + 1)) || ''
  ).trim();
  if (!nm) return;
  o[nm] = slForm(allQuakes());
  if (slPut(o)) {
    slRefresh(nm);
    $('status').textContent =
      '「' +
      nm +
      '」を保存しました（' +
      QS.length +
      '件' +
      (slKids(allQuakes()) ? '（うち生成した余震' + slKids(allQuakes()) + '件）' : '') +
      '）';
  }
};
$('slLoad').onclick = () => {
  const o = slAll(),
    nm = $('slSel').value,
    l = slClean(o[nm]);
  if (!l) {
    $('status').textContent = '読み込める保存データがありません';
    return;
  }
  slApply(l);
  $('status').textContent =
    '「' + nm + '」を読み込みました（' + l.length + '件' + (slKids(l) ? '（うち余震' + slKids(l) + '件）' : '') + '）';
};
$('slDel').onclick = () => {
  const o = slAll(),
    nm = $('slSel').value;
  if (!nm || !o[nm]) return;
  if (!confirm('「' + nm + '」を削除しますか？')) return;
  delete o[nm];
  if (slPut(o)) slRefresh();
};
$('slExp').onclick = () => {
  const blob = new Blob([JSON.stringify({ version: 3, quakes: slForm(allQuakes()) }, null, 1)], {
    type: 'application/json'
  });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'quakes.json';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
};
$('slImp').onclick = () => $('slFile').click();
$('slFile').addEventListener('change', async () => {
  const f = $('slFile').files[0];
  $('slFile').value = '';
  if (!f) return;
  try {
    const j = JSON.parse(await f.text()),
      l = slClean(Array.isArray(j) ? j : j.quakes);
    if (!l) throw new Error('形式が不正です');
    slApply(l);
    $('status').textContent =
      'ファイルから ' + l.length + '件' + (slKids(l) ? '（うち余震' + slKids(l) + '件）' : '') + 'を読み込みました';
  } catch (e) {
    $('status').textContent = '読込エラー: ' + e.message;
  }
});
slRefresh();
