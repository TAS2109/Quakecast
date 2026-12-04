'use strict';

let seaMode = 'thin';
try {
  const m = localStorage.getItem('seaMode');
  if (m === 'off' || m === 'thin' || m === 'normal') seaMode = m;
} catch (_) {}
$('seaMode').value = seaMode;
$('seaMode').addEventListener('change', () => {
  seaMode = $('seaMode').value;
  try {
    localStorage.setItem('seaMode', seaMode);
  } catch (_) {}
});
let lastRank = 0,
  eewCurs = [],
  eewCards = [];
function updateRank(ts) {
  if (!sim || !AM || (ts || 0) - lastRank < 250) return;
  lastRank = ts || 0;
  const arr = [];
  for (let a = 0; a < AM.length; a++) {
    if (AM[a] >= 0.5) arr.push([a, AM[a]]);
  }
  arr.sort((p, q) => q[1] - p[1]);
  let h = '';
  arr.slice(0, 10).forEach((e, i) => {
    const c = shindoCls(e[1]);
    h +=
      '<tr><td class="no">' +
      (i + 1) +
      '</td><td>' +
      (ANAMES[e[0]] || '区域' + e[0]) +
      '</td><td class="num">' +
      fx1(e[1]) +
      '</td><td class="num"><span class="chip" style="background:' +
      clsColor(c) +
      '">' +
      CLASS_LABEL[c] +
      '</span></td></tr>';
  });
  $('rankTbl').innerHTML = h || '<tr><td style="color:#93a0b8">震度1以上の観測なし</td></tr>';
}
const EEW_LBL = ['待機中', '予報', '警報', '特別警報'];
function eewSet(el, html) {
  if (el._h !== html) {
    el.innerHTML = html;
    el._h = html;
  }
}
function eewTxt(el, t) {
  if (el._h !== t) {
    el.textContent = t;
    el.title = t;
    el._h = t;
  }
}
// その時点で観測された最大震度（陸上観測点）。チェックボックスで表示/非表示
// その瞬間の最大震度のアイコン（EEW欄の左隣。「最大震度を表示」の設定とは無関係に常に出す）
function updateMxIcon(m, show, mu) {
  const el = $('mxIco');
  if (!show) {
    if (el._d !== 'none') {
      el.style.display = 'none';
      el._d = 'none';
    }
    return;
  }
  if (el._d !== 'flex') {
    el.style.display = 'flex';
    el._d = 'flex';
  }
  const c = mu && (m < 0.5 || shindoCls(m) < 5) ? -2 : m < 0.5 ? -1 : shindoCls(m); // -2: 未入電（5弱以上が未入電で、入電済みの最大が5弱未満のとき）
  if (el._k === c) return;
  el._k = c;
  const box = el.querySelector('.mxb');
  if (c === -2) {
    box.style.background = clsColor(5);
    box.style.color = '#fff';
    box.innerHTML = '';
    return;
  }
  if (c < 0) {
    box.style.background = '#3a4357';
    box.style.color = '#93a0b8';
    box.innerHTML = '<span class="n">-</span>';
    return;
  }
  const L = CLASS_LABEL[c],
    n = L.charAt(0),
    s = L.length > 1 ? L.slice(1) : '';
  box.style.background = clsColor(c);
  box.style.color = c === 2 || c === 3 ? '#111' : '#fff';
  box.innerHTML = '<span class="n">' + n + '</span>' + (s ? '<span class="s">' + s + '</span>' : '');
}
function updateObs(m, i, mu) {
  const box = $('obs'),
    on = !!sim && $('showObs').checked;
  box.style.display = on ? 'flex' : 'none';
  if (!on) return;
  if (mu && (m < 0.5 || i < 0 || shindoCls(m) < 5)) {
    eewSet($('obsV'), '<span class="chip" style="background:' + clsColor(5) + ';color:#fff">未入電</span>');
    eewTxt($('obsA'), MUI >= 0 ? ANAMES[AREA[MUI]] || '区域' + AREA[MUI] : '');
    return;
  }
  if (m < 0.5 || i < 0) {
    eewSet($('obsV'), '<span style="color:#93a0b8">—</span>');
    eewTxt($('obsA'), '');
    return;
  }
  const c = shindoCls(m),
    tc = c === 2 || c === 3 ? '#111' : '#fff';
  eewSet(
    $('obsV'),
    '<span class="chip" style="background:' + clsColor(c) + ';color:' + tc + '">' + CLASS_LABEL[c] + '</span> ' + fx1(m)
  );
  eewTxt($('obsA'), ANAMES[AREA[i]] || '区域' + AREA[i]);
}
// 地震の数だけ緊急地震速報カードを作る（報の履歴は初期状態で閉じる）
function buildEewCards(n, keep) {
  // keep=true: 既存のカードはそのままで、足りない分だけ増やす
  const box = $('eewcards');
  if (keep) {
    while (eewCurs.length < n) eewCurs.push(null);
  } else {
    box.innerHTML = '';
    eewCards = [];
    eewCurs = new Array(n).fill(null);
  }
  for (let i = keep ? eewCards.length : 0; i < n; i++) {
    const c = document.createElement('div');
    c.className = 'card eewcard lv0';
    c.style.display = 'none';
    c._dsp = 'none'; // 最初のEEW発表まで表示しない
    c.innerHTML =
      '<div class="eh"><span class="ett r-ett">緊急地震速報</span>' +
      '</div>' +
      '<div class="tiles">' +
      '<div class="tile"><div class="k">予想最大震度</div><div class="v r-max"><span class="chipbig" style="background:#3a4357">-</span></div></div>' +
      '<div class="tile t-mag"><div class="k">マグニチュード</div><div class="v r-mag">-</div></div>' +
      '<div class="tile t-dep"><div class="k">深さ</div><div class="v eewDep r-dep">-</div></div></div>' +
      '<div class="pos r-pos">シミュレーション実行後に表示</div>' +
      '<div class="warn r-warn"></div>' +
      '<details class="histbox"><summary>報の履歴</summary><table class="hist r-hist"></table></details>';
    box.appendChild(c);
    const els = {};
    ['ett', 'max', 'mag', 'dep', 'pos', 'warn', 'hist'].forEach((k) => (els[k] = c.querySelector('.r-' + k)));
    eewCards.push({ el: c, r: (k) => els[k] });
  }
}
buildEewCards(1);
function updateEew() {
  sim.quakes.forEach((qk, i) => updateEewCard(qk, i));
}
// 見出し: 緊急地震速報(予報/警報/特別警報)　三陸沖で地震　#報数
function eewTitle(i, cur, lvmax) {
  const mk = ''; // 実際の発表には「地震1・地震2」の区別はないので付けない
  if (!cur) return '緊急地震速報' + mk;
  return (
    '緊急地震速報(' +
    EEW_LBL[lvmax] +
    ')' +
    (cur.plumOnly
      ? '<span class="plumTag">PLUM法</span>'
      : cur.plum
        ? '<span class="plumTag sub">PLUM法</span>'
        : '　') +
    escH(cur.epiName || '震源付近') +
    'で地震　#' +
    cur.no +
    (cur.final ? '(最終)' : '') +
    mk
  );
}
// この地震のEEWを消す時刻: EEWの発表が始まったあと、最初に発表される地震情報（震度速報など）の時刻。無ければ消さない
function infoCutT(qk) {
  const info = sim && sim.info,
    e = qk.eew;
  if (!e || !e.reports.length) return Infinity;
  const lastR = e.reports[e.reports.length - 1];
  if (!lastR.final && !qk.eewDone) return Infinity; // 続報が来る間は消さない（最終報より前に消えないように）
  const endT = lastR.t; // この地震のEEWの最後の報の時刻
  let v = Infinity;
  if (info) {
    const t0 = e.reports[0].t,
      c = qk._cut;
    if (c && c.info === info && c.t0 === t0) v = c.v;
    else {
      for (const g of info.groups) {
        // 地震情報の震源・Mは丸めた値（緯度経度は小数第2位、Mは第1位）なので、丸め誤差ぶんの許容を持たせて照合する（余震は座標が丸まっていない）
        if (
          !g.members.some(
            (m) =>
              Math.abs(m.delay - qk.delay) < 0.5 &&
              Math.abs(m.lat - qk.lat) < 0.0051 &&
              Math.abs(m.lon - qk.lon) < 0.0051 &&
              Math.abs(m.mag - qk.mag) < 0.051
          )
        )
          continue;
        for (const r of g.releases) if (r.t > t0 && r.t < v) v = r.t;
      }
      qk._cut = { info: info, t0: t0, v: v };
    }
  }
  if (!isFinite(v)) return endT + 60; // 震度1未満などで地震情報が出ない地震: 最後の報の1分後に消す
  return Math.max(v, endT + 60); // 地震情報が出たあとも、最終報から1分経つまでは表示する
}
function updateEewCard(qk, i) {
  const C = eewCards[i];
  if (!C) return;
  const card = C.el,
    R = C.r,
    e = qk.eew;
  let cur = null,
    lvmax = 0;
  const cut = infoCutT(qk); // 地震情報が出たらEEW（カード・地図の印・予想震度の塗り）は消える
  if (e && tcur < cut) {
    for (let k = 0; k < e.reports.length; k++) {
      const r = e.reports[k];
      if (r.t > tcur) break;
      cur = r;
      if (r.lv > lvmax) lvmax = r.lv;
    }
  }
  eewCurs[i] = cur;
  const shown = !!cur; // 最初の報が発表されるまでカードを出さない（発表に伴って増える）
  if (card._dsp !== (shown ? '' : 'none')) {
    card._dsp = shown ? '' : 'none';
    card.style.display = card._dsp;
  }
  if (!cur) {
    card.className = 'card eewcard lv0';
    eewSet(R('ett'), eewTitle(i, null, 0));
    eewSet(R('max'), '<span class="chipbig" style="background:#3a4357">-</span>');
    eewSet(R('mag'), '-');
    eewSet(R('dep'), '-');
    eewTxt(
      R('pos'),
      e
        ? tcur < qk.delay
          ? '発生前（' + qk.delay + '秒後に発生）'
          : '観測点でP波を検知中…'
        : '発表基準に達しませんでした'
    );
    eewTxt(R('warn'), '');
    eewSet(R('hist'), '');
    return;
  }
  card.className = 'card eewcard lv' + lvmax + (cur.plumOnly ? ' plumonly' : '');
  eewSet(R('ett'), eewTitle(i, cur, lvmax));
  const tc = cur.maxCls === 2 || cur.maxCls === 3 ? '#111' : '#fff';
  eewSet(
    R('max'),
    '<span class="chipbig" style="background:' + clsColor(cur.maxCls) + ';color:' + tc + '">' + cur.maxLabel + '</span>'
  );
  if (cur.plumOnly) {
    eewSet(R('mag'), '-');
    eewSet(R('dep'), '-');
  } // PLUM法（仮定震源）はM・深さを表示しない
  else {
    eewSet(R('mag'), 'M' + cur.mag.toFixed(1));
    eewSet(R('dep'), cur.depth + '<small>km</small>');
  }
  R('pos').classList.toggle('noint', !!cur.noInt); // 震源名・座標の行は出さない（発表前後の状態表示と、深発地震の注記のみ）
  eewTxt(R('pos'), cur.noInt ? '深発地震のため予想震度不明' : '');
  // 警報対象は地名だけを1行で表示（区域別の予想震度は表示しない）。範囲が広ければ地域区分でまとめる
  let w = '';
  if (lvmax >= 2) {
    if (cur.areas.length) {
      const byRegion = new Set(cur.areas.map((a) => a.pref)).size > 6,
        best = {};
      cur.areas.forEach((a) => {
        const key = byRegion ? a.region : a.pref.replace(/^(.+)[都府県]$/, '$1');
        if (!(key in best) || a.cls > best[key]) best[key] = a.cls;
      });
      w =
        '警報対象：' +
        Object.keys(best)
          .sort((p, q) => best[q] - best[p])
          .join('、');
    } else w = '警報対象：該当地域なし';
  }
  eewTxt(R('warn'), w);
  const hist = e.reports
    .filter((r) => r.t <= tcur)
    .slice(-4)
    .reverse();
  eewSet(
    R('hist'),
    '<tr><td>報</td><td>経過</td><td>M</td><td>深さ</td><td>最大</td></tr>' +
      hist
        .map(
          (r) =>
            '<tr><td>' +
            r.no +
            '</td><td>' +
            r.t +
            '秒</td><td>' +
            (r.plumOnly ? 'PLUM法' : r.mag.toFixed(1)) +
            '</td><td>' +
            (r.plumOnly ? '-' : r.depth + 'km') +
            '</td><td>' +
            r.maxLabel +
            '</td></tr>'
        )
        .join('')
  );
}
