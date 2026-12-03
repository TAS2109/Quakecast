# Quakecast

## 目的
**地震の高精度な再現**と、**高精度な緊急地震速報（EEW）の開発**。

- 再現: 震源（位置・M・深さ・発生時刻）から、各観測点の震度・P波/S波の到達・津波・地震情報の発表までを、実際の地震になるべく近い形で再現する。
- EEW: 再現した「観測された揺れ」から、震源・規模・予想震度を逐次推定し、気象庁の実際のEEWに近い精度・速さで発表できるようにする。
- 気象庁の実際のEEWとの差は `tools/eval_eew.py` と `data/eew_reference.json` で数値評価し、変更のたびに改善・悪化を確かめる。

## 使い方
```
pip install -r requirements.txt
python app.py                      # 開発サーバー（http://localhost:5000）
gunicorn app:app                   # 本番（render.yaml 参照）
python tools/eval_eew.py           # EEW精度評価（--help で全オプション）
```
環境変数（上限値）は `quakecast/config.py` を参照（`QC_MAX_QUAKES` など）。

## 構成
```
app.py               起動用の入口（Flask アプリを作るだけ）
quakecast/           計算エンジンと Web API
  config.py            パスと上限値（環境変数 QC_*）
  geo.py               距離・方位などの地理計算
  network/             観測点・区域・震央地名・警報の地域表記
  physics/             震源モデル・走時・震度の計算
  eew/                 緊急地震速報（震源/規模の推定、PLUM法、報の生成、複数地震の扱い）
  simulation/          地震1件の計算・地震情報・複数地震の重ね合わせ
  tsunami.py           津波
  aftershock.py        余震列の生成
  catalog/             実際の地震の検索（気象庁・P2P地震情報・USGS）
  web/                 Flask の各 API（Blueprint）
templates/index.html 画面の骨組み
static/css, static/js 画面のスタイルとスクリプト（js は index.html の読み込み順に依存）
data/                観測点・区域・走時表・較正値（deep_params / station_terms）・EEW基準データ
tools/eval_eew.py    EEW精度評価ツール
```
