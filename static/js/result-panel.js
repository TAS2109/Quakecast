'use strict';

function showResult(j) {
  $('result').style.display = 'block';
  const mq = j.quakes.filter((q) => !q.aft),
    aq = j.quakes.filter((q) => q.aft),
    many = j.quakes.length > 1;
  $('srcinfo').style.whiteSpace = 'pre-line';
  $('srcinfo').textContent =
    mq
      .map(
        (q, i) =>
          (mq.length > 1 ? '地震' + (i + 1) + '：' : '') +
          '震源タイプ: ' +
          q.src.type +
          (q.src.name ? '（' + q.src.name + '）' : '') +
          (q.src.L > 0 ? ' ／ 想定断層長 約' + q.src.L + 'km（断層の広がりを考慮して震度を計算）' : '')
      )
      .join('\n') +
    (aq.length ? '\n余震 ' + aq.length + '件（最大M' + Math.max(...aq.map((q) => q.mag)).toFixed(1) + '）' : '');
  $('areasH').textContent = many
    ? '最終的な区域別最大震度（全地震の最大値・上位）'
    : '最終的な区域別最大震度（シミュレーション結果・上位）';
  const t = $('areas');
  t.innerHTML = '';
  if (!j.areas.length) {
    t.innerHTML = '<tr><td>震度1以上の区域はありません</td></tr>';
    return;
  }
  j.areas.forEach((a) => {
    const tr = document.createElement('tr');
    tr.innerHTML =
      '<td>' +
      a.name +
      '</td><td class="num">' +
      fx1(a.v) +
      '</td><td class="num"><span class="chip" style="background:' +
      clsColor(a.cls) +
      '">' +
      a.label +
      '</span></td>';
    t.appendChild(tr);
  });
}
