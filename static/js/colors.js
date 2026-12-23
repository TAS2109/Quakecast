'use strict';

const $ = (id) => document.getElementById(id);

/* ---------- 色（Scratch版の震度階級色を基準に、連続グラデーション化） ---------- */
const CLASS_RGB = [
  [105, 105, 113],
  [44, 142, 176],
  [76, 208, 165],
  [246, 202, 81],
  [254, 153, 55],
  [228, 42, 24],
  [195, 26, 29],
  [165, 12, 107],
  [146, 11, 122],
  [95, 13, 161]
];
const CLASS_LABEL = ['0', '1', '2', '3', '4', '5弱', '5強', '6弱', '6強', '7'];
// 「地震情報」タブ（地図・一覧）用の色。気象庁ホームページの震度の配色（強震モニタの色は変えない）
const INFO_RGB = [
  [105, 105, 113], // 0
  [242, 242, 255], // 1
  [0, 170, 255], // 2
  [0, 65, 255], // 3
  [250, 230, 150], // 4
  [255, 230, 0], // 5弱
  [255, 153, 0], // 5強
  [255, 40, 0], // 6弱
  [165, 0, 33], // 6強
  [180, 0, 104] // 7
];
// 色覚の多様性に配慮した配色（赤と緑・赤とピンクに頼らず、明るさの順に黄→橙→赤→暗い紫と変える）。地震情報タブの「色覚配慮」で切り替える
const INFO_RGB_NORMAL = INFO_RGB.map((c) => c.slice());
const INFO_RGB_CB = [
  [105, 105, 113],
  [120, 190, 235],
  [70, 170, 175],
  [252, 232, 90],
  [250, 178, 50],
  [238, 120, 40],
  [196, 48, 58],
  [148, 34, 120],
  [98, 40, 150],
  [48, 24, 84]
];
function setInfoPalette(cb) {
  (cb ? INFO_RGB_CB : INFO_RGB_NORMAL).forEach((c, k) => (INFO_RGB[k] = c.slice()));
}
const infoColor = (k) => 'rgb(' + INFO_RGB[k].join(',') + ')';
// 背景色の明るさに合わせた文字色（明るい色の上は黒、暗い色の上は白）
const infoInk = (k) => {
  const c = INFO_RGB[k];
  return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2] > 125 ? '#111' : '#fff';
};
const NUM_LABEL = ['0', '1', '2', '3', '4', '5-', '5+', '6-', '6+', '7'];
const STOPS = [
  [-3.5, 10, 14, 36],
  [-3.0, 20, 30, 70],
  [-2.0, 24, 52, 120],
  [-1.0, 28, 86, 176],
  [0.0, 34, 124, 222],
  [0.5, 40, 168, 226],
  [1.0, 44, 190, 190],
  [2.0, 76, 208, 165],
  [3.0, 246, 202, 81],
  [4.0, 254, 153, 55],
  [4.75, 228, 42, 24],
  [5.25, 195, 26, 29],
  [5.75, 165, 12, 107],
  [6.25, 146, 11, 122],
  [6.75, 95, 13, 161],
  [7.5, 70, 10, 150]
];
const LUT_MIN = -3.5,
  LUT_STEP = 0.1,
  LUT_N = 111;
function colorAt(v) {
  if (v <= STOPS[0][0]) return STOPS[0].slice(1);
  for (let i = 1; i < STOPS.length; i++) {
    if (v <= STOPS[i][0]) {
      const a = STOPS[i - 1],
        b = STOPS[i],
        k = (v - a[0]) / (b[0] - a[0]);
      return [a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k, a[3] + (b[3] - a[3]) * k].map(Math.round);
    }
  }
  return STOPS[STOPS.length - 1].slice(1);
}
function shindoCls(x) {
  x = x + 1e-6;
  const th = [0.5, 1.5, 2.5, 3.5, 4.5, 5.0, 5.5, 6.0, 6.5];
  let k = 0;
  for (let i = 0; i < th.length; i++) if (x >= th[i]) k = i + 1;
  return k;
}
// 色テーブル: 0以上は震度階級ごとの固定色（10色）、0未満は従来どおり連続グラデーション
const LUT = [];
for (let k = 0; k < LUT_N; k++) {
  const v = Math.round((LUT_MIN + k * LUT_STEP) * 10) / 10;
  if (v >= 0) {
    const c = CLASS_RGB[shindoCls(v)];
    LUT.push('rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')');
  } else {
    const c = colorAt(v);
    LUT.push('rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')');
  }
}
// 値→色テーブル番号（切り捨て: 4.46 が 4.5=震度5弱の色にならないように）
function lutK(v) {
  let k = Math.floor((v - LUT_MIN) / LUT_STEP + 1e-4);
  return k < 0 ? 0 : k >= LUT_N ? LUT_N - 1 : k;
}
// 計測震度の表示（小数第2位以下切り捨て。6.46 を「6.5」と表示しない）
const fx1 = (v) => (Math.floor(v * 10 + 1e-4) / 10).toFixed(1);
function clsColor(k) {
  const c = CLASS_RGB[k];
  return 'rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')';
}

/* 凡例 */
(function () {
  const cv = $('lgc'),
    g = cv.getContext('2d'),
    w = cv.width;
  for (let x = 0; x < w; x++) {
    const v = -3 + (x / (w - 1)) * 10;
    g.fillStyle = LUT[Math.round((v - LUT_MIN) / LUT_STEP)];
    g.fillRect(x, 0, 1, cv.height);
  }
})();
