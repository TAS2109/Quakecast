'use strict';

/* ---------- 効果音・読み上げ ----------
   場面の構成は「リアルタイム地震ビューアー」(kotoho7様作)を参考にしているが、音は Web Audio で新規に合成したもの。
   読み上げはブラウザ標準の日本語音声。再生中(playing)に tcur が進んだ区間で発表された情報だけを鳴らす。 */
let aCtx = null,
  aMaster = null,
  aPrev = -0.001,
  aMaxCls = -1,
  aObs = new Map(),
  aBusyUntil = 0,
  aBusyPrio = 0,
  aVoice = null,
  aHintOn = false;
const aOn = () => $('sndOn').checked,
  aSp = () => $('spkOn').checked,
  aVol = () => {
    const v = parseFloat($('sndVol').value);
    return isFinite(v) ? v : 0;
  };
function aSave() {
  try {
    localStorage.setItem('kmAudio', JSON.stringify({ s: aOn(), k: aSp(), v: aVol() }));
  } catch (e) {}
}
try {
  const sv = JSON.parse(localStorage.getItem('kmAudio') || 'null');
  if (sv) {
    $('sndOn').checked = !!sv.s;
    $('spkOn').checked = !!sv.k;
    if (isFinite(sv.v)) $('sndVol').value = sv.v;
  }
} catch (e) {}
function aHint(on) {
  if (aHintOn === on) return;
  aHintOn = on;
  $('audioHint').style.display = on ? 'block' : 'none';
}
// ブラウザは「タップ/クリックの瞬間」でないと音を出せないため、操作のたびに有効化を試みる（スマホ対応）
function audioUnlock() {
  try {
    if (navigator.audioSession) navigator.audioSession.type = 'playback'; // iPhone: マナーモードでも効果音を鳴らす
    if (!aCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      aCtx = new AC();
      aMaster = aCtx.createGain();
      const cp = aCtx.createDynamicsCompressor();
      aMaster.connect(cp);
      cp.connect(aCtx.destination); // 重なっても音割れしにくくする
      aCtx.onstatechange = () => {
        if (aCtx.state === 'running') aHint(false);
      };
    }
    aMaster.gain.value = 1.4 * aVol();
    aPrimeSpeech();
    if (aCtx.state !== 'running') {
      const pr = aCtx.resume();
      if (pr && pr.then)
        pr.then(() => {
          if (aCtx.state === 'running') aHint(false);
        }).catch(() => {});
      const b = aCtx.createBuffer(1, 1, 22050),
        s = aCtx.createBufferSource();
      s.buffer = b;
      s.connect(aCtx.destination);
      s.start(0); // iOS用: 無音を鳴らして出力を開始
    }
  } catch (e) {}
}
['pointerdown', 'pointerup', 'touchstart', 'touchend', 'click', 'keydown'].forEach((ev) =>
  document.addEventListener(ev, audioUnlock, { passive: true })
);
$('audioHint').addEventListener('click', audioUnlock);
$('sndVol').addEventListener('input', () => {
  if (aMaster) aMaster.gain.value = 1.4 * aVol();
  aSave();
});
$('sndOn').addEventListener('change', aSave);
$('spkOn').addEventListener('change', () => {
  aSave();
  if (!aSp()) {
    if (window.speechSynthesis) window.speechSynthesis.cancel();
  } else audioUnlock();
});
// 起動時に音声のON/OFFを選ばせる（選択はブラウザに保存し、次回からは聞かない）
(function () {
  let asked = false;
  try {
    asked = localStorage.getItem('kmAudioAsked') === '1';
  } catch (e) {}
  const dlg = $('audioAsk');
  if (asked) {
    dlg.style.display = 'none';
    return;
  }
  $('sndOn').checked = false;
  $('spkOn').checked = false; // 選ぶまでは音声なし
  const pick = (on) => {
    $('sndOn').checked = on;
    $('spkOn').checked = on;
    dlg.style.display = 'none';
    try {
      localStorage.setItem('kmAudioAsked', '1');
    } catch (e) {}
    aSave();
    audioUnlock();
  };
  $('askOn').onclick = () => pick(true);
  $('askOff').onclick = () => pick(false);
})();
function aTone(f0, t0, d, type, vol, f1) {
  const o = aCtx.createOscillator(),
    g = aCtx.createGain(),
    t = aCtx.currentTime + t0;
  o.type = type || 'sine';
  o.frequency.setValueAtTime(f0, t);
  if (f1) o.frequency.linearRampToValueAtTime(f1, t + d);
  g.gain.setValueAtTime(0.0001, t);
  g.gain.exponentialRampToValueAtTime(vol, t + 0.012);
  g.gain.exponentialRampToValueAtTime(0.0001, t + d);
  o.connect(g);
  g.connect(aMaster);
  o.start(t);
  o.stop(t + d + 0.03);
}
function aBell(f, t0, d, vol) {
  aTone(f, t0, d, 'sine', vol);
  aTone(f * 2.76, t0, d * 0.5, 'sine', vol * 0.35);
  aTone(f * 5.4, t0, d * 0.25, 'sine', vol * 0.15);
}
// 各効果音は鳴らす長さ[秒]を返す
// 少しずらした2本ののこぎり波を重ねて「うなり」を出し、緊迫感のある硬い音にする
function aHarsh(f, t0, d, vol, f1) {
  aTone(f, t0, d, 'sawtooth', vol, f1);
  aTone(f * 1.013, t0, d, 'sawtooth', vol, f1 ? f1 * 1.013 : 0);
}
const SFX = {
  // 緊急地震速報（予報）: 高い2音を素早く3回
  eewFcst() {
    for (let k = 0; k < 3; k++) {
      aHarsh(1397, k * 0.34, 0.1, 0.13);
      aHarsh(1047, k * 0.34 + 0.13, 0.1, 0.13);
    }
    return 1.1;
  },
  // 緊急地震速報（警報）: 不協和な2音の高速連打＋低音の脈動を4セット
  eewWarn() {
    for (let k = 0; k < 4; k++) {
      const b = k * 0.9;
      for (let j = 0; j < 5; j++) aHarsh(j % 2 ? 1245 : 1760, b + j * 0.1, 0.085, 0.15);
      aTone(98, b, 0.7, 'sawtooth', 0.2, 87);
    }
    return 3.6;
  },
  // 予想震度の更新: 短い3連
  eewUpd() {
    for (let k = 0; k < 3; k++) aHarsh(2093, k * 0.09, 0.06, 0.12);
    return 0.35;
  },
  // 震度速報・地震情報: 低めの短調の下降音＋重い打音
  infoNew() {
    aHarsh(784, 0, 0.22, 0.13);
    aHarsh(622, 0.24, 0.22, 0.13);
    aHarsh(523, 0.48, 0.5, 0.13);
    aTone(65, 0, 0.6, 'sine', 0.35, 45);
    return 1.1;
  },
  infoUpd() {
    aHarsh(622, 0, 0.16, 0.12);
    aHarsh(784, 0.18, 0.3, 0.12);
    aTone(65, 0, 0.4, 'sine', 0.3, 45);
    return 0.6;
  },
  // 最大震度の更新: 震度が大きいほど、速く・多く・高く（5弱以上は低音付き）
  newInt(c) {
    const n = Math.min(2 + c, 8),
      gap = c >= 5 ? 0.075 : 0.1,
      base = 440 * Math.pow(2, Math.min(c, 9) / 8);
    for (let k = 0; k < n; k++) aHarsh(base * (k % 2 ? 1.26 : 1), k * gap, gap * 0.8, c >= 5 ? 0.15 : 0.11);
    if (c >= 5) aTone(90, 0, n * gap, 'sawtooth', 0.2, 70);
    return n * gap + 0.1;
  },
  // 津波情報（予報）: 低いゴング
  tsuInfo() {
    aBell(330, 0, 1.4, 0.35);
    aBell(247, 0.6, 1.6, 0.35);
    return 2.0;
  },
  // 津波注意報: 緊張感のある2音サイレン
  tsuAdv() {
    for (let k = 0; k < 3; k++) {
      aHarsh(740, k * 0.8, 0.38, 0.14);
      aHarsh(554, k * 0.8 + 0.4, 0.38, 0.14);
    }
    return 2.4;
  },
  // 津波警報: 速い上下サイレン
  tsuWarn() {
    for (let k = 0; k < 5; k++) {
      aHarsh(500, k * 0.7, 0.35, 0.15, 1000);
      aHarsh(1000, k * 0.7 + 0.35, 0.35, 0.15, 500);
    }
    aTone(82, 0, 3.5, 'sawtooth', 0.2);
    return 3.5;
  },
  // 大津波警報: さらに速い高音サイレン＋重低音
  tsuMajor() {
    for (let k = 0; k < 10; k++) {
      aHarsh(600, k * 0.4, 0.2, 0.15, 1500);
      aHarsh(1500, k * 0.4 + 0.2, 0.2, 0.15, 600);
    }
    aTone(65, 0, 4, 'square', 0.2, 55);
    return 4.0;
  },
  // 津波観測: 重い鐘を2回
  tsuObs() {
    aBell(392, 0, 1.4, 0.4);
    aBell(311, 0.5, 1.6, 0.4);
    aTone(65, 0, 0.8, 'sine', 0.3, 50);
    return 2.0;
  },
  tsuClear() {
    aBell(659, 0, 1.2, 0.35);
    aBell(523, 0.5, 1.2, 0.35);
    aBell(392, 1.0, 1.8, 0.35);
    return 2.8;
  }, // 津波警報等の解除・切替（発表時とは別の音）
  cancel() {
    aHarsh(523, 0, 0.25, 0.11);
    aHarsh(415, 0.28, 0.25, 0.11);
    aHarsh(330, 0.56, 0.45, 0.11);
    return 1.0;
  }
};
function audioPlay(name, prio, arg) {
  if (!aOn() || !SFX[name]) return;
  if (!aCtx) audioUnlock();
  if (!aCtx) return;
  if (aCtx.state !== 'running') {
    try {
      aCtx.resume();
    } catch (e) {}
    aHint(true);
    return;
  } // 音を出せない間は溜めずに捨て、タップを促す
  const now = aCtx.currentTime;
  if (now < aBusyUntil && prio < aBusyPrio) return; // もっと重要な音が鳴っている間は鳴らさない
  aBusyPrio = prio;
  aBusyUntil = now + SFX[name](arg);
}
// 読み上げ。keep=true は話している最中でも順番待ちにする。長い文は「。」で区切って順に話す（途中で切れるのを防ぐ）
// 読み上げの読み間違い対策: 読みを間違えやすい語を、ひらがなに置き換えてから読み上げる（長い語から順に置換）
const YOMI = [
  ['奄美群島', 'あまみぐんとう'],
  ['北海道', 'ほっかいどう'],
  ['東北', 'とうほく'],
  ['関東', 'かんとう'],
  ['北陸', 'ほくりく'],
  ['甲信', 'こうしん'],
  ['東海', 'とうかい'],
  ['近畿', 'きんき'],
  ['中国', 'ちゅうごく'],
  ['四国', 'しこく'],
  ['九州', 'きゅうしゅう'],
  ['沖縄', 'おきなわ'],
  ['大津波警報', 'おおつなみけいほう'],
  ['三八上北', 'さんぱちかみきた'],
  ['九十九里', 'くじゅうくり'],
  ['外房', 'そとぼう'],
  ['内房', 'うちぼう'],
  ['東京都23区', 'とうきょうとにじゅうさんく'],
  ['23区', 'にじゅうさんく'],
  ['石狩', 'いしかり'],
  ['空知', 'そらち'],
  ['後志', 'しりべし'],
  ['胆振', 'いぶり'],
  ['日高', 'ひだか'],
  ['渡島', 'おしま'],
  ['檜山', 'ひやま'],
  ['上川', 'かみかわ'],
  ['留萌', 'るもい'],
  ['宗谷', 'そうや'],
  ['網走', 'あばしり'],
  ['十勝', 'とかち'],
  ['釧路', 'くしろ'],
  ['根室', 'ねむろ'],
  ['内浦湾', 'うちうらわん'],
  ['噴火湾', 'ふんかわん'],
  ['色丹島', 'しこたんとう'],
  ['択捉島', 'えとろふとう'],
  ['国後島', 'くなしりとう'],
  ['津軽', 'つがる'],
  ['下北', 'しもきた'],
  ['庄内', 'しょうない'],
  ['村山', 'むらやま'],
  ['最上', 'もがみ'],
  ['置賜', 'おきたま'],
  ['浜通り', 'はまどおり'],
  ['中通り', 'なかどおり'],
  ['会津', 'あいづ'],
  ['三陸', 'さんりく'],
  ['陸奥湾', 'むつわん'],
  ['房総', 'ぼうそう'],
  ['茨城', 'いばらき'],
  ['栃木', 'とちぎ'],
  ['群馬', 'ぐんま'],
  ['埼玉', 'さいたま'],
  ['神奈川', 'かながわ'],
  ['多摩', 'たま'],
  ['富士五湖', 'ふじごこ'],
  ['三浦半島', 'みうらはんとう'],
  ['相模湾', 'さがみわん'],
  ['伊豆諸島', 'いずしょとう'],
  ['伊豆', 'いず'],
  ['小笠原', 'おがさわら'],
  ['駿河湾', 'するがわん'],
  ['遠州灘', 'えんしゅうなだ'],
  ['上越', 'じょうえつ'],
  ['中越', 'ちゅうえつ'],
  ['下越', 'かえつ'],
  ['佐渡', 'さど'],
  ['能登', 'のと'],
  ['加賀', 'かが'],
  ['嶺北', 'れいほく'],
  ['嶺南', 'れいなん'],
  ['飛騨', 'ひだ'],
  ['美濃', 'みの'],
  ['伊勢', 'いせ'],
  ['三河', 'みかわ'],
  ['若狭', 'わかさ'],
  ['淡路島', 'あわじしま'],
  ['丹後', 'たんご'],
  ['但馬', 'たじま'],
  ['和歌山', 'わかやま'],
  ['兵庫', 'ひょうご'],
  ['熊野灘', 'くまのなだ'],
  ['紀伊', 'きい'],
  ['鳥取', 'とっとり'],
  ['島根', 'しまね'],
  ['隠岐', 'おき'],
  ['出雲', 'いずも'],
  ['石見', 'いわみ'],
  ['瀬戸内', 'せとうち'],
  ['愛媛', 'えひめ'],
  ['東予', 'とうよ'],
  ['中予', 'ちゅうよ'],
  ['南予', 'なんよ'],
  ['宇和海', 'うわかい'],
  ['豊後水道', 'ぶんごすいどう'],
  ['豊後', 'ぶんご'],
  ['土佐湾', 'とさわん'],
  ['伊予灘', 'いよなだ'],
  ['安芸灘', 'あきなだ'],
  ['周防灘', 'すおうなだ'],
  ['響灘', 'ひびきなだ'],
  ['筑豊', 'ちくほう'],
  ['筑後', 'ちくご'],
  ['北九州', 'きたきゅうしゅう'],
  ['有明', 'ありあけ'],
  ['島原半島', 'しまばらはんとう'],
  ['壱岐', 'いき'],
  ['対馬', 'つしま'],
  ['五島', 'ごとう'],
  ['阿蘇', 'あそ'],
  ['球磨', 'くま'],
  ['天草灘', 'あまくさなだ'],
  ['天草', 'あまくさ'],
  ['芦北', 'あしきた'],
  ['日向灘', 'ひゅうがなだ'],
  ['薩摩', 'さつま'],
  ['大隅', 'おおすみ'],
  ['十島村', 'としまむら'],
  ['甑島', 'こしきしま'],
  ['種子島', 'たねがしま'],
  ['屋久島', 'やくしま'],
  ['奄美', 'あまみ'],
  ['錦江湾', 'きんこうわん'],
  ['久米島', 'くめじま'],
  ['大東島', 'だいとうじま'],
  ['宮古島', 'みやこじま'],
  ['石垣島', 'いしがきじま'],
  ['与那国島', 'よなぐにじま'],
  ['西表島', 'いりおもてじま'],
  ['八重山', 'やえやま'],
  ['本島', 'ほんとう'],
  ['北東部', 'ほくとうぶ'],
  ['北西部', 'ほくせいぶ'],
  ['南東部', 'なんとうぶ'],
  ['南西部', 'なんせいぶ'],
  ['北中部', 'ほくちゅうぶ'],
  ['中北部', 'ちゅうほくぶ'],
  ['中南部', 'ちゅうなんぶ'],
  ['中東部', 'ちゅうとうぶ'],
  ['中西部', 'ちゅうせいぶ'],
  ['北部', 'ほくぶ'],
  ['南部', 'なんぶ'],
  ['東部', 'とうぶ'],
  ['西部', 'せいぶ'],
  ['中部', 'ちゅうぶ'],
  ['山沿い', 'やまぞい'],
  ['平野部', 'へいやぶ'],
  ['沿岸', 'えんがん'],
  ['内陸', 'ないりく'],
  ['近海', 'きんかい']
].sort((a, b) => b[0].length - a[0].length);
function aYomi(t) {
  let s = String(t);
  for (const p of YOMI) if (s.indexOf(p[0]) >= 0) s = s.split(p[0]).join(p[1]);
  return s;
}
const aUtt = [];
let aSpeakAt = 0,
  aPrimed = false; // aUtt: 話している途中でブラウザに破棄されないよう参照を保持する
function aPrimeSpeech() {
  // iPhone等: 最初の操作の中で一度だけ無音の読み上げを行い、以後の自動読み上げを許可させる
  if (aPrimed || !aSp() || !window.speechSynthesis) return;
  aPrimed = true;
  try {
    const u = new SpeechSynthesisUtterance(' ');
    u.volume = 0;
    u.lang = 'ja-JP';
    window.speechSynthesis.speak(u);
  } catch (e) {}
}
// 読み上げ。keep=true は話している最中でも順番待ちにする。長い文は「。」で区切って順に話す（途中で切れるのを防ぐ）
function audioSpeak(text, prio, keep) {
  if (!aSp() || !window.speechSynthesis || !text) return;
  try {
    const ss = window.speechSynthesis;
    let busy = ss.speaking || ss.pending;
    if (busy && Date.now() - aSpeakAt > 180000) {
      ss.cancel();
      aUtt.length = 0;
      busy = false;
    } // 固まったときの復帰
    if (!aVoice) aVoice = (ss.getVoices() || []).find((v) => /^ja/i.test(v.lang)) || null;
    const parts = [];
    let cur = '';
    aYomi(text)
      .split('。')
      .forEach((s) => {
        if (!s) return;
        s += '。';
        if (cur && (cur + s).length > 90) {
          parts.push(cur);
          cur = '';
        }
        cur += s;
      });
    if (cur) parts.push(cur);
    const go = () => {
      try {
        ss.resume();
      } catch (e) {}
      parts.forEach((t) => {
        const u = new SpeechSynthesisUtterance(t);
        u.lang = 'ja-JP';
        u.rate = 1.05;
        u.volume = Math.min(1, aVol() * 1.2);
        if (aVoice) u.voice = aVoice;
        u.onend = u.onerror = () => {
          const i = aUtt.indexOf(u);
          if (i >= 0) aUtt.splice(i, 1);
        };
        aUtt.push(u);
        ss.speak(u);
      });
      aSpeakAt = Date.now();
    };
    if (prio >= 90) {
      ss.cancel();
      aUtt.length = 0;
      setTimeout(go, 80);
    } // cancel 直後の speak は無視されることがあるため少し待つ
    else if (busy && !keep) return;
    else go();
  } catch (e) {}
}
// 最大震度が上がったとき、その震度を観測した観測点を数秒間、光が広がるように強調する
function aFx(t, c) {
  if (!sim || !CUMI || CUMI.length !== sim.nf) return;
  let f = Math.round(Math.min(t, sim.tSeis) / sim.dt);
  if (f < 0) f = 0;
  if (f > sim.nf - 1) f = sim.nf - 1;
  const arr = muOn() && CUMI2 && CUMI2.length === sim.nf ? CUMI2 : CUMI,
    i = arr[f];
  if (i >= 0) {
    FX.push({ i: i, c: c, t0: performance.now() });
    if (FX.length > 8) FX.shift();
  }
}
function aMaxClsAt(t) {
  if (!sim || !CUMV || CUMV.length !== sim.nf) return -1;
  let f = Math.round(Math.min(t, sim.tSeis) / sim.dt);
  if (f < 0) f = 0;
  if (f > sim.nf - 1) f = sim.nf - 1;
  const m = (muOn() && CUMV2 && CUMV2.length === sim.nf ? CUMV2 : CUMV)[f] * 0.1;
  return m < 0.5 ? 0 : shindoCls(m);
}
function aMxCls(r) {
  if (r.mx && r.mx[0] > 0) return r.mx[0];
  let m = 0;
  (r.areas || []).forEach((a) => {
    if (a[1] > m) m = a[1];
  });
  return m;
}
const SPK_CLS = ['0', '1', '2', '3', '4', 'ごじゃく', 'ごきょう', 'ろくじゃく', 'ろっきょう', '7']; // 震度の読み（5弱=ごじゃく など）
const aSh = (c) => (SPK_CLS[c] !== undefined ? SPK_CLS[c] : String(c));
function aClockTxt(t) {
  const d = new Date(simClock0 + t * 1000);
  return d.getHours() + '時' + d.getMinutes() + '分';
}
function aList(a, cap) {
  return a.length > cap ? a.slice(0, cap).join('、') + 'ほか' : a.join('、');
}
function aMainMem(r) {
  const ms = r.mem;
  return ms && ms.length ? ms.reduce((p, q) => (q.mag > p.mag ? q : p)) : null;
}
function aQkWord(mc) {
  return mc >= 5 ? '強い地震' : mc === 4 ? 'やや強い地震' : '地震';
} // 最大震度4=やや強い／5弱以上=強い
function aMagTxt(m) {
  return m.gst ? '8以上の巨大地震' : m.mag.toFixed(1) + (m.ge ? '程度以上' : '');
}
function aDepTxt(m) {
  return m.depth < 1 ? 'ごく浅く' : '約' + Math.round(m.depth) + 'キロ';
}
function aTsuTxt1(r) {
  return r.tsu != null && TSU_TXT[r.tsu] ? TSU_TXT[r.tsu].replace('。', '。') : '';
}
// 震度別の地域（震度の大きい順）。minc 以上の階級を最大 maxLines 階級まで読む
function aAreaLines(r, minc, maxLines, cap, lead) {
  const by = {};
  (r.areas || []).forEach((a) => {
    (by[a[1]] = by[a[1]] || []).push(a[0]);
  });
  const cs = Object.keys(by)
    .map(Number)
    .filter((c) => c >= minc)
    .sort((p, q) => q - p)
    .slice(0, maxLines);
  return cs.map((c) => '震度' + aSh(c) + '、' + aList(by[c], cap) + '。').join('');
}
// 「何時何分ごろ、○○を震源とする最大震度○の地震が発生しました。地震の規模を示すマグニチュードは○、△△、△△で最大震度○を観測しました。」
function aQuakeTxt(r, t0) {
  const m = aMainMem(r),
    mc = aMxCls(r),
    ar = r.areas || [];
  let top = 0;
  ar.forEach((a) => {
    if (a[1] > top) top = a[1];
  });
  const names = ar.filter((a) => a[1] === top).map((a) => a[0]);
  let s =
    aClockTxt(m ? m.delay : t0) +
    'ごろ、' +
    (m ? m.epi + 'を震源とする' : '') +
    (mc > 0 ? '最大震度' + aSh(mc) + 'の' : '') +
    '地震が発生しました。';
  if (m)
    s +=
      '地震の規模を示すマグニチュードは' +
      aMagTxt(m) +
      (names.length ? '、' + aList(names, 8) + 'で最大震度' + aSh(top) + 'を観測しました。' : 'です。');
  return s;
}
const INFO_SPK = {
  miu: (r) =>
    '未入電だった観測点の震度を更新します。' +
    (r.rec || [])
      .slice(0, 3)
      .map((e) => e[0] + 'で震度' + aSh(e[1]))
      .join('、') +
    '。',
  sokuho: (r, t0) =>
    '震度速報。' + aClockTxt(t0) + 'ごろ、' + aQkWord(aMxCls(r)) + 'がありました。' + aAreaLines(r, 3, 3, 8),
  gensen: (r, t0) => {
    const m = aMainMem(r);
    return (
      '震源に関する情報。' +
      aClockTxt(m ? m.delay : t0) +
      'ごろ、' +
      (m ? m.epi + 'を震源とする' : '') +
      aQkWord(aMxCls(r)) +
      'がありました。' +
      (m ? '震源の深さは' + aDepTxt(m) + '、マグニチュードは' + aMagTxt(m) + 'です。' : '') +
      aTsuTxt1(r)
    );
  },
  gs: (r, t0) => '震源・震度に関する情報。' + aQuakeTxt(r, t0) + aTsuTxt1(r),
  kakuchi: (r, t0) => {
    const a = aQuakeTxt(r, t0);
    const o = aAreaLines(r, 3, 3, 6).replace(/^震度[^、]*、[^。]*。/, '');
    return '各地の震度に関する情報。' + a + (o ? 'このほか、' + o : '');
  },
  genkou: (r, t0) => {
    const m = aMainMem(r);
    return (
      '顕著な地震の震源要素更新のお知らせ。' +
      (m
        ? m.epi + 'を震源とする地震の、震源の深さは' + aDepTxt(m) + '、マグニチュードは' + aMagTxt(m) + 'です。'
        : '') +
      aTsuTxt1(r)
    );
  }
};
const aHl = (h) => String(h).replace(/m/g, 'メートル');
// 津波: 大津波警報・津波警報の地域は全て、予想される高さごとにまとめて読む（注意報のみのときは地域名を読む）
function aTsuTxt(st, top) {
  let out = '';
  [4, 3].forEach((lv) => {
    const by = new Map();
    st.list
      .filter((e) => e.lv === lv)
      .forEach((e) => {
        const h = String(e.hl);
        if (!by.has(h)) by.set(h, []);
        by.get(h).push(sim.tsuAreas[e.i][0]);
      });
    if (!by.size) return;
    out += TSU_LV[lv] + 'の地域です。';
    by.forEach((names, h) => {
      out += '予想される津波の高さは、' + aHl(h) + '、' + names.join('、') + '。';
    });
  });
  if (top === 2) {
    const n = st.list.filter((e) => e.lv === 2).map((e) => sim.tsuAreas[e.i][0]);
    if (n.length) out += '津波注意報の地域は、' + aList(n, 8) + '。';
  }
  return out;
}
const aTsuLv = (m) => (m >= 5 ? 1 : 0) + (m >= 3 ? 1 : 0) + (m >= 1 ? 1 : 0) + (m > 0 ? 1 : 0);
// (t0,t1] の間に起きた「鳴らす出来事」を集める（p が大きいほど重要）
// 警報の対象地域を、読み上げ用の地方名（東北・関東・北陸・甲信…）にまとめる。予想震度の大きい地方から順に並べる
const EEW_SPK_ORD = [
  '北海道',
  '東北',
  '関東',
  '伊豆諸島',
  '小笠原',
  '北陸',
  '甲信',
  '東海',
  '近畿',
  '中国',
  '四国',
  '九州',
  '奄美群島',
  '沖縄'
];
function eewRegionsTxt(areas) {
  const best = {};
  (areas || []).forEach((a) => {
    const g = a.region;
    if (!g || EEW_SPK_ORD.indexOf(g) < 0) return;
    if (!(g in best) || a.cls > best[g]) best[g] = a.cls;
  });
  const ks = Object.keys(best).sort((p, q) => best[q] - best[p] || EEW_SPK_ORD.indexOf(p) - EEW_SPK_ORD.indexOf(q));
  return ks.join('、');
}
function audioCollect(t0, t1) {
  const ev = [];
  if (!sim) return ev;
  // 緊急地震速報（初報／警報への格上げ／予想最大震度の更新）
  sim.quakes.forEach((qk) => {
    const e = qk.eew;
    if (!e) return;
    let lvm = 0,
      cls = -1,
      spC = -9,
      spM = -9,
      spT = -1e9; // sp*: 最後に読み上げた予想最大震度・M・時刻
    const cut = infoCutT(qk); // 地震情報が出たあとのEEWは読み上げない
    e.reports.forEach((r, k) => {
      const inW = r.t > t0 && r.t <= t1 && r.t < cut;
      const epi = r.epiName || '震源付近';
      if (r.lv >= 2 && lvm < 2) {
        if (inW)
          ev.push({
            s: 'eewWarn',
            p: 90,
            k: true,
            x:
              '緊急地震速報。' +
              epi +
              'で地震。' +
              (eewRegionsTxt(r.areas) ? eewRegionsTxt(r.areas) + 'では' : '') +
              '強い揺れに警戒してください。'
          });
        spC = r.maxCls;
        spM = r.mag;
        spT = r.t;
      } else if (k === 0) {
        if (inW) ev.push({ s: 'eewFcst', p: 70, k: true, x: '緊急地震速報。' + epi + 'で地震。' });
        spC = r.maxCls;
        spM = r.mag;
        spT = r.t;
      } else if (r.maxCls !== spC || Math.abs(r.mag - spM) >= 0.3 || r.t - spT >= 10) {
        // 予想最大震度が変わった／予想Mが0.3以上変わった／10秒以上読み上げていない → 現在の推定を読み上げる
        if (inW)
          ev.push({
            s: 'eewUpd',
            p: 50,
            x:
              (r.maxCls >= 1 ? '推定最大震度' + aSh(r.maxCls) + (r.plumOnly ? '。' : '、') : '') +
              (r.plumOnly ? '' : 'マグニチュード' + r.mag.toFixed(1) + '。')
          });
        spC = r.maxCls;
        spM = r.mag;
        spT = r.t;
      }
      if (r.lv > lvm) lvm = r.lv;
      if (r.maxCls > cls) cls = r.maxCls;
    });
  });
  // 震度速報・地震情報
  if (sim.info)
    sim.info.groups.forEach((g) =>
      g.releases.forEach((r) => {
        if (r.t > t0 && r.t <= t1) {
          const f = INFO_SPK[r.k];
          ev.push({
            s: r.upd ? 'infoUpd' : 'infoNew',
            p: r.k === 'sokuho' ? 80 : 60,
            k: true,
            x: (r.upd ? '情報を更新します。' : '') + (f ? f(r, g.t0) : '')
          });
        }
      })
    );
  // 津波警報・注意報・解除・観測
  const tq = sim.quakes.filter((q) => q.tsu && q.tsu.reports.length);
  if (tq.length) {
    const st = tsuState(t1);
    let top = 0;
    st.list.forEach((e) => {
      if (e.lv > top) top = e.lv;
    });
    tsuTimeline().forEach((r) => {
      {
        if (r.t <= t0 || r.t > t1) return;
        if (r.kind === 'none')
          ev.push({ s: 'cancel', p: 45, k: true, x: String(r.text || '').replace(/<[^>]*>/g, '') });
        else if (r.kind === 'mag') ev.push({ s: 'tsuInfo', p: 40, k: true, x: String(r.text || '') });
        else if (r.kind === 'cancel' || r.kind === 'switch')
          ev.push({ s: 'tsuClear', p: 45, k: true, x: String(r.text || '').replace(/<[^>]*>/g, '') }); // 解除・切替は警報発表時とは別の音で、文面どおりに読む
        else if (top > 0) {
          const issue = r.kind === 'issue';
          ev.push({
            s: ['', 'tsuInfo', 'tsuAdv', 'tsuWarn', 'tsuMajor'][top],
            p: [0, 40, 85, 95, 100][top],
            k: true,
            x: (issue ? TSU_MSG[top] : TSU_LV[top] + 'の内容が更新されました。') + aTsuTxt(st, top)
          });
        } else ev.push({ s: 'tsuInfo', p: 40, k: true, x: String(r.text || '').replace(/<[^>]*>/g, '') });
      }
    }); // 発表中に起きた小さな地震の津波情報は、tsuTimeline で除かれているので読み上げない
    const nobs = [];
    let lvUp = false; // 観測が更新された予報区を集めて、1回の読み上げにまとめる（階級が上がったときだけ効果音）
    st.obs.forEach((o, a) => {
      const prev = aObs.get(a) || 0;
      if (o.mx > prev + 1e-6) {
        nobs.push({ nm: (sim.tsuAreas[a] || ['沿岸'])[0], mx: o.mx, cur: o.cur });
        if (aTsuLv(o.mx) > aTsuLv(prev)) lvUp = true;
        aObs.set(a, o.mx);
      }
    });
    if (nobs.length) {
      nobs.sort((p, q) => q.mx - p.mx);
      const top4 = nobs.slice(0, 4);
      ev.push({
        s: lvUp ? 'tsuObs' : '',
        p: lvUp ? 55 : 35,
        x:
          '津波観測に関する情報。' +
          top4
            .map(
              (e) =>
                e.nm +
                'で第' +
                (e.cur ? e.cur[2] : 1) +
                '波、' +
                (e.cur && e.cur[3] < 0 ? '引き' : '押し') +
                '、' +
                e.mx.toFixed(1) +
                'メートル'
            )
            .join('、') +
          (nobs.length > top4.length ? '、ほか' + (nobs.length - top4.length) + 'か所。' : '。')
      });
    }
  }
  // 観測された最大震度が上がった
  {
    const c = aMaxClsAt(t1);
    if (c > aMaxCls) {
      if (c >= 1) {
        ev.push({ s: 'newInt', a: c, p: 65 });
        aFx(t1, c);
      }
      aMaxCls = c;
    }
  }
  return ev;
}
function audioResync(t) {
  // シーク・巻き戻し・一時停止中: 鳴らさずに「発表済み」の状態だけ合わせる
  aPrev = t;
  aMaxCls = aMaxClsAt(t);
  aObs = new Map();
  if (sim && sim.quakes.some((q) => q.tsu && q.tsu.reports.length))
    tsuState(t).obs.forEach((o, a) => {
      aObs.set(a, o.mx);
    });
}
function aSilence() {
  // 読み上げ中・順番待ちの音声をすべて止める
  aUtt.length = 0;
  try {
    if (window.speechSynthesis) {
      window.speechSynthesis.cancel();
    }
  } catch (e) {}
}
function audioReset() {
  FX.length = 0;
  aPrev = -0.001;
  aMaxCls = -1;
  aObs = new Map();
  aBusyUntil = 0;
  aBusyPrio = 0;
  if (window.speechSynthesis) window.speechSynthesis.cancel();
}
function audioStep(ts) {
  if (!sim) {
    aPrev = -0.001;
    aMaxCls = -1;
    aObs = new Map();
    aHint(false);
    return;
  }
  if (!aOn()) aHint(false);
  const t1 = tcur;
  if (!playing || t1 < aPrev - 1e-6 || ts - seekStamp < 800) {
    audioResync(t1);
    return;
  }
  if (t1 <= aPrev) return;
  const ev = audioCollect(aPrev, t1);
  aPrev = t1;
  if (!ev.length) return;
  ev.sort((p, q) => q.p - p.p);
  audioPlay(ev[0].s, ev[0].p, ev[0].a);
  const sp = ev.find((e) => e.x);
  if (sp) audioSpeak(sp.x, sp.p, sp.k);
}
$('sndTest').onclick = () => {
  audioUnlock();
  audioPlay('infoNew', 100);
  audioSpeak('音声のテストです。震度速報。最大震度ごじゃくを観測しました。', 100);
};

/* 津波の警報・注意報が出ない地震（弱い地震など）は、地震動の後に「次の情報発表まで何も起きない時間」が長く続く
   （震度速報→震源情報→各地の震度…、最後は約2時間後の計測震度の情報）。発表の間は自動で飛ばし、発表の直前・直後は選んだ速度で進める。 */
function evTimes() {
  const a = [];
  if (sim.info) sim.info.groups.forEach((g) => g.releases.forEach((r) => a.push(r.t)));
  sim.quakes.forEach((q) => {
    if (q.tsu) q.tsu.reports.forEach((r) => a.push(r.t));
  });
  return a.sort((p, q) => p - q);
}
function idleSkipSpeed(base, selSp) {
  if (sim.hasTsuWarn === undefined)
    sim.hasTsuWarn = sim.quakes.some((q) => q.tsu && q.tsu.reports.some((r) => r.kind !== 'none'));
  if (sim.hasTsuWarn) return base; // 津波の警報等がある地震は、従来どおり津波フェーズの速度
  const ev = evTimes();
  let nx = Infinity,
    pv = -Infinity;
  for (const e of ev) {
    if (e > tcur) {
      nx = e;
      break;
    }
    pv = e;
  }
  if (tcur - pv <= 15) return selSp; // 発表の直後は等倍（内容を読める）
  if (!isFinite(nx)) return Math.max(selSp, 10, base); // もう発表は無い: 終了まで、地震後の速度（自動では×30）で急ぐ
  const gap = nx - tcur;
  if (gap <= 20) return selSp; // 次の発表が近い: 等倍
  return Math.max(selSp, (gap - 10) / 3); // 発表の約10秒前に着くよう、約3秒で飛ばす
}
function tick(ts) {
  if (sim && playing) {
    const d = Math.min((ts - lastTs) / 1000, 0.5); // 0.1秒で頭打ちだと10fps未満の端末で時間が実時間より遅れ、波の進みが遅く見える
    const inTsu = tcur >= sim.tSeis; // 地震動の計算範囲を過ぎたら津波フェーズの速度で進める
    const lim = limT(); // EEWの演算が確定している時刻（これ以降は再生できない）
    const spV = $('speed').value,
      isAuto = spV === 'auto';
    const selSp = isAuto ? 1 : parseFloat(spV); // 自動: 地震動のあいだは等倍
    let speed = selSp;
    const done = !sim.pend && lim >= sim.tEnd - 0.01;
    if (isAuto && inTsu) {
      // 自動: 地震のあと300秒は×1、それ以降は×30
      if (tcur >= sim.tSeis + 300) {
        speed = 30;
        speed = idleSkipSpeed(speed, selSp);
      } // 津波の警報等が無い地震: 次の発表までの「何も起きない時間」は飛ばし、発表の前後は等倍で進める
    }
    if (waitFlag) {
      // 演算待ちで止まっている間は、先読みが少し貯まる（または演算完了）まで再開しない。
      // 1フレームごとに止まったり進んだりを繰り返さず、まとめて待ってから滑らかに再生する。
      if (done || lim - tcur >= Math.max(3, 2 * speed)) {
        waitFlag = false;
        if (!sim.quakes.every((x) => x.eewDone)) $('status').textContent = '再生中（EEW演算中）';
      }
    }
    if (!waitFlag) {
      tcur += d * speed;
      if (tcur > lim) {
        tcur = lim;
        if (!done) {
          waitFlag = true;
          $('status').textContent = 'EEW演算待ち…（先読みを確保中）';
        }
      }
    }
    if (!sim.pend && tcur >= sim.tEnd) {
      tcur = sim.tEnd;
      playing = false;
      $('play').textContent = '►';
    }
    $('seek').value = tToS(tcur);
    $('tlabel').textContent = fmtT(tcur);
  }
  lastTs = ts;
  // 再生中・地図の移動やズーム中・設定やスライダーの操作直後・時刻が動いたときだけ毎フレーム描く。
  // それ以外（一時停止中や待機中）は描画を約4〜6fpsに間引く（以前は何も変わらなくても毎フレーム全観測点を描き直していた）
  const mp = map.latLngToContainerPoint([0, 0]),
    mk = mp.x + ',' + mp.y + ',' + map.getZoom();
  if (
    playing ||
    FX.length ||
    viewDirty ||
    uiDirty ||
    tcur !== lastDrawT ||
    mk !== lastMapKey ||
    ts - lastDrawTs >= (sim ? 250 : 160)
  ) {
    draw(ts);
    lastDrawTs = ts;
    lastDrawT = tcur;
    lastMapKey = mk;
    uiDirty = false;
  }
  updateInfo(ts);
  tsuWatch(ts);
  tsuTabUpdate(ts, false);
  audioStep(ts);
  requestAnimationFrame(tick);
}
let lastDrawTs = 0,
  lastDrawT = -1,
  lastMapKey = '',
  uiDirty = true;
['input', 'change', 'click', 'keyup', 'pointerup'].forEach((e) =>
  document.addEventListener(
    e,
    () => {
      uiDirty = true;
    },
    true
  )
);
requestAnimationFrame(tick);

$('play').onclick = () => {
  if (!sim) return;
  if (tcur >= sim.tEnd - 0.01) tcur = 0;
  playing = !playing;
  $('play').textContent = playing ? '❚❚' : '►';
  if (!playing) aSilence(); // 停止したら読み上げも止める
};
$('restart').onclick = () => {
  if (!sim) return;
  aSilence();
  tcur = 0;
  $('seek').value = 0;
  $('tlabel').textContent = '0.0 s';
};
$('seek').addEventListener('input', () => {
  if (!sim) return;
  tcur = Math.min(sToT(parseInt($('seek').value)), limT());
  $('seek').value = tToS(tcur);
  $('tlabel').textContent = fmtT(tcur);
});
