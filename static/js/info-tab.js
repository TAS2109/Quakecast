'use strict';

/* ---------- 地震情報タブ（震度速報・地震情報）----------
   強震モニタとは独立した画面。シミュレーションの時刻(tcur)に合わせて、発表済みの情報だけを表示する。
   近くで同時に起きた地震はサーバー側で1つにまとめられている（sim.info.groups）。 */
const INFO_KIND = {
  miu: '震度に関する情報（未入電観測点の更新）',
  sokuho: '震度速報',
  gensen: '震源に関する情報',
  gs: '震源・震度に関する情報',
  kakuchi: '各地の震度に関する情報',
  genkou: '顕著な地震の震源要素更新のお知らせ'
};
const TSU_TXT = [
  'この地震による津波の心配はありません。',
  'この地震により、日本の沿岸では若干の海面変動があるかもしれませんが、被害の心配はありません。',
  '津波警報等（大津波警報・津波警報あるいは津波注意報）を発表中です。',
  'この地震による津波の影響については、現在調査中です。'
];
let curTab = 'mon',
  autoTimer = null,
  autoRet = null,
  infoSig = '',
  infoCnt = 0,
  infoPrev = null,
  infoUnread = 0,
  seekStamp = -1e9,
  lastInfo = 0;
let imap = null,
  imLayer = null,
  imFitted = false,
  imState = null,
  AREAC = null,
  NAME2ID = null;
let isel = 'all',
  isort = 'new',
  ifilt = 0,
  iSimRef = null,
  imRefit = false,
  infoVis = null;
const QC = (gi) => QCOL[gi % QCOL.length];
try {
  if (localStorage.getItem('infoAuto') === '0') $('infoAuto').checked = false;
} catch (_) {}
$('infoAuto').addEventListener('change', () => {
  try {
    localStorage.setItem('infoAuto', $('infoAuto').checked ? '1' : '0');
  } catch (_) {}
});
function renderBadge() {
  const b = $('tabBadge');
  b.textContent = infoUnread;
  b.style.display = infoUnread > 0 && curTab !== 'info' ? 'block' : 'none';
}
function showTab(t, auto) {
  if (!auto) {
    clearTimeout(autoTimer);
    autoRet = null;
  } // 手動で切り替えたら、自動で戻さない
  curTab = t;
  $('infoView').style.display = t === 'info' ? 'flex' : 'none';
  $('tsuView').style.display = t === 'tsu' ? 'flex' : 'none';
  $('tabTsu').classList.toggle('on', t === 'tsu');
  $('tabMon').classList.toggle('on', t === 'mon');
  $('tabInfo').classList.toggle('on', t === 'info');
  if (t === 'info') {
    infoUnread = 0;
    ensureInfoMap();
  }
  if (t === 'tsu') ensureTsuMap();
  renderBadge();
}
/* ---------- 地震情報タブの地図 ---------- */
// 区域の代表点: 区域内の陸上観測点の平均位置に最も近い観測点（海上や他区域に落ちないようにする）
function areaCentroids() {
  if (AREAC || !AREA || !N) return AREAC;
  const sx = {},
    sy = {},
    c = {};
  for (let i = 0; i < N; i++) {
    if (SEA && SEA[i]) continue;
    const a = AREA[i];
    sx[a] = (sx[a] || 0) + SLON[i];
    sy[a] = (sy[a] || 0) + SLAT[i];
    c[a] = (c[a] || 0) + 1;
  }
  const best = {};
  for (let i = 0; i < N; i++) {
    if (SEA && SEA[i]) continue;
    const a = AREA[i];
    const d = Math.pow(SLON[i] - sx[a] / c[a], 2) + Math.pow(SLAT[i] - sy[a] / c[a], 2);
    if (!best[a] || d < best[a].d) best[a] = { d: d, p: [SLAT[i], SLON[i]] };
  }
  AREAC = {};
  for (const a in best) AREAC[a] = best[a].p;
  NAME2ID = {};
  for (const k in ANAMES) NAME2ID[ANAMES[k]] = k;
  return AREAC;
}
function ensureInfoMap() {
  if (!imap) {
    imap = L.map('imap', {
      zoomSnap: 0.25,
      minZoom: 4,
      maxZoom: 11,
      worldCopyJump: false,
      zoomAnimation: false,
      markerZoomAnimation: false,
      fadeAnimation: false
    }).setView([36.3, 137.6], 5.5);
    L.layerGroup([esri('Canvas/World_Dark_Gray_Base', ATTR_BASE), esri('Canvas/World_Dark_Gray_Reference', '')]).addTo(
      imap
    );
    imLayer = L.layerGroup().addTo(imap);
    fetch('/api/areas_geojson')
      .then((r) => (r.ok ? r.json() : null))
      .then((gj) => {
        // 地域区分の境界線
        if (!gj || !gj.features) return;
        L.geoJSON(gj, { interactive: false, style: { color: '#8aa0c0', weight: 1, opacity: 0.7, fill: false } })
          .addTo(imap)
          .bringToBack();
      })
      .catch(() => {});
    let lg = '<span>震度</span>';
    for (let c = 1; c <= 9; c++) lg += chipHtml2(c);
    $('imLegend').innerHTML = lg;
  }
  setTimeout(() => {
    imap.invalidateSize();
    drawInfoMap();
  }, 0);
}
function chipHtml2(c) {
  return (
    '<span class="chip" style="background:' +
    clsColor(c) +
    ';color:' +
    (c === 2 || c === 3 ? '#111' : '#fff') +
    '">' +
    CLASS_LABEL[c] +
    '</span>'
  );
}
window.addEventListener('resize', () => {
  if (imap && curTab === 'info') imap.invalidateSize();
});
// 公開済みの情報から、地図と一覧に出す内容をまとめる
//   all: 全体（各区域の、全地震を通した最大震度。どの地震が最大かも持つ） / per[gi]: 地震ごと（その地震が発表した区域ごとの震度）
function infoState(vis) {
  const gs = sim.info.groups,
    all = new Map(),
    per = [],
    epis = [];
  gs.forEach((G, gi) => {
    const rel = G.releases.slice(0, vis[gi]);
    if (!rel.length) {
      per[gi] = null;
      return;
    }
    let ms = null,
      ar = null;
    for (let k = rel.length - 1; k >= 0; k--) {
      if (!ms && rel[k].mem) ms = rel[k].mem;
      if (!ar && rel[k].areas) ar = rel[k];
      if (ms && ar) break;
    }
    const areas = new Map();
    if (ar)
      ar.areas.forEach((a) => {
        const o = { c: a[1], v: a[2], n: a.length > 3 ? a[3] : null, d: !!ar.dtl, gi: gi };
        areas.set(a[0], o);
        const p = all.get(a[0]);
        if (!p || o.c > p.c || (o.c === p.c && o.v > p.v)) all.set(a[0], o);
      });
    const last = rel[rel.length - 1];
    let mxc = last.mx && last.mx[0] > 0 ? last.mx[0] : 0;
    areas.forEach((o) => {
      if (o.c > mxc) mxc = o.c;
    });
    const mm = ms ? ms.find((m) => m.gst) || ms.reduce((p, q) => (q.mag > p.mag ? q : p)) : null;
    per[gi] = { gi: gi, areas: areas, ms: ms, mm: mm, mxc: mxc, nrel: rel.length, t0: G.t0, nmem: G.members.length };
    (ms || []).forEach((m) => epis.push({ m: m, gi: gi }));
  });
  let mxAll = 0;
  per.forEach((x) => {
    if (x && x.mxc > mxAll) mxAll = x.mxc;
  });
  return { all: all, per: per, epis: epis, mxAll: mxAll };
}
// 震度別に、区域名を並べる（震度の大きい順）。showSrc=true のときは、その震度を出した地震の番号を添える
function distHtml(areas, showSrc) {
  if (!areas.size) return '<div class="inote" style="padding:10px 14px">震度の情報を待っています…</div>';
  const by = {};
  areas.forEach((o, nm) => {
    (by[o.c] = by[o.c] || []).push([nm, o]);
  });
  const cls = Object.keys(by)
    .map(Number)
    .sort((p, q) => q - p);
  return (
    '<div class="dist">' +
    cls
      .map(
        (c) =>
          '<div class="ic">' +
          chipHtml(c) +
          '<div class="ia">' +
          by[c]
            .sort((p, q) => q[1].v - p[1].v || (p[0] < q[0] ? -1 : 1))
            .map((r) => {
              let t = escH(r[0]);
              if (r[1].d) t += ' <i>(' + fx1(r[1].v) + ')</i>';
              if (showSrc && r[1].gi != null)
                t += '<sup class="src" style="color:' + QC(r[1].gi) + '">' + (r[1].gi + 1) + '</sup>';
              return '<span class="an">' + t + '</span>';
            })
            .join('、') +
          '</div></div>'
      )
      .join('') +
    '</div>'
  );
}
// 区域数の内訳（震度ごと）
function cntHtml(areas) {
  const by = {};
  areas.forEach((o) => {
    by[o.c] = (by[o.c] || 0) + 1;
  });
  return (
    '<span class="icnt">' +
    Object.keys(by)
      .map(Number)
      .sort((p, q) => q - p)
      .map((c) => '<span class="cn">' + chipHtml2(c) + '<span>' + by[c] + '</span></span>')
      .join('') +
    '</span>'
  );
}
function drawInfoMap() {
  if (!imap) return;
  imLayer.clearLayers();
  const cap = $('imCap'),
    st = imState;
  if (!st || !areaCentroids()) {
    cap.style.display = 'none';
    return;
  }
  const single = isel !== 'all' && st.per[isel];
  const areas = single ? st.per[isel].areas : st.all;
  const pts = [];
  Array.from(areas.entries())
    .sort((a, b) => a[1].c - b[1].c || a[1].v - b[1].v)
    .forEach((r) => {
      const nm = r[0],
        o = r[1],
        id = NAME2ID[nm],
        c = id != null ? AREAC[id] : null;
      if (!c) return;
      const ic = L.divIcon({
        className: '',
        html:
          '<div class="imk" style="background:' +
          clsColor(o.c) +
          ';color:' +
          (o.c === 2 || o.c === 3 ? '#111' : '#fff') +
          '">' +
          CLASS_LABEL[o.c] +
          '</div>',
        iconSize: [24, 24],
        iconAnchor: [12, 12]
      });
      L.marker(c, { icon: ic, keyboard: false, zIndexOffset: o.c * 10 })
        .bindTooltip(
          escH(nm) +
            '　震度' +
            CLASS_LABEL[o.c] +
            (single || st.per.filter((x) => x).length < 2 ? '' : '（地震' + (o.gi + 1) + '）')
        )
        .addTo(imLayer);
      pts.push(c);
    });
  const multi = sim.info.groups.length > 1;
  st.epis.forEach((e) => {
    const m = e.m,
      on = !single || e.gi === isel,
      tip =
        (multi ? '地震' + (e.gi + 1) + '　' : '') +
        escH(m.epi) +
        '　' +
        magTxt(m) +
        '　深さ' +
        (m.depth < 1 ? 'ごく浅い' : '約' + m.depth + 'km');
    let mk;
    if (on) mk = L.marker([m.lat, m.lon], { icon: epiIcon(e.gi + 1, e.gi), keyboard: false, zIndexOffset: 1000 });
    else
      mk = L.marker([m.lat, m.lon], {
        icon: L.divIcon({
          className: '',
          html: '<div class="imdot" style="border-color:' + QC(e.gi) + '">' + (e.gi + 1) + '</div>',
          iconSize: [16, 16],
          iconAnchor: [8, 8]
        }),
        keyboard: false,
        zIndexOffset: 500
      });
    mk.bindTooltip(tip).addTo(imLayer);
    if (multi) mk.on('click', () => selectInfo(e.gi)); // 震源の印を押すと、その地震の震度分布に切り替える
    if (on) pts.push([m.lat, m.lon]);
  });
  // 地図の見出し
  if (single) {
    const x = st.per[isel];
    cap.innerHTML =
      '<span class="no" style="background:' +
      QC(isel) +
      '">' +
      (isel + 1) +
      '</span><b>この地震の震度分布</b>' +
      (x.mxc ? chipHtml(x.mxc) : '') +
      '<span class="sub">' +
      (x.mm ? escH(x.mm.epi) + '　' + magTxt(x.mm) : '') +
      '</span>';
  } else if (multi) {
    cap.innerHTML =
      '<span class="no all">全体</span><b>全地震の最大震度分布</b>' +
      (st.mxAll ? chipHtml(st.mxAll) : '') +
      '<span class="sub">' +
      st.per.filter((x) => x).length +
      '件の地震</span>';
  } else cap.innerHTML = '<b>震度分布</b>' + (st.mxAll ? chipHtml(st.mxAll) : '');
  cap.style.display = 'flex';
  if ((!imFitted || imRefit) && pts.length) {
    imFitted = true;
    imRefit = false;
    imap.fitBounds(L.latLngBounds(pts).pad(0.25), { maxZoom: 8, animate: false });
  }
}
function selectInfo(k) {
  if (isel === k) return;
  isel = k;
  imRefit = true;
  if (sim && sim.info && infoVis) {
    renderInfoBody(null);
    drawInfoMap();
  }
}
$('tabMon').onclick = () => showTab('mon', false);
$('tabInfo').onclick = () => showTab('info', false);
$('tabTsu').onclick = () => showTab('tsu', false);
// 情報が更新されたら、強震モニタ表示中なら数秒だけ地震情報タブへ切り替えて元に戻す
function autoSwitch() {
  if (!$('infoAuto').checked) return;
  if (curTab === 'tsu') return; // 津波タブを見ているときは切り替えない
  if (curTab === 'info' && autoRet == null) return; // 手動で情報タブを見ているときは切り替えない
  if (curTab === 'mon') {
    autoRet = 'mon';
    showTab('info', true);
  }
  clearTimeout(autoTimer); // 続けて更新があれば、戻るのを延ばす
  autoTimer = setTimeout(() => {
    if (autoRet) {
      const r = autoRet;
      autoRet = null;
      showTab(r, true);
    }
  }, 5000);
}
