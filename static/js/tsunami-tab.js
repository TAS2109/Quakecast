'use strict';

/* ---------- 津波タブ（強震モニタ・地震情報とは独立した画面）----------
   津波警報・注意報・津波情報の表と、予報区の海岸線の色分け・観測した津波の高さを、専用の地図に表示する。
   シミュレーションの時刻(tcur)に合わせて、発表済みの情報だけを表示する。 */
let tmap = null,
  tmLayer = null,
  tsuSig = '',
  tsuFitted = false,
  lastTsuTab = -1e9;
function ensureTsuMap() {
  if (!tmap) {
    tmap = L.map('tmap', {
      zoomSnap: 0.25,
      minZoom: 4,
      maxZoom: 11,
      worldCopyJump: false,
      zoomAnimation: false,
      markerZoomAnimation: false,
      fadeAnimation: false
    }).setView([36.3, 137.6], 5.5);
    L.layerGroup([esri('Canvas/World_Dark_Gray_Base', ATTR_BASE), esri('Canvas/World_Dark_Gray_Reference', '')]).addTo(
      tmap
    );
    tmLayer = L.layerGroup().addTo(tmap);
    let lg = '<span>津波</span>';
    for (let k = 1; k <= 4; k++)
      lg +=
        '<span class="chip" style="background:' +
        TSU_COL[k] +
        ';color:' +
        (k === 2 ? '#111' : '#fff') +
        '">' +
        TSU_LV[k].replace('津波', '') +
        '</span>';
    $('tmLegend').innerHTML = lg;
  }
  setTimeout(() => {
    tmap.invalidateSize();
    tsuSig = '';
    lastTsu = -1e9;
    tsuTabUpdate(performance.now(), true);
  }, 0);
}
window.addEventListener('resize', () => {
  if (tmap && curTab === 'tsu') tmap.invalidateSize();
});
function drawTsuMap(st) {
  if (!tmap) return;
  tmLayer.clearLayers();
  if (!st || (!st.list.length && !st.obs.size)) return;
  if (TSUGEO_RAW && !TSUGEO) buildTsuGeo();
  const bb = L.latLngBounds([]);
  for (const e of st.list) {
    const a = sim.tsuAreas[e.i],
      o = st.obs.get(e.i);
    const tip =
      escH(a[0]) +
      '　' +
      TSU_LV[e.lv] +
      '（' +
      escH(String(e.hl)) +
      '）' +
      (o && o.mx > 0 ? '　観測' + o.mx.toFixed(1) + 'm' : '');
    const lines = TSUGEO && TSUGEO[e.i];
    if (lines && lines.length) {
      for (const ln of lines) {
        const ll = ln.map((p) => [p[1], p[0]]);
        L.polyline(ll, { color: '#000', weight: 8, opacity: 0.75, interactive: false }).addTo(tmLayer);
        L.polyline(ll, { color: TSU_COL[e.lv], weight: 5, opacity: 1 })
          .bindTooltip(tip, { sticky: true })
          .addTo(tmLayer);
        ll.forEach((p) => bb.extend(p));
      }
    } else {
      L.circleMarker([a[1], a[2]], { radius: 7, color: '#000', weight: 2, fillColor: TSU_COL[e.lv], fillOpacity: 1 })
        .bindTooltip(tip)
        .addTo(tmLayer);
      bb.extend([a[1], a[2]]);
    }
  }
  for (const [i, o] of st.obs) {
    if (!(o.mx > 0) || !o.segs || !o.segs.length) continue;
    const p = tsuAnchor(i),
      h = Math.round(tsuBarPx(o.mx));
    const ic = L.divIcon({
      className: '',
      iconSize: [0, 0],
      iconAnchor: [0, 0],
      html:
        '<div style="position:absolute;left:-5px;bottom:0;width:10px;height:' +
        h +
        'px;background:' +
        tsuBarColor(o.mx) +
        ';border:1px solid #000"></div>' +
        '<div style="position:absolute;left:-30px;width:70px;text-align:center;bottom:' +
        (h + 2) +
        'px;font:bold 11px sans-serif;color:#fff;text-shadow:0 0 3px #000,0 0 3px #000">' +
        o.mx.toFixed(1) +
        'm</div>'
    });
    L.marker(p, { icon: ic, keyboard: false, interactive: false }).addTo(tmLayer);
    bb.extend(p);
  }
  if (!tsuFitted && bb.isValid()) {
    tsuFitted = true;
    tmap.fitBounds(bb.pad(0.2), { maxZoom: 8, animate: false });
  }
}
function tsuTabUpdate(ts, force) {
  if (curTab !== 'tsu') return;
  $('tPlay').textContent = playing ? '❚❚' : '►';
  $('tTime').textContent = sim ? clk(tcur) + '（経過 ' + fmtT(tcur) + '）' : '—';
  if (!force && (ts || 0) - lastTsuTab < 200) return;
  lastTsuTab = ts || 0;
  const empty = $('tsuEmpty');
  if (!sim) {
    empty.textContent =
      '強震モニタ画面でシミュレーションを実行すると、ここに津波警報・注意報・津波情報が表示されます。（実行ボタンはこの画面の上にもあります）';
    empty.style.display = 'block';
    $('tsucard').style.display = 'none';
    if (tsuSig !== 'empty') {
      tsuSig = 'empty';
      drawTsuMap(null);
    }
    return;
  }
  const st = tsuState(tcur);
  empty.textContent =
    sim.mode === 'sim'
      ? '「地震の再現のみ」モードでは津波は計算しません。'
      : '現在、発表中の津波警報・注意報・津波情報はありません。';
  empty.style.display = st.any ? 'none' : 'block';
  updateTsu(ts, st);
  const sig =
    st.list.map((e) => e.i + ':' + e.lv).join(',') +
    '|' +
    Array.from(st.obs.entries())
      .map((r) => r[0] + ':' + (r[1].mx > 0 ? r[1].mx.toFixed(1) : 0) + ':' + (r[1].segs ? r[1].segs.length : 0))
      .join(',');
  if (sig !== tsuSig) {
    tsuSig = sig;
    drawTsuMap(st);
  }
}
// 津波情報が更新されたら、強震モニタ表示中なら数秒だけ津波タブへ切り替える（「津波の心配なし」だけの発表では切り替えない）
let tsuRef = null,
  tsuCnt = 0;
function tsuWatch(ts) {
  if (!sim || !sim.quakes) {
    tsuRef = null;
    tsuCnt = 0;
    return;
  }
  if (tsuRef !== sim) {
    tsuRef = sim;
    tsuCnt = 0;
  }
  const n = tsuTimeline().filter((e) => e.t <= tcur && e.kind !== 'none').length;
  if (n > tsuCnt && playing && ts - seekStamp > 800) autoSwitch('tsu');
  tsuCnt = n;
}
$('tRun').onclick = () => $('runFab').click();
$('tPlay').onclick = () => $('play').click();
$('tRestart').onclick = () => $('restart').click();
$('iRun').onclick = () => $('runFab').click();
$('iPlay').onclick = () => $('play').click();
$('iRestart').onclick = () => $('restart').click();
$('restart').addEventListener('click', () => {
  seekStamp = performance.now();
});
$('seek').addEventListener('input', () => {
  seekStamp = performance.now();
});
const escH = (s) => String(s).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c]);
function chipHtml(c) {
  return (
    '<span class="chip" style="background:' +
    infoColor(c) +
    ';color:' +
    (c === 2 || c === 3 ? '#111' : '#fff') +
    '">震度' +
    CLASS_LABEL[c] +
    '</span>'
  );
}
// 地震情報タブの「地図上」の表示だけは、5弱→5-、5強→5+ のように短い表記にする
function mapChip(c) {
  return (
    '<span class="chip" style="background:' +
    infoColor(c) +
    ';color:' +
    (c === 2 || c === 3 ? '#111' : '#fff') +
    '">震度' +
    NUM_LABEL[c] +
    '</span>'
  );
}
function jdt(t) {
  const d = new Date(simClock0 + t * 1000);
  return d.getDate() + '日' + d.getHours() + '時' + pad2(d.getMinutes()) + '分';
}
function jfull(t) {
  const d = new Date(simClock0 + t * 1000);
  return d.getMonth() + 1 + '月' + d.getDate() + '日 ' + d.getHours() + '時' + pad2(d.getMinutes()) + '分';
}
function llTxt(m) {
  return (
    (m.lat >= 0 ? '北緯' : '南緯') +
    Math.abs(m.lat).toFixed(1) +
    '度、' +
    (m.lon >= 0 ? '東経' : '西経') +
    Math.abs(m.lon).toFixed(1) +
    '度'
  );
}
function magTxt(m) {
  return m.gst ? 'M8以上の巨大地震' : m.ge ? 'M' + m.mag.toFixed(1) + '程度以上' : 'M' + m.mag.toFixed(1);
}
// 気象庁の発表文に近い形: 「○日○時○分ころ、地震がありました。」＋震源地（緯度経度）・深さ・規模
function memHtml(ms) {
  return ms
    .map(
      (m) =>
        '<div class="bl">' +
        jdt(m.delay) +
        'ころ、地震がありました。</div>' +
        '<div class="im">震源地は、<b>' +
        escH(m.epi) +
        '</b>（' +
        llTxt(m) +
        '）で、震源の深さは' +
        (m.depth < 1 ? 'ごく浅く' : '約' + m.depth + 'km') +
        '、地震の規模（マグニチュード）は<b>' +
        (m.gst ? 'M8以上の巨大地震' : m.ge ? m.mag.toFixed(1) + '程度以上' : m.mag.toFixed(1)) +
        '</b>と推定されます。</div>'
    )
    .join('');
}
// 震度別（震度の大きい順）に区域名を並べる（震度速報の形式）
function areasHtml(areas) {
  const by = {};
  areas.forEach((a) => {
    (by[a[1]] = by[a[1]] || []).push(a);
  });
  return Object.keys(by)
    .map(Number)
    .sort((p, q) => q - p)
    .map(
      (c) =>
        '<div class="ic">' + chipHtml(c) + '<div class="ia">' + by[c].map((a) => escH(a[0])).join('、') + '</div></div>'
    )
    .join('');
}
// 震度別 → 都道府県別 → 区域（各地の震度に関する情報の形式。detail=true で計測震度・観測点数も付ける）
function areasByPref(areas, detail) {
  const by = {};
  areas.forEach((a) => {
    (by[a[1]] = by[a[1]] || []).push(a);
  });
  return Object.keys(by)
    .map(Number)
    .sort((p, q) => q - p)
    .map((c) => {
      const pf = new Map();
      by[c].forEach((a) => {
        const p = a[4] || 'その他';
        if (!pf.has(p)) pf.set(p, []);
        pf.get(p).push(a);
      });
      let h = '';
      pf.forEach((list, p) => {
        h +=
          '<span class="pf"><b>' +
          escH(p) +
          '</b> ' +
          list
            .map((a) => {
              const nm = a[4] && a[0].indexOf(a[4]) === 0 && a[0].length > a[4].length ? a[0].slice(a[4].length) : a[0];
              return escH(nm) + (detail ? ' <i>(' + fx1(a[2]) + ')</i>' : '');
            })
            .join('、') +
          '</span>';
      });
      return '<div class="ic">' + chipHtml(c) + '<div class="ia">' + h + '</div></div>';
    })
    .join('');
}
// 未入電の観測点を震度情報に反映する: 発表時点で未入電の区域は、入電している観測点だけで震度を出し直し、
// 数時間後（2.5〜4時間）に「未入電だった観測点の震度」を発表して元の値に更新する
function muInfoPatch(v) {
  if (!v.info || !MUF || !muOn()) return;
  const dt = v.dt,
    nf = v.nf,
    fl = [];
  for (let i = 0; i < N; i++) if (MUF[i] >= 0) fl.push(i);
  if (!fl.length) return;
  const n2id = {};
  for (const k in ANAMES) n2id[ANAMES[k]] = parseInt(k);
  const aset = new Set(fl.map((i) => AREA[i])),
    AX = {},
    byA = {};
  for (let i = 0; i < N; i++) {
    if (SEA && SEA[i]) continue;
    const a = AREA[i];
    if (aset.has(a)) (byA[a] = byA[a] || []).push(i);
  }
  aset.forEach((a) => {
    const arr = new Int16Array(nf),
      st = byA[a] || [];
    let cm = -999;
    for (let f = 0; f < nf; f++) {
      const o = f * N;
      for (const i of st) {
        if (MUF[i] >= 0 && f >= MUF[i]) continue;
        const x = Q[o + i];
        if (x > cm) cm = x;
      }
      arr[f] = cm;
    }
    AX[a] = arr;
  });
  const fr = (t) => {
    const f = Math.round(t / dt);
    return f < 0 ? 0 : f > nf - 1 ? nf - 1 : f;
  };
  const gs = v.info.groups,
    grp = new Map(),
    recT = new Map();
  fl.forEach((i) => {
    const tf = MUF[i] * dt;
    let gi = 0;
    gs.forEach((G, k) => {
      if (G.t0 <= tf + 1) gi = k;
    });
    grp.set(i, gi);
    recT.set(gi, Math.max(recT.get(gi) || 0, tf + 9000 + Math.random() * 5400));
  });
  gs.forEach((G, gi) => {
    G.releases.forEach((r) => {
      const f = fr(r.t),
        act = fl.filter((i) => grp.get(i) === gi && f >= MUF[i]);
      if (!act.length) return;
      if (r.areas) {
        r._a0 = r.areas;
        const as = new Set(act.map((i) => AREA[i])),
          minc = r.k === 'sokuho' ? 3 : r.minc || 1,
          rows = [];
        r.areas.forEach((row) => {
          const id = n2id[row[0]];
          if (id != null && as.has(id)) {
            const nv = AX[id][f] * 0.1,
              c = nv < 0.5 ? 0 : shindoCls(nv);
            if (c < minc) return;
            row = row.slice();
            row[1] = c;
            row[2] = Math.floor(nv * 10) / 10;
          }
          rows.push(row);
        });
        rows.sort((p, q) => q[2] - p[2]);
        r.areas = rows;
      }
      if (r.mx) {
        const m2 = CUMV2[f] * 0.1,
          c = m2 < 0.5 ? 0 : shindoCls(m2);
        r.mx = [c, CLASS_LABEL[c]];
      }
      r.mu = Array.from(new Set(act.map((i) => ANAMES[AREA[i]] || '区域' + AREA[i])));
    });
    const tr = recT.get(gi);
    if (!tr) return;
    const best = new Map();
    fl.filter((i) => grp.get(i) === gi).forEach((i) => {
      const nm = ANAMES[AREA[i]] || '区域' + AREA[i],
        x = MUPK[i];
      if (!best.has(nm) || x > best.get(nm)) best.set(nm, x);
    });
    const rec = Array.from(best.entries())
      .map((e) => [e[0], shindoCls(e[1] * 0.1), Math.floor(e[1]) / 10])
      .sort((p, q) => q[2] - p[2]);
    let lastK = null;
    for (let k = G.releases.length - 1; k >= 0; k--) {
      if (G.releases[k].k === 'kakuchi') {
        lastK = G.releases[k];
        break;
      }
    }
    const c = CUMV[fr(tr)] * 0.1,
      cc = c < 0.5 ? 0 : shindoCls(c);
    G.releases.forEach((r) => {
      if (r.t >= tr) {
        r.mu = null;
      }
    });
    G.releases.push({
      t: Math.round(tr * 10) / 10,
      k: 'miu',
      upd: true,
      mx: [cc, CLASS_LABEL[cc]],
      mem: G.members,
      rec: rec,
      areas: lastK ? lastK._a0 || lastK.areas : []
    });
    G.releases.sort((p, q) => p.t - q.t);
    v.info.end = Math.max(v.info.end, tr + 20);
  });
}
function relHtml(r, isNew, t0) {
  let b = '';
  const mxLine =
    r.mx && r.mx[0] > 0 ? '<div class="im">最大震度' + CLASS_LABEL[r.mx[0]] + 'を観測しています。</div>' : '';
  const tsu = r.tsu != null ? '<div class="itsu">' + TSU_TXT[r.tsu] + '</div>' : '';
  if (r.k === 'sokuho')
    b =
      '<div class="bl">' +
      jdt(t0) +
      'ころ、地震がありました。</div>' +
      areasHtml(r.areas) +
      '<div class="inote">震度3以上を観測した地域をお知らせします。今後の情報にご注意ください。</div>';
  else if (r.k === 'gensen') b = memHtml(r.mem) + tsu;
  else if (r.k === 'gs')
    b =
      memHtml(r.mem) +
      mxLine +
      tsu +
      '<div class="inote">' +
      (r.minc >= 3 ? '震度3以上' : '震度1以上') +
      'を観測した地域</div>' +
      areasByPref(r.areas, false);
  else if (r.k === 'genkou') {
    const ch = r.mem
      .map((m, i) => {
        const o = r.old && r.old[i];
        if (o == null) return '';
        if (o === -1) return 'マグニチュードを「M8以上の巨大地震」から' + m.mag.toFixed(1) + 'に更新します。';
        return Math.abs(o - m.mag) >= 0.05
          ? 'マグニチュードを' + o.toFixed(1) + 'から' + m.mag.toFixed(1) + 'に更新します。'
          : '';
      })
      .filter((x) => x)
      .join('');
    b =
      memHtml(r.mem) +
      '<div class="im">' +
      (ch || '震源要素を精査しました。マグニチュード・震源の位置に変更はありません。') +
      '</div>' +
      mxLine +
      tsu;
  } else if (r.k === 'miu')
    b =
      memHtml(r.mem) +
      '<div class="im">震度5弱以上未入電となっていた観測点の震度を確認しました。</div>' +
      (r.rec || [])
        .map(
          (e) =>
            '<div class="ic">' +
            chipHtml(e[1]) +
            '<div class="ia">' +
            escH(e[0]) +
            '（計測震度 ' +
            fx1(e[2]) +
            '）</div></div>'
        )
        .join('') +
      mxLine;
  else
    b =
      memHtml(r.mem) +
      mxLine +
      '<div class="inote">震度1以上を観測した地域' +
      (r.dtl ? '（計測震度）' : '') +
      '</div>' +
      areasByPref(r.areas, !!r.dtl);
  if (r.mu && r.mu.length && r.k !== 'miu')
    b +=
      '<div class="inote" style="color:#ffb54a">震度5弱以上未入電の観測点があります：' +
      r.mu.map(escH).join('、') +
      '</div>';
  return (
    '<div class="ir' +
    (isNew ? ' new' : '') +
    '"><div class="rh"><b>' +
    INFO_KIND[r.k] +
    '</b>' +
    (r.upd ? '<span class="ru">更新</span>' : '') +
    '<span class="rt">' +
    jfull(r.t) +
    ' 気象庁発表</span></div>' +
    b +
    '</div>'
  );
}
function grpSub(x) {
  return x.mm
    ? escH(x.mm.epi) + '　' + magTxt(x.mm) + (x.ms.length > 1 ? '　ほか' + (x.ms.length - 1) + '件' : '')
    : '震源の情報を待っています…';
}
function grpGroupNote(G) {
  return G.members.length > 1
    ? '<span class="gm">近接して発生した' +
        G.members.length +
        'つの地震を、一つの地震としてまとめて発表しています</span>'
    : '';
}
// 右側の描画: 上=地震の一覧（複数あるときだけ）、下=選んだ対象（全体 / 1つの地震）の詳細
function renderInfoBody(prev) {
  const gs = sim.info.groups,
    vis = infoVis,
    st = imState,
    det = $('iDetail'),
    lst = $('iList');
  const sc = [lst.scrollTop, det.scrollTop];
  const vg = gs.map((g, i) => i).filter((i) => vis[i] > 0);
  if (!vg.length) {
    $('iTop').style.display = 'none';
    det.innerHTML = '<div class="iempty">まだ情報は発表されていません。</div>';
    return;
  }
  const multi = gs.length > 1;
  if (!multi) isel = vg[0];
  else if (isel !== 'all' && !st.per[isel]) isel = 'all';
  // ---- 一覧 ----
  if (multi) {
    $('iTop').style.display = 'flex';
    const rows = vg.filter(
      (i) =>
        i === isel ||
        (st.per[i].mxc >= ifilt &&
          (iaft === 'all' || (iaft === 'aft') === !!gs[i].aft) &&
          (!imag || (st.per[i].mm && st.per[i].mm.mag >= imag)))
    );
    rows.sort(
      isort === 'mx' ? (a, b) => st.per[b].mxc - st.per[a].mxc || gs[b].t0 - gs[a].t0 : (a, b) => gs[b].t0 - gs[a].t0
    );
    $('iSum').innerHTML =
      '<span>発表済みの地震</span><b>' +
      vg.length +
      '</b><span>件' +
      (rows.length < vg.length ? '（表示' + rows.length + '件）' : '') +
      '</span>' +
      '<span class="sp"></span>' +
      '<select id="iSort" title="並べ替え"><option value="new"' +
      (isort === 'new' ? ' selected' : '') +
      '>新しい順</option><option value="mx"' +
      (isort === 'mx' ? ' selected' : '') +
      '>最大震度の大きい順</option></select>' +
      '<select id="iFilt" title="絞り込み">' +
      [
        [0, 'すべて'],
        [2, '震度2以上'],
        [3, '震度3以上'],
        [4, '震度4以上'],
        [5, '震度5弱以上']
      ]
        .map((o) => '<option value="' + o[0] + '"' + (ifilt === o[0] ? ' selected' : '') + '>' + o[1] + '</option>')
        .join('') +
      '</select>' +
      '<select id="iAft" title="余震の表示">' +
      [
        ['all', '本震・余震'],
        ['main', '余震を除く'],
        ['aft', '余震のみ']
      ]
        .map((o) => '<option value="' + o[0] + '"' + (iaft === o[0] ? ' selected' : '') + '>' + o[1] + '</option>')
        .join('') +
      '</select>' +
      '<select id="iMag" title="マグニチュードで絞り込み">' +
      [
        [0, 'M指定なし'],
        [4, 'M4以上'],
        [5, 'M5以上'],
        [6, 'M6以上']
      ]
        .map((o) => '<option value="' + o[0] + '"' + (imag === o[0] ? ' selected' : '') + '>' + o[1] + '</option>')
        .join('') +
      '</select>';
    $('iAft').onchange = (e) => {
      iaft = e.target.value;
      renderInfoBody(null);
    };
    $('iMag').onchange = (e) => {
      imag = parseFloat(e.target.value);
      renderInfoBody(null);
    };
    $('iSort').onchange = (e) => {
      isort = e.target.value;
      renderInfoBody(null);
    };
    $('iFilt').onchange = (e) => {
      ifilt = parseInt(e.target.value);
      renderInfoBody(null);
    };
    let h =
      '<div class="iqr all' +
      (isel === 'all' ? ' sel' : '') +
      '" data-k="all"><span class="no all">全体</span><div class="qm"><div class="q1">全地震の最大震度</div>' +
      '<div class="q2">' +
      st.all.size +
      '区域で震度1以上</div></div>' +
      (st.mxAll ? chipHtml(st.mxAll) : '') +
      '</div>';
    h += rows
      .map((i) => {
        const x = st.per[i],
          G = gs[i],
          isNew = prev && vis[i] > (prev[i] || 0);
        return (
          '<div class="iqr' +
          (i === isel ? ' sel' : '') +
          (isNew ? ' new' : '') +
          '" data-k="' +
          i +
          '"><span class="no" style="background:' +
          QC(i) +
          '">' +
          (i + 1) +
          '</span><div class="qm">' +
          '<div class="q1">' +
          clk(G.t0).slice(0, 5) +
          '頃　<b>' +
          (x.mm ? escH(x.mm.epi) : '震源を調査中') +
          '</b>' +
          (G.aft ? '<span class="aftag">余震</span>' : '') +
          (x.mm ? '　' + magTxt(x.mm) : '') +
          '</div>' +
          '<div class="q2">' +
          (x.mm ? (x.mm.depth < 1 ? 'ごく浅い' : '深さ約' + x.mm.depth + 'km') + '　' : '') +
          x.areas.size +
          '区域　発表' +
          x.nrel +
          '回' +
          (x.nmem > 1 ? '　' + x.nmem + '件まとめ' : '') +
          '</div></div>' +
          (x.mxc ? chipHtml(x.mxc) : '') +
          '</div>'
        );
      })
      .join('');
    if (!rows.length) h += '<div class="iempty" style="margin:14px">条件に合う地震はありません。</div>';
    lst.innerHTML = h;
    lst.onclick = (e) => {
      const r = e.target.closest('.iqr');
      if (!r) return;
      const k = r.dataset.k;
      selectInfo(k === 'all' ? 'all' : parseInt(k));
    };
  } else $('iTop').style.display = 'none';
  // ---- 詳細 ----
  let d = '';
  if (isel === 'all') {
    d =
      '<div class="igc"><div class="igh"><span class="no all">全体</span><span class="gt">全地震の最大震度</span>' +
      '<span class="gs">' +
      vg.length +
      '件の地震について、区域ごとの最大震度を重ねて表示しています（上付きの数字は、その震度を出した地震の番号）。地図も同じ内容です。</span>' +
      (st.mxAll ? chipHtml(st.mxAll) : '') +
      '</div>' +
      '<div class="isec"><div class="ish">各地の震度（区域別・' +
      st.all.size +
      '区域）' +
      cntHtml(st.all) +
      '</div>' +
      distHtml(st.all, true) +
      '</div></div>';
  } else {
    const x = st.per[isel],
      G = gs[isel],
      rel = G.releases.slice(0, vis[isel]);
    d =
      '<div class="igc"><div class="igh">' +
      (multi ? '<span class="no" style="background:' + QC(isel) + '">' + (isel + 1) + '</span>' : '') +
      '<span class="gt">' +
      (multi ? 'この地震' : '地震') +
      '</span>' +
      '<span class="gs">発生 ' +
      clk(G.t0) +
      '頃　' +
      grpSub(x) +
      (G.members.length > 1 ? '<br>' + grpGroupNote(G) : '') +
      '</span>' +
      (x.mxc ? chipHtml(x.mxc) : '') +
      '</div>' +
      '<div class="isec"><div class="ish">各地の震度（区域別・' +
      x.areas.size +
      '区域）' +
      cntHtml(x.areas) +
      '</div>' +
      distHtml(x.areas, false) +
      '</div>' +
      '<div class="isec"><div class="ish">発表の履歴（' +
      rel.length +
      '件・新しい順）</div>' +
      rel
        .map((r, k) => [r, k])
        .reverse()
        .map((rk) => relHtml(rk[0], prev != null && rk[1] >= (prev[isel] || 0), G.t0))
        .join('') +
      '</div></div>';
  }
  det.innerHTML = d;
  lst.scrollTop = sc[0];
  if (det.dataset.k === String(isel)) det.scrollTop = sc[1];
  else det.scrollTop = 0;
  det.dataset.k = String(isel);
}
function updateInfo(ts) {
  if (curTab === 'info') {
    $('iPlay').textContent = playing ? '❚❚' : '►';
    $('iTime').textContent = sim ? clk(tcur) + '（経過 ' + fmtT(tcur) + '）' : '—';
  }
  if ((ts || 0) - lastInfo < 150) return;
  lastInfo = ts || 0;
  if (!sim || !sim.info) {
    if (infoSig !== 'empty') {
      $('iTop').style.display = 'none';
      infoVis = null;
      iSimRef = null;
      $('iDetail').innerHTML =
        '<div class="iempty">強震モニタ画面でシミュレーションを実行すると、ここに震度速報・地震情報が発表されます。<br>（実行ボタンはこの画面の上にもあります）</div>';
      infoSig = 'empty';
      imState = null;
      drawInfoMap();
    }
    return;
  }
  if (iSimRef !== sim) {
    iSimRef = sim;
    isel = 'all';
    infoSig = '';
    infoPrev = null;
    imRefit = true;
  } // 新しいシミュレーション: 選択を「全体」に戻す
  const gs = sim.info.groups;
  const vis = gs.map((g) => {
    let n = 0;
    for (const r of g.releases) {
      if (r.t > tcur) break;
      n++;
    }
    return n;
  });
  const total = vis.reduce((a, b) => a + b, 0),
    grew = total > infoCnt;
  if (grew && playing && ts - seekStamp > 800) {
    // 再生中に新しい情報が発表された（シークや巻き戻しは除く）
    if (curTab !== 'info') infoUnread += total - infoCnt;
    renderBadge();
    autoSwitch();
  }
  infoCnt = total;
  const sig = vis.join(',');
  if (sig === infoSig) return;
  infoSig = sig;
  const prev = grew && infoPrev && infoPrev.length === vis.length ? infoPrev : null;
  infoVis = vis;
  imState = infoState(vis);
  renderInfoBody(prev);
  infoPrev = vis.slice();
  drawInfoMap();
}

// 津波の発表の履歴をクリックすると、その発表の時刻へ移動する
$('tsucard').addEventListener('click', (ev) => {
  const it = ev.target.closest && ev.target.closest('.tsi[data-t]');
  if (!it || !sim) return;
  seekStamp = performance.now();
  tcur = Math.min(parseFloat(it.dataset.t), limT());
  $('seek').value = tToS(tcur);
  $('tlabel').textContent = fmtT(tcur);
  lastTsu = -1e9;
  tsuSig = '';
  tsuTabUpdate(performance.now(), true);
});
