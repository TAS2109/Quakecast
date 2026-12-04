"""K-NET / KiK-net の強震波形ASCII（加速度）の読み込み。

1ファイル = 1観測点・1成分（.NS .EW .UD または .NS2 .EW2 .UD2）。ヘッダー例:

    Origin Time       2011/03/11 14:46:00
    Lat.              38.100
    Long.             142.860
    Depth. (km)       24
    Mag.              9.0
    Station Code      MYG004
    Station Lat.      38.0
    Station Long.     141.0
    Record Time       2011/03/11 14:46:18
    Sampling Freq(Hz) 100Hz
    Duration Time(s)  300
    Dir.              N-S
    Scale Factor      2000(gal)/7176165
    ...
    Memo.
    （以降、整数カウントが1行8個）

加速度[gal] = (カウント - 平均) × 分子/分母。
"""

import re
from datetime import datetime

import numpy as np

_KEYS = [
    ("origin_time", r"Origin Time"),
    ("lat", r"Lat\."),
    ("lon", r"Long\."),
    ("depth", r"Depth\.\s*\(km\)"),
    ("mag", r"Mag\."),
    ("station", r"Station Code"),
    ("st_lat", r"Station Lat\."),
    ("st_lon", r"Station Long\."),
    ("record_time", r"Record Time"),
    ("fs", r"Sampling Freq\(Hz\)"),
    ("dir", r"Dir\."),
    ("scale", r"Scale Factor"),
]
_KEY_RE = [(k, re.compile(r"^\s*" + p + r"\s*(.*?)\s*$", re.I)) for k, p in _KEYS]
_SCALE_RE = re.compile(r"([\d.eE+-]+)\s*\(gal\)\s*/\s*([\d.eE+-]+)", re.I)

MAX_SAMPLES = 120_000  # 1成分の上限（100Hzで20分）
MIN_SECONDS = 20.0


class KnetError(ValueError):
    pass


def _time(s):
    for fmt in ("%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s.strip(), fmt)
        except ValueError:
            pass
    raise KnetError(f"時刻を読めません: {s!r}")


def _float(s, name):
    m = re.search(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", s or "")
    if not m:
        raise KnetError(f"{name} を読めません: {s!r}")
    return float(m.group(0))


def normalize_dir(d):
    """'N-S' 'NS' 'NS1' 'NS2' → ('NS', '' / '1' / '2')。上下・東西も同様"""
    s = re.sub(r"[^A-Za-z0-9]", "", d or "").upper()
    m = re.match(r"^(NS|EW|UD)(\d?)$", s)
    if not m:
        raise KnetError(f"成分(Dir.)を判別できません: {d!r}")
    return m.group(1), m.group(2)


def parse_knet(text):
    """ASCII全文 → 1成分の dict。読めなければ KnetError"""
    lines = text.splitlines()
    hdr = {}
    data_from = None
    for i, ln in enumerate(lines):
        if re.match(r"^\s*Memo\.", ln, re.I):
            data_from = i + 1
            break
        for key, rx in _KEY_RE:
            m = rx.match(ln)
            if m and key not in hdr:
                hdr[key] = m.group(1)
                break
    if data_from is None:
        raise KnetError("ヘッダー（Memo.行）が見つかりません。K-NET/KiK-netのASCIIではない可能性があります")
    need = ["origin_time", "lat", "lon", "depth", "mag", "station", "st_lat", "st_lon", "record_time", "fs", "dir", "scale"]
    miss = [k for k in need if k not in hdr]
    if miss:
        raise KnetError("ヘッダー項目が足りません: " + ", ".join(miss))

    sm = _SCALE_RE.search(hdr["scale"])
    if not sm:
        raise KnetError(f"Scale Factor を読めません: {hdr['scale']!r}")
    scale = float(sm.group(1)) / float(sm.group(2))

    body = " ".join(lines[data_from:]).split()
    if not body:
        raise KnetError("波形データがありません")
    try:
        raw = np.array(body, dtype=np.float64)
    except ValueError:
        raise KnetError("波形データに数値以外が含まれています") from None
    if raw.size > MAX_SAMPLES:
        raise KnetError(f"サンプル数が多すぎます（{raw.size} > {MAX_SAMPLES}）")

    fs = _float(hdr["fs"], "Sampling Freq")
    if not 10.0 <= fs <= 1000.0:
        raise KnetError(f"サンプリング周波数が範囲外です: {fs}")
    if raw.size / fs < MIN_SECONDS:
        raise KnetError(f"記録が短すぎます（{raw.size / fs:.1f}秒 < {MIN_SECONDS:.0f}秒）")

    comp, suffix = normalize_dir(hdr["dir"])
    rec = {
        "station": hdr["station"].strip().upper(),
        "comp": comp,
        "suffix": suffix,
        "fs": fs,
        "origin_time": _time(hdr["origin_time"]),
        "record_time": _time(hdr["record_time"]),
        "lat": _float(hdr["lat"], "Lat."),
        "lon": _float(hdr["lon"], "Long."),
        "depth": _float(hdr["depth"], "Depth."),
        "mag": _float(hdr["mag"], "Mag."),
        "st_lat": _float(hdr["st_lat"], "Station Lat."),
        "st_lon": _float(hdr["st_lon"], "Station Long."),
        "acc": (raw - raw.mean()) * scale,  # gal
    }
    if not (-90 <= rec["lat"] <= 90 and -180 <= rec["lon"] <= 180 and -90 <= rec["st_lat"] <= 90 and -180 <= rec["st_lon"] <= 180):
        raise KnetError("緯度経度が範囲外です")
    if not (-2.0 <= rec["mag"] <= 10.0 and -5.0 <= rec["depth"] <= 800.0):
        raise KnetError("マグニチュードまたは深さが範囲外です")
    if not np.all(np.isfinite(rec["acc"])):
        raise KnetError("波形に欠損値があります")
    return rec


def group_components(recs):
    """成分ごとの dict のリスト → (3成分そろった組のリスト, 余った成分の説明のリスト)。

    組 = {"NS": rec, "EW": rec, "UD": rec}。KiK-net で地中(1)と地表(2)がそろう場合は地表(2)を採る。
    """
    buckets = {}
    for r in recs:
        buckets.setdefault((r["station"], r["record_time"], r["suffix"]), {})[r["comp"]] = r
    by_event = {}
    for (st, rt, suf), comps in buckets.items():
        by_event.setdefault((st, rt), {})[suf] = comps
    sets, leftovers = [], []
    for (st, rt), sufs in by_event.items():
        pick = None
        for suf in ("2", "", "1"):  # 地表を優先
            c = sufs.get(suf)
            if c and len(c) == 3:
                pick = (suf, c)
                break
        if pick is None:
            have = sorted({k for c in sufs.values() for k in c})
            leftovers.append(f"{st} {rt:%Y/%m/%d %H:%M:%S}: 3成分そろいません（あるのは {','.join(have)}）")
            continue
        suf, comps = pick
        ns, ew, ud = comps["NS"], comps["EW"], comps["UD"]
        n = {a["acc"].size for a in (ns, ew, ud)}
        if len(n) != 1 or len({ns["fs"], ew["fs"], ud["fs"]}) != 1:
            leftovers.append(f"{st} {rt:%Y/%m/%d %H:%M:%S}: 成分ごとにサンプル数や周波数が違います")
            continue
        sets.append({"NS": ns, "EW": ew, "UD": ud, "borehole": suf == "1"})
    return sets, leftovers
