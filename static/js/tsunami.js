'use strict';

/* ---------- 津波警報・注意報・津波情報 ---------- */
const TSU_LV = ['', '津波予報', '津波注意報', '津波警報', '大津波警報'];
const TSU_COL = ['#555', '#6cc8ff', '#ffd23b', '#ff3030', '#c04bff'];
const TSU_MSG = {
  4: '大津波警報を発表しました。巨大な津波が襲来します。ただちに高台や避難ビルなど安全な場所へ避難してください。',
  3: '津波警報を発表しました。津波が襲来します。ただちに海岸から離れ、高台や避難ビルなど安全な場所へ避難してください。',
  2: '津波注意報を発表しました。海の中や海岸付近は危険です。海の中にいる人はただちに海から上がって、海岸から離れてください。',
  1: '若干の海面変動が予想されますが、被害の心配はありません。'
};
let simClock0 = Date.now();
const pad2 = (n) => ('0' + n).slice(-2);
// 時計: clkOrigin=ユーザーが指定した起点時刻(ms)。null なら現在時刻。シミュレーション中は simClock0+経過時間を表示
let clkOrigin = null,
  clkSet0 = Date.now();
const WD = ['日', '月', '火', '水', '木', '金', '土'];
function clkLocalStr(ms) {
  const d = new Date(ms);
  return (
    d.getFullYear() +
    '-' +
    pad2(d.getMonth() + 1) +
    '-' +
    pad2(d.getDate()) +
    'T' +
    pad2(d.getHours()) +
    ':' +
    pad2(d.getMinutes()) +
    ':' +
    pad2(d.getSeconds())
  );
}
function clkNowMs() {
  if (sim) return simClock0 + tcur * 1000;
  return clkOrigin === null ? Date.now() : clkOrigin + (Date.now() - clkSet0);
}
function clkRefresh() {
  const el = document.getElementById('clkT');
  if (!el) return;
  const d = new Date(clkNowMs());
  el.textContent = pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
  document.getElementById('clkD').textContent =
    d.getFullYear() +
    '/' +
    pad2(d.getMonth() + 1) +
    '/' +
    pad2(d.getDate()) +
    '(' +
    WD[d.getDay()] +
    ')' +
    (clkOrigin !== null ? ' ・設定' : '');
}
function clkSetTo(ms) {
  if (ms === null) {
    clkOrigin = null;
    if (sim) simClock0 = Date.now() - tcur * 1000;
  } else {
    if (sim) {
      simClock0 = ms - tcur * 1000;
      clkOrigin = simClock0;
    } else {
      clkOrigin = ms;
      clkSet0 = Date.now();
    }
  }
  clkRefresh();
}
setInterval(clkRefresh, 250);
document.addEventListener('DOMContentLoaded', () => {
  const box = document.getElementById('simClk'),
    inp = document.getElementById('clkIn');
  const clkTg = () => {
    box.classList.toggle('edit');
    inp.value = clkLocalStr(clkNowMs());
  };
  document.getElementById('clkT').onclick = clkTg;
  document.getElementById('clkHint').onclick = clkTg;
  document.getElementById('clkClose').onclick = () => box.classList.remove('edit');
  inp.onchange = () => {
    const ms = Date.parse(inp.value);
    if (!isNaN(ms)) clkSetTo(ms);
  };
  document.getElementById('clkNow').onclick = () => {
    clkSetTo(null);
    inp.value = clkLocalStr(Date.now());
  };
  clkRefresh();
});
function clk(t) {
  const d = new Date(simClock0 + t * 1000);
  return pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
}
function fmtT(t) {
  if (t < 600) return t.toFixed(1) + ' s';
  const s = Math.floor(t),
    h = Math.floor(s / 3600),
    m = Math.floor((s % 3600) / 60),
    x = s % 60;
  return (h ? h + ':' + pad2(m) : m) + ':' + pad2(x);
}
function tToS(t) {
  if (!sim.tsuExt) return Math.round(t * 10);
  if (t <= sim.tSeis) return Math.round((t / sim.tSeis) * 1000);
  return Math.round(1000 + ((t - sim.tSeis) / Math.max(1e-6, sim.tEnd - sim.tSeis)) * 1000);
}
function sToT(s) {
  if (!sim.tsuExt) return s / 10;
  if (s <= 1000) return (s / 1000) * sim.tSeis;
  return sim.tSeis + ((s - 1000) / 1000) * (sim.tEnd - sim.tSeis);
}
/* 津波情報の「発表の流れ」: 全地震の津波情報を発表時刻順に並べ、全地震を合わせた現在の発表内容（予報区ごとの最高階級）が
   変わった発表だけを1件として数える。発表中に起きた小さな地震の津波情報（「津波の心配なし」や、すでに発表中の内容を
   変えない続報）は、発表の数にも履歴にも入れない（毎回「更新」にならないようにする）。 */
function tsuMergeAreas(cur) {
  const m = new Map();
  cur.forEach((areas) =>
    areas.forEach((a) => {
      const e = m.get(a.i);
      if (!e) m.set(a.i, { i: a.i, lv: a.lv, hl: a.hl, ts: a.ts, imm: a.imm });
      else {
        if (a.lv > e.lv) {
          e.lv = a.lv;
          e.hl = a.hl;
        }
        if (a.ts < e.ts) e.ts = a.ts;
        e.imm = e.imm || a.imm;
      }
    })
  );
  return Array.from(m.values()).sort((p, q) => q.lv - p.lv || p.ts - q.ts);
}
function tsuTimeline() {
  let nr = 0;
  sim.quakes.forEach((qk) => {
    if (qk.tsu) nr += qk.tsu.reports.length;
  });
  const key = sim.quakes.length + ':' + nr;
  if (sim._tsuTl && sim._tsuTl.key === key) return sim._tsuTl.ev;
  const all = [];
  sim.quakes.forEach((qk, qi) => {
    if (qk.tsu) qk.tsu.reports.forEach((r) => all.push({ r: r, qi: qi }));
  });
  all.sort((p, q) => p.r.t - q.r.t || p.qi - q.qi);
  const cur = new Map(),
    ev = [];
  let prev = [],
    prevSig = '',
    lastKind = null;
  const shownM = new Map(); // 地震ごとの、直前に表示したMの表記
  const push = (x, o) => {
    ev.push(Object.assign({ t: x.r.t, mag: x.r.mag, gst: !!x.r.giant, ge: !!x.r.ge, qi: x.qi, no: ev.length + 1 }, o));
    shownM.set(x.qi, magTxt({ mag: x.r.mag, gst: x.r.giant, ge: x.r.ge }));
  };
  for (const x of all) {
    const r = x.r,
      mNow = magTxt({ mag: r.mag, gst: r.giant, ge: r.ge }),
      mOld = shownM.get(x.qi),
      mChanged = mOld != null && mOld !== mNow,
      mText = mChanged ? 'マグニチュードを' + mOld + 'から' + mNow + 'に更新しました。' : '';
    cur.set(x.qi, r.areas);
    if (r.kind === 'none') {
      if (!mChanged && (prev.length || lastKind === 'none')) continue; // 津波の発表中、または直前も「心配なし」なら、数えない
      if (prev.length) continue;
      push(x, { kind: 'none', text: mText + r.text, top: 0, areas: [] });
      lastKind = 'none';
      continue;
    }
    const now = tsuMergeAreas(cur),
      sig = now.map((e) => e.i + ':' + e.lv + ':' + e.hl).join(',');
    if (sig === prevSig) {
      // 全体の発表内容が変わらない（小さな地震の続報など）。ただし発表に関わる地震のMが更新されたら載せる
      if (mChanged && r.areas.length) {
        push(x, {
          kind: 'mag',
          text: mText + '津波警報等の内容に変更はありません。',
          top: now.reduce((a, e) => Math.max(a, e.lv), 0),
          areas: now
        });
        lastKind = 'mag';
      }
      continue;
    }
    const top = now.reduce((a, e) => Math.max(a, e.lv), 0),
      pm = new Map(prev.map((e) => [e.i, e.lv])),
      raised = now.some((e) => !pm.has(e.i) || e.lv > pm.get(e.i));
    let kind, text;
    if (!prev.length) {
      kind = 'issue';
      text = TSU_MSG[top];
    } else if (!now.length) {
      kind = 'cancel';
    } else if (raised) {
      kind = 'update';
      text = TSU_MSG[top];
    } else kind = 'switch';
    if (kind === 'switch' || kind === 'cancel') {
      const nm = new Map(now.map((e) => [e.i, e.lv])),
        pairs = new Set();
      prev.forEach((e) => {
        const nl = nm.get(e.i) || 0;
        if (nl < e.lv) pairs.add(e.lv + '>' + nl);
      });
      text = Array.from(pairs)
        .map((s) => s.split('>').map(Number))
        .sort((p, q) => q[0] - p[0])
        .map((o) => TSU_LV[o[0]] + (o[1] ? 'を' + TSU_LV[o[1]] + 'に切り替えます。' : 'を解除します。'))
        .join('');
    }
    push(x, { kind: kind, text: text, top: top, areas: now });
    prev = now;
    prevSig = sig;
    lastKind = kind;
  }
  sim._tsuTl = { key: key, ev: ev };
  return ev;
}
function tsuState(t) {
  // 報の通し番号・最新の報・現在の発表内容は tsuTimeline（全地震を合わせた発表の流れ）から求める
  const obs = new Map();
  let any = false;
  const hist = tsuTimeline().filter((e) => e.t <= t),
    last = hist.length ? hist[hist.length - 1] : null,
    gno = hist.length;
  for (let qi = 0; qi < sim.quakes.length; qi++) {
    const qk = sim.quakes[qi];
    const T = qk.tsu;
    if (!T || !T.reports.length) continue;
    any = true;
    for (const o of T.obs) {
      if (t < o.m[0][0]) continue;
      let e = obs.get(o.a);
      if (!e) {
        e = { ft: o.m[0][0], mx: 0, mt: 0, fin: false, segs: [] };
        obs.set(o.a, e);
      }
      const vis = o.m.filter((x) => x[0] <= t),
        lv = vis[vis.length - 1];
      if (lv && lv[1] > e.mx) {
        e.mx = lv[1];
        e.mt = lv[0];
        e.segs = vis.map((x) => x[1]);
        let mw = vis[0];
        for (const x of vis) {
          if (x[1] >= lv[1] - 1e-9) {
            mw = x;
            break;
          }
        }
        e.mw = mw;
        e.cur = lv;
        e.f1 = o.m[0];
      } // mw: 最大波（第N波・押し/引き）、cur: 最大を更新した波、f1: 第1波   // segs: 観測ごとの累積最大波高（棒グラフの段）
      if (t >= o.pk) e.fin = true;
    }
  }
  const arr = last ? last.areas : [];
  return { list: arr, obs, last, any, gno, hist };
}
/* ---------- 津波予報区の海岸線（data/tsunami_areas.geojson があるときだけ使用） ----------
   予報区名で TSU_AREAS と突き合わせ、海岸線に沿って色を付ける。
   名前が一致しない予報区・ファイルが無い場合は、従来の代表点マーカーで描く。 */
let TSUGEO_RAW = null,
  TSUGEO = null;
function loadTsuGeo() {
  fetch('/api/tsunami_geojson')
    .then((r) => (r.ok ? r.json() : null))
    .then((gj) => {
      if (gj && gj.features) TSUGEO_RAW = gj;
    })
    .catch(() => {});
}
function buildTsuGeo() {
  const norm = (s) =>
    String(s || '')
      .normalize('NFKC')
      .replace(/[\s・･·、,，]/g, '');
  const AR = sim.tsuAreas,
    byName = {};
  AR.forEach((a, i) => {
    byName[norm(a[0])] = i;
  });
  const KEYS = [
    'name',
    'Name',
    'NAME',
    'area_name',
    'AREA_NAME',
    'regionName',
    'Area',
    'area',
    '津波予報区名',
    '予報区名',
    '名称'
  ];
  const linesOf = (g) =>
    g.type === 'LineString'
      ? [g.coordinates]
      : g.type === 'MultiLineString'
        ? g.coordinates
        : g.type === 'Polygon'
          ? g.coordinates
          : g.type === 'MultiPolygon'
            ? [].concat(...g.coordinates)
            : [];
  const out = {},
    left = [],
    skipped = [];
  let hit = 0;
  for (const f of TSUGEO_RAW.features) {
    const p = f.properties || {},
      g = f.geometry;
    let id = null,
      nm = '';
    for (const k of KEYS) {
      if (p[k] != null) {
        if (!nm) nm = String(p[k]);
        if (byName[norm(p[k])] != null) {
          id = byName[norm(p[k])];
          break;
        }
      }
    }
    const lines = g ? linesOf(g).filter((l) => l.length >= 2) : [];
    if (!lines.length) {
      skipped.push(nm || '(名称なし)');
      continue;
    }
    if (id == null) {
      left.push({ nm: nm, lines: lines });
      continue;
    }
    (out[id] = out[id] || []).push(...lines);
    hit++;
  }
  // 名前が一致しなかった予報区は、(1)名称の部分一致 (2)代表点に最も近い余りの海岸線 の順で割り当てる
  const fuzzy = [];
  for (let i = 0; i < AR.length; i++) {
    if (out[i]) continue;
    const n = norm(AR[i][0]);
    const k = left.findIndex((L) => {
      const m = norm(L.nm);
      return m && (m.includes(n) || n.includes(m));
    });
    if (k >= 0) {
      out[i] = left[k].lines;
      fuzzy.push(AR[i][0] + ' ← ' + left[k].nm + '（名称の部分一致）');
      left.splice(k, 1);
    }
  }
  const dkm = (i, lines) => {
    const la = AR[i][1],
      lo = AR[i][2],
      kx = 111.32 * Math.cos((la * Math.PI) / 180);
    let b = 1e9;
    for (const l of lines)
      for (const c of l) {
        const d = Math.hypot((c[0] - lo) * kx, (c[1] - la) * 110.57);
        if (d < b) b = d;
      }
    return b;
  };
  const pairs = [];
  for (let i = 0; i < AR.length; i++) {
    if (out[i]) continue;
    left.forEach((L, k) => pairs.push([dkm(i, L.lines), i, k]));
  }
  pairs.sort((a, b) => a[0] - b[0]);
  const usedI = new Set(),
    usedK = new Set();
  for (const [d, i, k] of pairs) {
    if (d > 60 || usedI.has(i) || usedK.has(k)) continue;
    out[i] = left[k].lines;
    usedI.add(i);
    usedK.add(k);
    fuzzy.push(AR[i][0] + ' ← ' + left[k].nm + '（最寄り ' + Math.round(d) + 'km）');
  }
  TSUGEO = out;
  TSU_ANCH = {};
  console.log(
    'tsunami_areas.geojson: ' +
      hit +
      '/' +
      TSUGEO_RAW.features.length +
      ' features matched by name, ' +
      Object.keys(out).length +
      '/' +
      AR.length +
      ' areas have a coastline'
  );
  if (fuzzy.length) console.log('tsunami_areas.geojson: 名称が違うが割り当てた予報区:\n  ' + fuzzy.join('\n  '));
  const noGeo = AR.map((a) => a[0]).filter((n, i) => !out[i]);
  if (noGeo.length) console.warn('tsunami_areas.geojson: 海岸線が見つからない予報区（代表点マーカーで表示）:', noGeo);
  const unused = left.filter((L, k) => !usedK.has(k)).map((L) => L.nm);
  if (unused.length) console.warn('tsunami_areas.geojson: どの予報区にも対応しなかった feature:', unused);
  if (skipped.length) console.warn('tsunami_areas.geojson: 線・面の形状が無く使えなかった feature:', skipped);
}

/* ---------- 津波観測値の棒グラフ（観測地点から上へ積み上がる） ---------- */
let TSU_ANCH = {};
function tsuAnchor(i) {
  // 観測地点 [lat,lon]: 海岸線があればその中ほど、無ければ代表点
  if (TSU_ANCH[i]) return TSU_ANCH[i];
  const a = sim.tsuAreas[i];
  let r = [a[1], a[2]];
  const L = TSUGEO && TSUGEO[i];
  if (L && L.length) {
    let b = L[0];
    for (const l of L) if (l.length > b.length) b = l;
    const m = b[Math.floor(b.length / 2)];
    r = [m[1], m[0]];
  }
  return (TSU_ANCH[i] = r);
}
const tsuBarColor = (h) => (h >= 3 ? TSU_COL[4] : h >= 1 ? TSU_COL[3] : h >= 0.2 ? TSU_COL[2] : TSU_COL[1]);
const tsuBarPx = (h) => (h <= 0 ? 0 : h <= 6 ? Math.max(3, h * 13) : 78 + Math.log2(h / 6) * 14); // 6mまで13px/m、それ以上は対数で圧縮
let lastTsu = 0;
function updateTsu(ts, st) {
  const box = $('tsucard');
  if (!st.any) {
    box.style.display = 'none';
    return;
  }
  box.style.display = 'block';
  if ((ts || 0) - lastTsu < 200) return;
  lastTsu = ts || 0;
  let top = 0;
  for (const e of st.list) if (e.lv > top) top = e.lv;
  box.className = 'card tsucard tl' + top;
  let lab;
  if (top) lab = TSU_LV[top];
  else if (st.last && st.last.kind === 'cancel') lab = '解除';
  else if (st.last && st.last.kind === 'none') lab = '津波の心配なし';
  else lab = '発表前';
  let h =
    '<div class="th"><span class="tt">津波警報・注意報・津波情報</span><span class="tb" style="color:' +
    (top === 2 ? '#ffd23b' : '#fff') +
    '">' +
    lab +
    '</span>' +
    (st.last ? '<span class="tm">第' + st.gno + '報</span>' : '') +
    '</div>';
  if (st.last) {
    const r = st.last;
    // 発令・続報の文面は、全地震を合わせた現在の最高階級に合わせる（地震ごとの文面だと他の地震の警報と食い違うため）
    const txt = (r.kind === 'issue' || r.kind === 'update') && top ? TSU_MSG[top] : r.text;
    h +=
      '<div class="tm">発表 ' +
      clk(r.t) +
      (r.gst ? '　※' : '　') +
      magTxt(r) +
      '</div>' +
      '<div class="tx">' +
      txt +
      '</div>';
  } else h += '<div class="tx" style="color:#93a0b8">地震発生から約3分で第1報を発表します</div>';
  // 現在の発表状況: 階級ごとの予報区
  {
    const by = {};
    st.list.forEach((e) => (by[e.lv] = by[e.lv] || []).push(sim.tsuAreas[e.i][0]));
    const lvs = Object.keys(by)
      .map(Number)
      .sort((p, q) => q - p);
    h += '<div class="tsum"><div class="tsh0">現在の発表状況</div>';
    if (!lvs.length)
      h += '<div class="tsr" style="color:#93a0b8">発表中の津波警報・注意報・津波予報はありません。</div>';
    lvs.forEach((l) => {
      h +=
        '<div class="tsr"><span class="chip" style="background:' +
        TSU_COL[l] +
        ';color:' +
        (l === 2 ? '#111' : '#fff') +
        '">' +
        TSU_LV[l] +
        '</span><span class="tsn">' +
        by[l].length +
        '区域：' +
        by[l].map(escH).join('、') +
        '</span></div>';
    });
    h += '</div>';
  }
  if (st.list.length) {
    h +=
      '<div class="tw"><table><tr style="color:#93a0b8"><td>予報区</td><td></td><td>予想高さ</td><td>到達予想</td><td>観測</td></tr>';
    for (const e of st.list.slice(0, 40)) {
      const o = st.obs.get(e.i);
      const arr = e.imm ? 'ただちに来襲' : clk(e.ts).slice(0, 5);
      const dW = (x) => (x && x[3] < 0 ? '引き' : '押し');
      const ob =
        o && o.mx > 0
          ? (o.f1 ? '第1波' + dW(o.f1) + ' ' + clk(o.f1[0]).slice(0, 5) + '／' : '') +
            '最大' +
            o.mx.toFixed(1) +
            'm（第' +
            (o.mw ? o.mw[2] : 1) +
            '波' +
            dW(o.mw) +
            ' ' +
            clk(o.mw ? o.mw[0] : o.mt).slice(0, 5) +
            '）' +
            (o.fin ? '' : ' 観測中')
          : '';
      h +=
        '<tr><td>' +
        sim.tsuAreas[e.i][0] +
        '</td><td><span class="chip" style="background:' +
        TSU_COL[e.lv] +
        ';color:' +
        (e.lv === 2 ? '#111' : '#fff') +
        '">' +
        TSU_LV[e.lv].replace('津波', '') +
        '</span></td>' +
        '<td>' +
        e.hl +
        '</td><td>' +
        arr +
        '</td><td style="color:#9be7ff">' +
        ob +
        '</td></tr>';
    }
    h += '</table></div>';
  }
  // 発表の履歴（新しい順）。全地震を合わせた発表内容が変わった発表だけを載せる
  if (st.hist.length) {
    const KL = { issue: '発表', update: '更新', switch: '切替', cancel: '解除', none: '津波の心配なし', mag: 'M更新' };
    h += '<div class="tsh"><div class="tsh0">発表の履歴（' + st.hist.length + '件・新しい順）</div>';
    st.hist
      .map((e) => e)
      .reverse()
      .forEach((e) => {
        const by = {};
        e.areas.forEach((a) => (by[a.lv] = by[a.lv] || []).push(sim.tsuAreas[a.i][0]));
        const lvs = Object.keys(by)
          .map(Number)
          .sort((p, q) => q - p);
        const lab = e.kind === 'issue' || e.kind === 'update' ? TSU_LV[e.top] + KL[e.kind] : KL[e.kind];
        h +=
          '<div class="tsi" data-t="' +
          e.t +
          '" title="クリックでこの発表の時刻へ移動"><div class="tsih"><b style="color:' +
          (e.top ? TSU_COL[e.top] : '#e6ebf5') +
          '">' +
          lab +
          '</b><span class="tm">第' +
          e.no +
          '報</span><span class="tm">' +
          magTxt(e) +
          '</span><span class="tt2">' +
          clk(e.t) +
          ' 発表</span></div><div class="tx">' +
          ((e.kind === 'issue' || e.kind === 'update') && e.top ? TSU_MSG[e.top] : e.text) +
          '</div>' +
          lvs
            .map(
              (l) =>
                '<div class="tsr"><span class="chip" style="background:' +
                TSU_COL[l] +
                ';color:' +
                (l === 2 ? '#111' : '#fff') +
                '">' +
                TSU_LV[l] +
                '</span><span class="tsn">' +
                by[l].map(escH).join('、') +
                '</span></div>'
            )
            .join('') +
          '</div>';
      });
    h += '</div>';
  }
  eewSet(box, h);
}
