'use strict';

/* ---------- 観測点 ---------- */
let N = 0,
  SLON = null,
  SLAT = null,
  WX = null,
  WY = null,
  OX = 0,
  OY = 0,
  SC = 256,
  PX = null,
  PY = null,
  VALS = null,
  viewDirty = true,
  AREA = null,
  ANAMES = {},
  AM = null,
  SEA = null,
  SEAIDX = [];
fetch('/api/stations')
  .then((r) => r.json())
  .then((j) => {
    SLON = Float32Array.from(j.lon);
    SLAT = Float32Array.from(j.lat);
    N = SLON.length;
    AREA = Int32Array.from(j.area);
    ANAMES = j.anames;
    SEA = Uint8Array.from(j.sea || new Array(N).fill(0));
    SEAIDX = [];
    for (let i = 0; i < N; i++) if (SEA[i]) SEAIDX.push(i);
    let mx = 0;
    for (const a of AREA) if (a > mx) mx = a;
    AM = new Float32Array(mx + 1);
    WX = new Float32Array(N);
    WY = new Float32Array(N); // 正規化メルカトル座標(0..1)。再投影を足し算と掛け算だけで行うため最初に1回だけ計算
    for (let i = 0; i < N; i++) {
      const sn = Math.sin((SLAT[i] * Math.PI) / 180);
      WX[i] = (SLON[i] + 180) / 360;
      WY[i] = 0.5 - Math.log((1 + sn) / (1 - sn)) / (4 * Math.PI);
    }
    PX = new Float32Array(N);
    PY = new Float32Array(N);
    VALS = new Float32Array(N).fill(-3.1);
    viewDirty = true;
    loadGeo();
    loadTsuGeo();
  });
