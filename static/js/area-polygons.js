'use strict';

/* ---------- 区域境界ポリゴン（data/areas.geojson があるときだけ使用） ---------- */
let GEO = null; // [{id, rings:[Float32Array [wx,wy,...]]}]  wx,wy は正規化メルカトル(0..1)
function loadGeo() {
  fetch('/api/areas_geojson')
    .then((r) => (r.ok ? r.json() : null))
    .then((gj) => {
      if (!gj || !gj.features) return;
      const norm = (s) =>
        String(s || '')
          .normalize('NFKC')
          .replace(/\s+/g, '');
      const byName = {};
      for (const k in ANAMES) byName[norm(ANAMES[k])] = parseInt(k);
      const KEYS = ['name', 'Name', 'NAME', 'area_name', 'AREA_NAME', 'regionName', 'Area', 'area'];
      const out = [];
      let hit = 0;
      const toW = (lon, lat) => {
        const s = Math.sin((lat * Math.PI) / 180);
        return [(lon + 180) / 360, 0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)];
      };
      for (const f of gj.features) {
        const p = f.properties || {};
        let id = null;
        for (const k of KEYS) {
          if (p[k] != null && byName[norm(p[k])] != null) {
            id = byName[norm(p[k])];
            break;
          }
        }
        if (id == null && p.code != null && ANAMES[p.code] != null) id = parseInt(p.code);
        if (id == null || !f.geometry) continue;
        const polys =
          f.geometry.type === 'Polygon'
            ? [f.geometry.coordinates]
            : f.geometry.type === 'MultiPolygon'
              ? f.geometry.coordinates
              : [];
        const rings = [];
        for (const poly of polys)
          for (const ring of poly) {
            const arr = [];
            let lx = -9,
              ly = -9;
            for (let i = 0; i < ring.length; i++) {
              // 約300m未満の頂点は間引いて描画を軽くする
              const w = toW(ring[i][0], ring[i][1]);
              if (i === 0 || i === ring.length - 1 || Math.abs(w[0] - lx) + Math.abs(w[1] - ly) > 2e-5) {
                arr.push(w[0], w[1]);
                lx = w[0];
                ly = w[1];
              }
            }
            if (arr.length >= 6) rings.push(Float32Array.from(arr));
          }
        if (rings.length) {
          out.push({ id: id, rings: rings });
          hit++;
        }
      }
      GEO = hit ? out : null;
      console.log('areas.geojson: ' + hit + '/' + gj.features.length + ' features matched');
    })
    .catch(() => {});
}
function drawPredPolygons(pv, z, warn, mode) {
  const val = new Float32Array(AM.length).fill(-99);
  if (pv) for (let i = 0; i < N; i++) val[AREA[i]] = pv[i] / 10;
  const s = 256 * Math.pow(2, z),
    p0 = map.latLngToContainerPoint([0, 0]);
  const ox = p0.x - 0.5 * s,
    oy = p0.y - 0.5 * s;
  ctx.save();
  ctx.globalAlpha = 0.38;
  for (let c = 1; c < 10 && pv && mode !== 'warn'; c++) {
    ctx.fillStyle = clsColor(c);
    ctx.beginPath();
    let any = false;
    for (const g of GEO) {
      if (warn && warn.has(g.id)) continue;
      const v = val[g.id];
      if (!(v >= 0.5) || shindoCls(v) !== c) continue;
      for (const r of g.rings) {
        let minx = 1e9,
          maxx = -1e9,
          miny = 1e9,
          maxy = -1e9;
        for (let i = 0; i < r.length; i += 2) {
          const x = ox + r[i] * s,
            y = oy + r[i + 1] * s;
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
          if (x < minx) minx = x;
          if (x > maxx) maxx = x;
          if (y < miny) miny = y;
          if (y > maxy) maxy = y;
        }
        ctx.closePath();
        any = true;
      }
    }
    if (any) ctx.fill('evenodd');
  }
  if (warn && warn.size) {
    // 警報対象範囲は赤で塗る
    ctx.globalAlpha = 0.5;
    ctx.fillStyle = '#ff2a2a';
    ctx.beginPath();
    let any2 = false;
    for (const g of GEO) {
      if (!warn.has(g.id)) continue;
      for (const r of g.rings) {
        for (let i = 0; i < r.length; i += 2) {
          const x = ox + r[i] * s,
            y = oy + r[i + 1] * s;
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.closePath();
        any2 = true;
      }
    }
    if (any2) ctx.fill('evenodd');
  }
  ctx.restore();
}

let predCv = null;
function predOf(rep) {
  if (!rep._pv) {
    // 予想震度(×10, int8)を初回だけ展開
    const bin = atob(rep.pq);
    const a = new Int8Array(bin.length);
    for (let i = 0; i < bin.length; i++) a[i] = (bin.charCodeAt(i) << 24) >> 24;
    rep._pv = a;
  }
  return rep._pv;
}
function warnAreaSet() {
  // 警報対象になっている区域ID（全地震の最新のEEWの和集合）
  const st = new Set();
  for (const cur of eewCurs) {
    if (cur && cur.areas) for (const a of cur.areas) if (a.i != null) st.add(a.i);
  }
  return st;
}
function mergedPred() {
  // 各地震の現在の予想震度を、観測点ごとに最大で合成
  const list = [];
  for (const cur of eewCurs) {
    if (cur && cur.pq) {
      const pv = predOf(cur);
      if (pv.length === N) list.push(pv);
    }
  }
  if (!list.length) return null;
  if (list.length === 1) return list[0];
  const out = Int8Array.from(list[0]);
  for (let k = 1; k < list.length; k++) {
    const pv = list[k];
    for (let i = 0; i < N; i++) if (pv[i] > out[i]) out[i] = pv[i];
  }
  return out;
}
function drawPredFill(pv, z, warn, mode) {
  if (GEO && GEO.length) {
    drawPredPolygons(pv, z, warn, mode);
    return;
  } // 区域境界データがあればそちらで塗る
  const dpr = window.devicePixelRatio || 1,
    w = cv.width,
    h = cv.height;
  if (!predCv) predCv = document.createElement('canvas');
  if (predCv.width !== w || predCv.height !== h) {
    predCv.width = w;
    predCv.height = h;
  }
  const g = predCv.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w / dpr, h / dpr);
  const mpp = (156543.03 * Math.cos((36 * Math.PI) / 180)) / Math.pow(2, z); // m/px
  const r = Math.max(6, 22000 / mpp); // 観測点1つが受け持つ半径≈22km
  const byCls = [];
  for (let k = 0; k < 10; k++) byCls.push([]);
  if (pv && mode !== 'warn')
    for (let i = 0; i < N; i++) {
      if (warn && warn.has(AREA[i])) continue;
      const v = pv[i] / 10;
      if (v >= 0.5) byCls[shindoCls(v)].push(i);
    }
  for (let k = 1; k < 10; k++) {
    // 弱い階級から順に、強い階級を上書き
    const b = byCls[k];
    if (!b.length) continue;
    g.fillStyle = clsColor(k);
    g.beginPath();
    for (let j = 0; j < b.length; j++) {
      const i = b[j];
      g.moveTo(PX[i] + r, PY[i]);
      g.arc(PX[i], PY[i], r, 0, 6.2832);
    }
    g.fill();
  }
  if (warn && warn.size) {
    g.fillStyle = '#ff2a2a';
    g.beginPath();
    for (let i = 0; i < N; i++) {
      if (!warn.has(AREA[i]) || (SEA && SEA[i])) continue;
      g.moveTo(PX[i] + r, PY[i]);
      g.arc(PX[i], PY[i], r, 0, 6.2832);
    }
    g.fill();
  }
  ctx.save();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = 0.3;
  ctx.drawImage(predCv, 0, 0);
  ctx.restore();
}
