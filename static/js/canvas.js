'use strict';

/* ---------- キャンバス ---------- */
const cv = document.createElement('canvas');
cv.style.cssText = 'position:absolute;top:0;left:0;z-index:450;pointer-events:none';
map.getContainer().appendChild(cv);
const ctx = cv.getContext('2d');
function resizeCanvas() {
  const dpr = window.devicePixelRatio || 1,
    s = map.getSize();
  cv.width = s.x * dpr;
  cv.height = s.y * dpr;
  cv.style.width = s.x + 'px';
  cv.style.height = s.y + 'px';
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  viewDirty = true;
}
map.on('resize', resizeCanvas);
map.on('move zoomend viewreset', () => {
  viewDirty = true;
});
resizeCanvas();

function updatePoints() {
  SC = 256 * Math.pow(2, map.getZoom());
  const p0 = map.latLngToContainerPoint([0, 0]);
  OX = p0.x - 0.5 * SC;
  OY = p0.y - 0.5 * SC;
  if (WX)
    for (let i = 0; i < N; i++) {
      PX[i] = OX + WX[i] * SC;
      PY[i] = OY + WY[i] * SC;
    } // 以前は観測点ごとに latLngToContainerPoint を呼んでいた（毎フレーム数千回）
  viewDirty = false;
}
function circlePts(lat0, lon0, rkm, n) {
  const R = 6371.0,
    d = rkm / R,
    la = (lat0 * Math.PI) / 180,
    lo = (lon0 * Math.PI) / 180,
    pts = [];
  for (let i = 0; i <= n; i++) {
    const th = (i / n) * 2 * Math.PI;
    const lat = Math.asin(Math.sin(la) * Math.cos(d) + Math.cos(la) * Math.sin(d) * Math.cos(th));
    const lon = lo + Math.atan2(Math.sin(th) * Math.sin(d) * Math.cos(la), Math.cos(d) - Math.sin(la) * Math.sin(lat));
    const sn = Math.sin(lat);
    pts.push({
      x: OX + (((lon * 180) / Math.PI + 180) / 360) * SC,
      y: OY + (0.5 - Math.log((1 + sn) / (1 - sn)) / (4 * Math.PI)) * SC
    });
  }
  return pts;
}
function drawCircle(lat, lon, rkm, style, width) {
  if (!(rkm > 0.5)) return;
  const pts = circlePts(lat, lon, rkm, 180);
  ctx.beginPath();
  ctx.moveTo(pts[0].x, pts[0].y);
  for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i].x, pts[i].y);
  ctx.strokeStyle = style;
  ctx.lineWidth = width;
  ctx.stroke();
}
function drawCircleAt(lat, lon, rkm, style, width, dash) {
  if (!(rkm > 0.5)) return;
  const pts = circlePts(lat, lon, rkm, 180);
  ctx.beginPath();
  ctx.moveTo(pts[0].x, pts[0].y);
  for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i].x, pts[i].y);
  ctx.setLineDash(dash || []);
  ctx.strokeStyle = style;
  ctx.lineWidth = width;
  ctx.stroke();
  ctx.setLineDash([]);
}
function frac(x) {
  return x - Math.floor(x);
}
