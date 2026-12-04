'use strict';

/* ---------- 再生中の地震の追加（ステートレス）----------
   再生中に、いまの時刻の少し先に地震を足す（本震も余震も区別しない）。地震リストを送り直し、have=すでにある件数 を付けると、
   サーバーは既存の地震を足すだけ（控えから使い回す）で、新しい分だけを送ってくる。再生は、その地震の発生時刻の手前で待つ。 */
let liveCtl = null,
  liveBusy = false;
const autoLayer = L.layerGroup().addTo(map); // 自動余震の震央の印（リストに足した地震は syncMarkers が描く）
const liveInflight = (v) => v.bq.length > v.quakes.length; // サーバーから届くのを待っている地震があるか
// 地震 nqs（配列）を、再生中の sim に足す。地震リスト全体＋have を送り、新しい分だけを受け取る
// opt.save=true: 地震リスト（QS）にも足す（次回の実行にも含まれる） / opt.auto=true: 自動余震（リストには足さない）
async function liveInject(nqs, opt) {
  const v = sim;
  if (!v || !v.bq || !nqs.length || liveInflight(v) || liveBusy) return false;
  liveBusy = true;
  const n0 = v.bq.length;
  const objs = opt.save ? nqs.map((nq) => mkQ(nq, nq.from, nq.col)) : null;
  if (objs)
    nqs.forEach((nq, k) => {
      nq.uid = objs[k].uid;
      nq.col = objs[k].col;
    });
  const bq = v.bq.concat(nqs);
  v.bq = bq;
  if (objs) {
    QS.push(...objs);
    renderQuakes();
    syncMarkers();
  } else
    nqs.forEach((nq) => {
      L.circleMarker([nq.lat, nq.lon], {
        radius: 4,
        color: QCOL[(nq.col || 0) % QCOL.length],
        weight: 1,
        fillOpacity: 0.5,
        interactive: false
      }).addTo(autoLayer);
    });
  pendUpdate(v, bq);
  buildEewCards(bq.length, true);
  const ctl = (liveCtl = new AbortController());
  if (!opt.auto) $('status').textContent = opt.msg || '地震を計算中…';
  const undo = (msg) => {
    if (sim !== v) return;
    v.bq = v.bq.slice(0, n0);
    if (objs) {
      const cur = QS[selQ];
      QS = QS.filter((q) => !objs.includes(q));
      const k = QS.indexOf(cur);
      selQ = k >= 0 ? k : Math.max(0, QS.length - 1);
      renderQuakes();
      syncMarkers();
    }
    pendUpdate(v, v.bq);
    $('status').textContent = msg;
  };
  try {
    const r = await fetch('/api/simulate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      signal: ctl.signal,
      body: JSON.stringify({
        quakes: bq,
        gz: typeof DecompressionStream !== 'undefined',
        mode: v.mode === 'sim' ? 'sim' : 'monitor',
        stream: true,
        have: n0
      })
    });
    if (!r.ok) {
      let msg = '地震の追加に失敗しました';
      try {
        msg = (await r.json()).error || msg;
      } catch (_) {}
      undo(msg);
      return false;
    }
    const rd = r.body.getReader(),
      dec = new TextDecoder();
    let buf = '';
    const one = async (line) => {
      if (sim !== v) return;
      const m = JSON.parse(line);
      if (m.k === 'fatal') undo(m.v);
      else if (m.k === 'add') await addQuake(m, bq);
      else simMsg(m);
    };
    for (;;) {
      const { value, done } = await rd.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let k;
      while ((k = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, k);
        buf = buf.slice(k + 1);
        if (line.trim()) await one(line);
      }
    }
    if (buf.trim()) await one(buf);
    if (!opt.auto && sim === v && v.bq === bq)
      $('status').textContent = opt.done || '地震を' + nqs.length + '件追加しました';
    return true;
  } catch (e) {
    if (e.name !== 'AbortError') undo('通信エラー: ' + e);
    return false;
  } finally {
    liveBusy = false;
  }
}
/* 「＋地震」: 再生中は、いまの時刻の少し先（3秒後）に追加。再生前は、地震リストに足す（発生は0秒後） */
async function quickAdd(lat, lon) {
  const mag = clampN(aftNum('qlM', 5), 0, 15),
    dep = clampN(aftNum('qlD', 10), 0, 699);
  lat = r3(clampN(lat, -10, 70));
  lon = r3(clampN(lon, 90, 180));
  const v = sim;
  if (v && v.bq && STREAM_FRAMES) {
    if (liveInflight(v) || liveBusy) {
      $('status').textContent = '直前の追加を計算中です。少し待ってください';
      return;
    }
    if (Math.ceil(tcur) + 3 > MAX_DELAY) {
      $('status').textContent =
        '地震を足せる時刻は、開始から' +
        MAX_DELAY +
        '秒（' +
        Math.round(MAX_DELAY / 60) +
        '分）までです。それより後の時間は、強震モニタが動き続けるだけです';
      return;
    }
    const delay = Math.ceil(tcur) + 3,
      nq = { lat: lat, lon: lon, mag: mag, depth: dep, delay: delay };
    const lm = limitMsg(v.bq.concat([nq]));
    if (lm) {
      $('status').textContent = lm;
      return;
    }
    await liveInject([nq], {
      save: true,
      msg: '地震を計算中…（M' + mag.toFixed(1) + '・発生 ' + delay + ' 秒後）',
      done: '地震を追加しました（M' + mag.toFixed(1) + '・発生 ' + delay + ' 秒後）'
    });
  } else {
    const nq = mkQ({ lat: lat, lon: lon, mag: mag, depth: dep, delay: 0 }),
      lm = limitMsg(QS.concat([nq]));
    if (lm) {
      $('status').textContent = lm;
      return;
    }
    QS.push(nq);
    selQ = QS.length - 1;
    renderQuakes();
    syncMarkers();
    $('status').textContent =
      '地震を追加しました（M' + mag.toFixed(1) + '・発生0秒後。「発生（秒後）」で時間差を付けられます）';
  }
}
function setLiveArm(on) {
  liveArm = on;
  $('qLive').style.display = on ? 'block' : 'none';
  $('qLiveBar').classList.toggle('on', on);
  if (on) $('status').textContent = '地図をタップすると、その場所に地震を追加します（下のMと深さで）';
}
$('qLiveBar').onclick = () => setLiveArm(!liveArm);
$('qlClose').onclick = () => setLiveArm(false);
$('qlCenter').onclick = () => {
  const c = map.getCenter();
  quickAdd(c.lat, c.lng);
};
