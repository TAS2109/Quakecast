"""Quakecast: 地震の高精度な再現と、高精度な緊急地震速報（EEW）の開発のためのシミュレーター。

network/     観測点・区域・震央地名など、観測網まわりのデータ
physics/     震源モデル・走時・震度の計算
eew/         緊急地震速報（震源・規模の推定、PLUM法、報の生成）
simulation/  地震1件ぶんの揺れの計算と、複数地震の重ね合わせ、地震情報
tsunami.py   津波警報・注意報・津波情報
aftershock.py 余震列の生成
catalog/     実際に起きた地震の検索（気象庁・P2P地震情報・USGS）
web/         Flask の API と画面
"""
