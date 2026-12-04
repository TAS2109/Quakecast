'use strict';

$('run').onclick = async () => {
  const body = {
    quakes: allQuakes(),
    gz: typeof DecompressionStream !== 'undefined',
    mode: appMode,
    stream: STREAM_FRAMES
  };
  if (!QS.every((q) => [q.lat, q.lon, q.mag, q.depth, q.delay].every(isFinite))) {
    $('status').textContent = '入力値を確認してください';
    return;
  }
  {
    const lm = limitMsg(QS);
    if (lm) {
      $('status').textContent = lm;
      return;
    }
  }
  if (runCtl) runCtl.abort();
  if (liveCtl) liveCtl.abort();
  autoLayer.clearLayers();
  const ctl = (runCtl = new AbortController());
  $('run').disabled = $('runFab').disabled = true;
  $('runFab').textContent = '計算中…';
  $('status').textContent = '計算中…';
  playing = false;
  waitFlag = false;
  const handle = async (m) => {
    if (ctl !== runCtl) return;
    const k = m.k,
      v = m.v;
    if (k === 'fatal') {
      $('status').textContent = v;
      return;
    }
    if (k === 'base') {
      // 震度フレーム到着 → すぐ再生開始
      const bin = atob(v.q);
      let u = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
      if (v.gz)
        u = new Uint8Array(
          await new Response(new Blob([u]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer()
        );
      Q = new Int8Array(u.buffer, u.byteOffset, u.length);
      cumBuild(v, false);
      muInfoPatch(v);
      PEAK = null;
      peakF = -1;
      v.quakes.forEach((q) => {
        q.eew = { reports: [] };
        q.eewUpto = 0;
        q.eewDone = false;
      });
      $('appModeHint').style.display = 'none';
      // 地震動の計算範囲(tSeis)の後ろに、津波・地震情報の発表が終わるまで時間軸を延長する
      extendEnd(v, v.tEnd);
      infoCnt = 0;
      infoSig = '';
      infoPrev = null;
      infoUnread = 0;
      imFitted = false;
      imState = null;
      drawInfoMap();
      tsuSig = '';
      tsuFitted = false;
      lastTsu = -1e9;
      if (tmLayer) tmLayer.clearLayers();
      renderBadge();
      simClock0 = clkOrigin !== null && !sim ? clkOrigin : clkOrigin !== null ? clkNowMs() - tcur * 1000 : Date.now();
      sim = v;
      tcur = 0;
      audioReset();
      buildEewCards(body.quakes.length);
      if (STREAM_FRAMES) pendUpdate(v, body.quakes);
      v.bq = body.quakes.slice();
      $('seek').disabled = false;
      $('seek').max = v.tsuExt ? 2000 : Math.round(v.tEnd * 10);
      $('seek').value = 0;
      $('tlabel').textContent = '0.0 s';
      showResult(v);
      $('status').textContent = v.mode === 'sim' ? '再生中' : '再生中（EEW演算中）';
      playing = true;
      $('play').textContent = '❚❚';
      $('run').disabled = $('runFab').disabled = false;
      $('runFab').classList.remove('idle');
      $('runFab').textContent = '↻ もう一度実行';
      if (window.innerWidth <= 700) $('panel').classList.remove('open');
    } else if (!sim) {
      return;
    } else if (k === 'add') {
      await addQuake(m, body.quakes);
    } else {
      simMsg(m);
    }
  };
  try {
    const r = await fetch('/api/simulate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: ctl.signal
    });
    if (!r.ok) {
      let msg = 'エラーが発生しました';
      try {
        msg = (await r.json()).error || msg;
      } catch (_) {}
      $('status').textContent = msg;
      return;
    }
    const rd = r.body.getReader(),
      dec = new TextDecoder();
    let buf = '';
    for (;;) {
      const { value, done } = await rd.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let k;
      while ((k = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, k);
        buf = buf.slice(k + 1);
        if (line.trim()) await handle(JSON.parse(line));
      }
    }
    if (buf.trim()) await handle(JSON.parse(buf));
  } catch (e) {
    if (e.name !== 'AbortError') $('status').textContent = '通信エラー: ' + e;
  } finally {
    if (ctl === runCtl) {
      $('run').disabled = $('runFab').disabled = false;
      if ($('runFab').textContent === '計算中…')
        $('runFab').textContent = sim ? '↻ もう一度実行' : '► シミュレーション実行';
    }
  }
};
