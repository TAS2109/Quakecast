'use strict';

/* ---------- 実際の地震の検索 → 震源を自動セット ---------- */
const qsEsc = (t) =>
  String(t == null ? '' : t).replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
  );
const QS_CLS = { 1: 1, 2: 2, 3: 3, 4: 4, '5弱': 5, '5強': 6, '6弱': 7, '6強': 8, 7: 9 };
let qsLimit = 60,
  qsSig = '',
  qsItems = [],
  qsSeq = 0,
  qsAbort = null;
const qsJst = (off) => new Date(Date.now() + 9 * 3600e3 - off * 86400e3).toISOString().slice(0, 10); // JSTの日付(YYYY-MM-DD)
const QS_FAMOUS = [
  ['東北沖 2011', '2011-03-11', '2011-03-11', { mag: '7' }],
  ['熊本 2016', '2016-04-14', '2016-04-16', { int: '6-' }],
  ['能登半島 2024', '2024-01-01', '2024-01-01', { mag: '6' }],
  ['北海道胆振東部 2018', '2018-09-06', '2018-09-06', { int: '6-' }],
  ['新潟県中越 2004', '2004-10-23', '2004-10-23', { int: '6-' }],
  ['十勝沖 2003', '2003-09-26', '2003-09-26', { mag: '7' }],
  ['阪神・淡路 1995', '1995-01-17', '1995-01-17', { mag: '6' }],
  ['関東大震災 1923', '1923-09-01', '1923-09-01', { mag: '7' }],
  ['小笠原西方沖 2015（深発）', '2015-05-30', '2015-05-30', { mag: '7' }]
];
/* 複数震源の例。発生時刻は「秒後」（最大300秒）に収まる実在の連続地震と、広域破壊の近似配置 */
const QS_MULTI = [
  {
    n: '能登 2024（前震→本震）',
    note: '16:06頃のM5.5の約4分後に、16:10のM7.6が発生（時刻・値は概数）',
    q: [
      { lat: 37.5, lon: 137.3, mag: 5.5, depth: 12, delay: 0 },
      { lat: 37.49, lon: 137.27, mag: 7.6, depth: 15, delay: 240 }
    ]
  },
  {
    n: '福島県沖 2022（前震→本震）',
    note: '23:34のM6.1の約2分後に、23:36のM7.4が発生。EEWが短時間に2回続いた例（値は概数）',
    q: [
      { lat: 37.6, lon: 141.6, mag: 6.1, depth: 57, delay: 0 },
      { lat: 37.7, lon: 141.6, mag: 7.4, depth: 57, delay: 120 }
    ]
  },
  {
    n: '東北沖 2011（広域破壊の近似）',
    note: '震源域が岩手沖〜茨城沖の南北500km規模に広がったM9.0を、3つの震源に分けた近似の配置です（Mと時刻は目安）',
    q: [
      { lat: 38.1, lon: 142.86, mag: 9.0, depth: 24, delay: 0 },
      { lat: 39.3, lon: 143.1, mag: 8.0, depth: 20, delay: 50 },
      { lat: 36.3, lon: 141.4, mag: 8.0, depth: 30, delay: 110 }
    ]
  }
];
const QS_INT = {
  1: '震度1',
  2: '震度2',
  3: '震度3',
  4: '震度4',
  '5-': '震度5弱',
  '5+': '震度5強',
  '6-': '震度6弱',
  '6+': '震度6強',
  7: '震度7'
};
const QS_DEP = { '-30': '浅い(〜30km)', '30-100': '中間(30〜100km)', '100-': '深発(100km〜)' };
const QS_SORT = { time: '新しい順', old: '古い順', mag: 'Mが大きい順', int: '震度が大きい順', depth: '深い順' };
function qsParams() {
  const u = new URLSearchParams();
  if ($('qsFrom').value) u.set('from', $('qsFrom').value);
  if ($('qsTo').value) u.set('to', $('qsTo').value);
  if ($('qsInt').value) u.set('minint', $('qsInt').value);
  if ($('qsMag').value) u.set('minmag', $('qsMag').value);
  const dp = $('qsDep').value;
  if (dp) {
    const [lo, hi] = dp.split('-');
    if (lo) u.set('mindepth', lo);
    if (hi) u.set('maxdepth', hi);
  }
  const t = $('qsText').value.trim();
  if (t) u.set('q', t);
  u.set('sort', $('qsSort').value);
  return u;
}
function qsDirty(on) {
  $('qsGo').classList.toggle('dirty', on);
  if (on && !$('qsGo').disabled) $('qsMsg').textContent = '条件を変えました。「この条件で検索」を押してください';
}
async function qsSearch() {
  const my = ++qsSeq,
    msg = $('qsMsg'),
    box = $('qsList'),
    go = $('qsGo');
  if (qsAbort) qsAbort.abort();
  qsAbort = new AbortController();
  qsDirty(false);
  go.disabled = true;
  go.textContent = '検索中…';
  msg.textContent = '検索中…（古い期間や条件がゆるいと数十秒かかることがあります）';
  try {
    const u = qsParams(),
      sig = u.toString();
    if (sig !== qsSig) {
      qsSig = sig;
      qsLimit = 60;
    } // 条件が変わったら表示件数を戻す
    u.set('limit', qsLimit);
    const r = await fetch('/api/quake_search?' + u.toString(), { signal: qsAbort.signal });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const j = await r.json();
    if (my !== qsSeq) return; // 古い検索の結果は捨てる
    qsItems = j.items || [];
    box.innerHTML = '';
    let m = j.total + '件' + (j.total > qsItems.length ? '（' + qsItems.length + '件を表示）' : '');
    if (j.range && j.total) m += ' ／ ' + j.range;
    if (j.jmadb) m += ' ／ 出典: 気象庁 震度データベース等';
    if (j.usgs) m += ' ／ USGS（最大震度なし）を含む';
    if ($('qsSort').value !== 'time' && j.total > 0) m += ' ／ 並べ替えは取得できた範囲の中で行います';
    if (j.error) m += ' ／ ⚠ ' + j.error;
    msg.textContent = m;
    if (!qsItems.length)
      box.innerHTML =
        '<div class="hint">該当する地震がありません。期間を広げるか、震度・Mの条件をゆるめてください。' +
        (j.error ? '<br>取得エラーがあります。/api/search_diag で接続状況を確認できます。' : '') +
        '</div>';
    qsItems.forEach((it, i) => {
      const k = QS_CLS[it.maxi] || 0,
        row = document.createElement('button');
      row.className = 'qsItem';
      row.type = 'button';
      row.title = 'クリックで選択中の地震にセット';
      const tc = k === 2 || k === 3 ? '#111' : '#fff',
        bg = k ? clsColor(k) : '#3a4357';
      row.innerHTML =
        '<span class="qi" style="background:' +
        bg +
        ';color:' +
        tc +
        '">' +
        (it.maxi ? qsEsc(it.maxi) : '－') +
        '<small>震度</small></span>' +
        '<span class="qb"><b>' +
        qsEsc(it.place || '(震央地名なし)') +
        '</b><br>' +
        qsEsc(it.time) +
        ' ／ ' +
        (it.mag == null ? 'M不明' : 'M' + it.mag.toFixed(1)) +
        ' ／ 深さ' +
        (it.depth == null ? '不明' : Math.round(it.depth) + 'km') +
        '</span>' +
        '<span class="qa sec" role="button" data-add="1" title="新しい地震として追加">＋追加</span>';
      row.onclick = (ev) => {
        qsApply(i, ev.target.closest('[data-add]') ? 'add' : 'set');
      };
      box.appendChild(row);
    });
    if (j.total > qsItems.length && qsLimit < 500) {
      const more = document.createElement('button');
      more.type = 'button';
      more.className = 'sec';
      more.style.cssText = 'width:100%;margin-top:6px';
      more.textContent = 'さらに表示（+100件、最大500件）';
      more.onclick = () => {
        qsLimit = Math.min(qsLimit + 100, 500);
        qsSearch();
      };
      box.appendChild(more);
    }
  } catch (e) {
    if (e.name === 'AbortError') return;
    if (my === qsSeq) msg.textContent = '検索に失敗しました: ' + e.message;
  } finally {
    if (my === qsSeq) {
      go.disabled = false;
      go.textContent = '🔍 この条件で検索';
    }
  }
}
function qsApply(i, mode) {
  const it = qsItems[i];
  if (!it) return;
  if (mode === 'add') {
    if (QS.length >= MAX_TOTAL) {
      $('status').textContent = '地震は合計' + MAX_TOTAL + '件までです。不要な地震を削除してください';
      return;
    }
    QS.push(mkQ({ lat: it.lat, lon: it.lon, mag: 6.0, depth: 10, delay: 0 }));
    selQ = QS.length - 1;
  }
  const q = QS[selQ];
  q.lat = it.lat;
  q.lon = it.lon;
  q.from = null;
  const notes = [];
  if (it.mag != null) q.mag = it.mag;
  else notes.push('Mが不明のため' + (mode === 'add' ? '6.0' : '据え置き'));
  if (it.depth != null) q.depth = it.depth;
  else {
    q.depth = 10;
    notes.push('深さが不明のため10km');
  }
  renderQuakes();
  syncMarkers();
  map.panTo([q.lat, q.lon]); // 発生時刻（秒後）は据え置き
  Array.from($('qsList').children).forEach((c, k) => c.classList && c.classList.toggle('last', k === i));
  $('status').textContent =
    '「' +
    it.time +
    ' ' +
    (it.place || '') +
    '」を地震' +
    (selQ + 1) +
    'に' +
    (mode === 'add' ? '追加' : 'セット') +
    'しました' +
    (notes.length ? '（' + notes.join('、') + '）' : '');
  if ($('qsAutoRun').checked) $('run').click();
}
function qsSyncUI() {
  // 「いまの条件」タグと期間ボタンの状態を作り直す
  const f = $('qsFrom').value,
    t = $('qsTo').value,
    today = qsJst(0);
  document.querySelectorAll('#qsPeriod .qsChip').forEach((x) => {
    const d = parseInt(x.dataset.d, 10);
    x.classList.toggle('on', d === 0 ? !f && !t : t === today && f === qsJst(d - 1));
  });
  const tags = [];
  if (f || t)
    tags.push([
      '期間: ' + (f || '…') + '〜' + (t || '…'),
      () => {
        $('qsFrom').value = '';
        $('qsTo').value = '';
        $('qsYear').value = '';
      }
    ]);
  if ($('qsInt').value)
    tags.push([
      QS_INT[$('qsInt').value] + '以上',
      () => {
        $('qsInt').value = '';
      }
    ]);
  if ($('qsMag').value)
    tags.push([
      'M' + $('qsMag').value + '以上',
      () => {
        $('qsMag').value = '';
      }
    ]);
  if ($('qsDep').value)
    tags.push([
      '深さ: ' + QS_DEP[$('qsDep').value],
      () => {
        $('qsDep').value = '';
      }
    ]);
  const tx = $('qsText').value.trim();
  if (tx)
    tags.push([
      '地名: ' + tx,
      () => {
        $('qsText').value = '';
      }
    ]);
  if ($('qsSort').value !== 'time')
    tags.push([
      '並び: ' + QS_SORT[$('qsSort').value],
      () => {
        $('qsSort').value = 'time';
      }
    ]);
  const box = $('qsSum');
  box.innerHTML = '';
  if (!tags.length) {
    box.innerHTML = '<span class="none">条件なし（全期間・すべて・新しい順）</span>';
    return;
  }
  tags.forEach(([label, clr]) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'qsTag';
    b.textContent = label + ' ×';
    b.onclick = () => {
      clr();
      qsSyncUI();
      qsSearch();
    };
    box.appendChild(b);
  });
}
function qsSetDates(f, t) {
  $('qsFrom').value = f || '';
  $('qsTo').value = t || '';
  $('qsYear').value = '';
}
document.querySelectorAll('#qsPeriod .qsChip').forEach(
  (b) =>
    (b.onclick = () => {
      // 期間ボタン: 日付欄に反映して検索
      const d = parseInt(b.dataset.d, 10);
      if (d === 0) qsSetDates('', '');
      else qsSetDates(qsJst(d - 1), qsJst(0));
      qsSyncUI();
      qsSearch();
    })
);
$('qsFrom').max = $('qsTo').max = qsJst(0);
['qsFrom', 'qsTo'].forEach((id) =>
  $(id).addEventListener('change', () => {
    $('qsYear').value = '';
    qsSyncUI();
    qsDirty(true);
  })
);
$('qsYear').addEventListener('input', () => {
  // 年だけ入れたら、その年の1/1〜12/31
  const y = parseInt($('qsYear').value, 10);
  if (y >= 1919 && y <= 9999) {
    $('qsFrom').value = y + '-01-01';
    const e = y + '-12-31',
      td = qsJst(0);
    $('qsTo').value = e > td ? td : e;
    qsSyncUI();
    qsDirty(true);
  }
});
['qsInt', 'qsMag', 'qsDep', 'qsSort'].forEach((id) =>
  $(id).addEventListener('change', () => {
    qsSyncUI();
    qsDirty(true);
  })
);
$('qsText').addEventListener('input', () => {
  qsSyncUI();
  qsDirty(true);
});
$('qsText').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') {
    e.preventDefault();
    qsSearch();
  }
});
$('qsYear').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') {
    e.preventDefault();
    qsSearch();
  }
});
$('qsGo').onclick = () => qsSearch();
QS_FAMOUS.forEach(([label, f, t, c]) => {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'qsChip';
  b.textContent = label;
  b.onclick = () => {
    qsSetDates(f, t);
    $('qsInt').value = c.int || '';
    $('qsMag').value = c.mag || '';
    $('qsDep').value = '';
    $('qsText').value = '';
    $('qsSort').value = 'mag';
    qsSyncUI();
    qsSearch();
  };
  $('qsFamous').appendChild(b);
});
QS_MULTI.forEach((p) => {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'qsChip';
  b.textContent = p.n;
  b.onclick = () => {
    QS = p.q
      .slice(0, MAX_TOTAL)
      .map((x) => mkQ({ lat: x.lat, lon: x.lon, mag: x.mag, depth: x.depth, delay: x.delay }));
    selQ = 0;
    renderQuakes();
    syncMarkers();
    try {
      map.fitBounds(
        QS.map((x) => [x.lat, x.lon]),
        { maxZoom: 7, padding: [40, 40] }
      );
    } catch (e) {}
    $('status').textContent = '「' + p.n + '」を' + QS.length + '個の震源としてセットしました。' + p.note;
    if ($('qsAutoRun').checked) $('run').click();
  };
  $('qsMulti').appendChild(b);
});
$('qsReset').onclick = () => {
  qsSetDates('', '');
  $('qsInt').value = '';
  $('qsMag').value = '';
  $('qsDep').value = '';
  $('qsSort').value = 'time';
  $('qsText').value = '';
  qsSyncUI();
  qsSearch();
};
qsSetDates(qsJst(6), qsJst(0)); // 初期表示は直近1週間
qsSyncUI();
qsSearch();

$('toggle').onclick = () => $('panel').classList.toggle('open');
$('panelClose').onclick = () => $('panel').classList.remove('open');
$('rcToggle').onclick = () => {
  const h = document.body.classList.toggle('rcHide');
  $('rcToggle').textContent = h ? '情報 ▼' : '情報 ▲';
};
if (window.innerWidth <= 700) $('panel').classList.remove('open');
