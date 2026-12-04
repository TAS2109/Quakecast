'use strict';

/* ---------- 震源（複数地震）: 本震も余震も、同じ1本のリスト QS で扱う ----------
   各地震: {uid, lat, lon, mag, depth, delay, plum, from, col}
   from: 「余震を自動生成」で作った地震の、親の地震の uid（手で足した地震は null） / col: 識別色の番号（余震は親と同じ色） */
const { MAX_DELAY, MAX_TOTAL, MAX_HEAVY, LITE_MAG, MAX_AFT } = window.QUAKECAST; // サーバー設定（QC_MAX_DELAY_S / QC_MAX_QUAKES / QC_MAX_HEAVY / QC_AFT_MAX）
const QCOL = ['#ff4d4d', '#ffb020', '#4dd2ff', '#b07bff', '#5fe08a']; // 地震ごとの識別色
let uidN = 0,
  colN = 0;
const plumOf = (o) => null; // EEWの方式は常に自動（直前に近い地震があればPLUM法のみ）。変更不可
const mkQ = (o, from, col) => ({
  lat: o.lat,
  lon: o.lon,
  mag: o.mag,
  depth: o.depth,
  delay: o.delay,
  plum: plumOf(o),
  uid: ++uidN,
  from: from == null ? null : from,
  col: col == null ? colN++ % QCOL.length : col
});
let QS = [mkQ({ lat: 35.68, lon: 139.77, mag: 7.0, depth: 20, delay: 0 })],
  selQ = 0;
const isChild = (q) => q.from != null;
const r2 = (x) => Math.round(x * 100) / 100,
  r3 = (x) => Math.round(x * 1000) / 1000;
const mmss = (s) => Math.floor(s / 60) + ':' + ('0' + (s % 60)).slice(-2);
const heavyN = (l) => l.filter((q) => q.mag >= LITE_MAG).length; // 規模が大きく、計算が重い地震の数
function limitMsg(l) {
  // 件数の上限チェック。問題なければ空文字
  if (l.length > MAX_TOTAL) return '地震は合計' + MAX_TOTAL + '件までです。不要な地震を削除してください';
  if (heavyN(l) > MAX_HEAVY)
    return (
      'M' + LITE_MAG + '以上の地震は' + MAX_HEAVY + '件までです（それより小さい地震は合計' + MAX_TOTAL + '件まで）'
    );
  return '';
}
function fitHeavy(ks, roomH) {
  // 重い地震が上限を超えるとき、小さい方から落とす
  const hv = ks.filter((a) => a.mag >= LITE_MAG).sort((x, y) => y.mag - x.mag),
    n = Math.max(0, roomH);
  if (hv.length <= n) return { ks: ks, cut: 0 };
  const drop = new Set(hv.slice(n));
  return { ks: ks.filter((a) => !drop.has(a)), cut: drop.size };
}
const epiLayer = L.layerGroup().addTo(map),
  aftLayer = L.layerGroup().addTo(map);
const epiIcon = (n, col) =>
  L.divIcon({
    className: '',
    html: '<div class="epi" style="color:' + QCOL[col % QCOL.length] + '">✕<span class="epn">' + n + '</span></div>',
    iconSize: [26, 26],
    iconAnchor: [13, 13]
  });
function syncMarkers() {
  // 地図の印: 手で足した地震は番号つきの✕、生成した余震は小さな丸（親と同じ色）。選択中は白い輪
  epiLayer.clearLayers();
  aftLayer.clearLayers();
  QS.forEach((q, i) => {
    if (isChild(q)) {
      const col = QCOL[q.col % QCOL.length];
      L.circleMarker([q.lat, q.lon], {
        radius: Math.max(2.5, Math.min(14, (q.mag - 1.5) * 2.2)),
        color: col,
        weight: 1.2,
        fillColor: col,
        fillOpacity: 0.25,
        interactive: false
      }).addTo(aftLayer);
    } else
      L.marker([q.lat, q.lon], { icon: epiIcon(i + 1, q.col), interactive: false, keyboard: false }).addTo(epiLayer);
  });
  const s = QS[selQ];
  if (s && QS.length > 1)
    L.circleMarker([s.lat, s.lon], {
      radius: isChild(s) ? Math.max(7, Math.min(18, (s.mag - 1.5) * 2.2 + 4)) : 17,
      color: '#ffffff',
      weight: 2,
      fill: false,
      interactive: false
    }).addTo(aftLayer);
}
const clampN = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
function selectQ(i) {
  if (selQ === i) return;
  selQ = i;
  renderQuakes();
  syncMarkers();
  const q = QS[i];
  if (q && !map.getBounds().contains([q.lat, q.lon])) map.panTo([q.lat, q.lon]);
}
function removeQuake(q) {
  // 削除（その地震から生成した余震も一緒に消す。最低1件は残す）
  let rm = [q].concat(QS.filter((c) => c.from === q.uid));
  if (QS.length - rm.length < 1) rm = [q];
  const cur = QS[selQ],
    qi = QS.indexOf(q);
  QS = QS.filter((x) => !rm.includes(x));
  const k = QS.indexOf(cur);
  selQ = k >= 0 ? k : Math.min(qi, QS.length - 1);
  renderQuakes();
  syncMarkers();
}
function updateCounts() {
  const n = QS.length,
    kc = QS.filter(isChild).length,
    hn = heavyN(QS);
  $('qadd').disabled = n >= MAX_TOTAL;
  $('qadd').textContent = n >= MAX_TOTAL ? '地震は合計' + MAX_TOTAL + '件までです' : '＋ 地震を追加';
  $('qcnt').textContent =
    '地震 ' +
    n +
    '件（上限' +
    MAX_TOTAL +
    '件）／ M' +
    LITE_MAG +
    '以上 ' +
    hn +
    '件（上限' +
    MAX_HEAVY +
    '件）' +
    (kc ? ' ／ 生成した余震 ' + kc + '件' : '');
  $('aftCnt').textContent = kc ? '（' + kc + '件）' : '';
  $('qlist').classList.toggle('qmany', n > 6);
}
function renderQuakes() {
  const box = $('qlist');
  box.innerHTML = '';
  QS.forEach((q, i) => {
    const b = document.createElement('div');
    b.style.borderLeftColor = QCOL[q.col % QCOL.length];
    const kids = QS.filter((c) => c.from === q.uid).length;
    const del =
      QS.length > 1
        ? '<button class="qx" title="この地震を削除' +
          (kids ? '（生成した余震' + kids + '件も削除）' : '') +
          '">✕</button>'
        : '';
    if (i !== selQ) {
      // 選んでいない地震は1行に畳む（件数が多くても見通せるように）
      b.className = 'qb qc';
      b.innerHTML =
        '<div class="qh"><b>地震' +
        (i + 1) +
        '</b><span class="qd">M' +
        q.mag.toFixed(1) +
        ' ・ 発生 ' +
        mmss(q.delay) +
        ' ・ ' +
        Math.abs(q.lat).toFixed(1) +
        (q.lat < 0 ? 'S' : 'N') +
        ' ' +
        q.lon.toFixed(1) +
        'E' +
        (kids ? ' ・ 余震' + kids + '件' : '') +
        '</span>' +
        del +
        '</div>';
      b.addEventListener('click', () => selectQ(i));
    } else {
      b.className = 'qb sel';
      b.innerHTML =
        '<div class="qh"><b>地震' +
        (i + 1) +
        '</b><span class="qd">地図クリックで震源を設定</span>' +
        del +
        '</div>' +
        '<div class="row"><div><label>北緯（°）</label><input data-f="lat" type="number" min="-10" max="70" step="0.01"></div>' +
        '<div><label>東経（°）</label><input data-f="lon" type="number" min="90" max="180" step="0.01"></div></div>' +
        '<label>マグニチュード（スライダーは9.9まで／右の欄は15まで入力可）</label>' +
        '<div class="row" style="align-items:center"><div style="flex:2.2"><input data-f="magr" type="range" min="0" max="9.9" step="0.1"></div>' +
        '<div><input data-f="mag" type="number" min="0" max="15" step="0.1"></div></div>' +
        '<div class="row"><div><label>震源の深さ（km）</label><input data-f="depth" type="number" min="0" max="699" step="5"></div>' +
        '<div><label>発生（秒後）</label><input data-f="delay" type="number" min="0" max="' +
        MAX_DELAY +
        '" step="1"></div></div>';
      const F = (f) => b.querySelector('[data-f="' + f + '"]');
      F('lat').value = q.lat.toFixed(2);
      F('lon').value = q.lon.toFixed(2);
      F('mag').value = q.mag.toFixed(1);
      F('magr').value = Math.min(q.mag, 9.9);
      F('depth').value = q.depth;
      F('delay').value = q.delay;
      const num = (f, fn) =>
        F(f).addEventListener('input', () => {
          const v = parseFloat(F(f).value);
          if (isFinite(v)) fn(v);
        });
      num('lat', (v) => {
        q.lat = clampN(v, -10, 70);
        syncMarkers();
      });
      num('lon', (v) => {
        q.lon = clampN(v, 90, 180);
        syncMarkers();
      });
      F('lat').addEventListener('change', () => {
        F('lat').value = q.lat.toFixed(2);
      });
      F('lon').addEventListener('change', () => {
        F('lon').value = q.lon.toFixed(2);
      });
      num('mag', (v) => {
        q.mag = clampN(v, 0, 15);
        F('magr').value = Math.min(q.mag, 9.9);
        updateCounts();
      });
      num('depth', (v) => {
        q.depth = clampN(v, 0, 699);
      });
      num('delay', (v) => {
        q.delay = Math.round(clampN(v, 0, MAX_DELAY));
      });
      F('magr').addEventListener('input', () => {
        q.mag = parseFloat(F('magr').value);
        F('mag').value = q.mag.toFixed(1);
        updateCounts();
      });
      F('mag').addEventListener('change', () => {
        F('mag').value = q.mag.toFixed(1);
      });
    }
    const x = b.querySelector('.qx');
    if (x)
      x.onclick = (ev) => {
        ev.stopPropagation();
        removeQuake(q);
      };
    box.appendChild(b);
  });
  updateCounts();
  renderAftParents();
}
function setEpi(lat, lon, pan) {
  lat = Math.round(clampN(lat, -10, 70) * 100) / 100;
  lon = Math.round(clampN(lon, 90, 180) * 100) / 100;
  const q = QS[selQ];
  q.lat = lat;
  q.lon = lon;
  q.from = null; // 地図で動かした地震は、生成した余震ではなく、自分で置いた地震として扱う
  renderQuakes();
  syncMarkers();
  if (pan) map.panTo([lat, lon]);
}
let liveArm = false; // 「＋地震」の追加モード（地図をタップすると、その場所に地震を追加）
map.on('click', (e) => {
  if (liveArm) {
    quickAdd(e.latlng.lat, e.latlng.lng);
    return;
  }
  if (typeof playing !== 'undefined' && playing) return; // 再生中は震源を動かさない
  setEpi(e.latlng.lat, e.latlng.lng, false);
});
$('qadd').onclick = () => {
  if (QS.length >= MAX_TOTAL) return;
  const c = map.getCenter();
  QS.push(mkQ({ lat: r2(c.lat), lon: r2(c.lng), mag: heavyN(QS) >= MAX_HEAVY ? 5.0 : 6.0, depth: 10, delay: 0 }));
  selQ = QS.length - 1;
  renderQuakes();
  syncMarkers();
  const e = $('qlist').children[selQ];
  if (e && e.scrollIntoView) e.scrollIntoView({ block: 'nearest' });
};
$('qsort').onclick = () => {
  const cur = QS[selQ];
  QS.sort((a, b) => a.delay - b.delay);
  selQ = Math.max(0, QS.indexOf(cur));
  renderQuakes();
  syncMarkers();
};
