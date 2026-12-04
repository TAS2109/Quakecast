'use strict';

/* ---------- 地図 ---------- */
const map = L.map('map', {
  zoomSnap: 0.25,
  minZoom: 3,
  maxZoom: 11,
  worldCopyJump: false,
  zoomAnimation: false,
  markerZoomAnimation: false,
  fadeAnimation: false
}).setView([36.3, 137.6], 5.5);
const ESRI = 'https://server.arcgisonline.com/ArcGIS/rest/services/';
const esri = (path, attr, maxNative) =>
  L.tileLayer(ESRI + path + '/MapServer/tile/{z}/{y}/{x}', {
    attribution: attr,
    maxNativeZoom: maxNative || 16,
    maxZoom: 19
  });
const ATTR_BASE = 'Tiles © Esri — Esri, DeLorme, NAVTEQ, USGS, METI, Esri Japan and the GIS User Community';
const ATTR_IMG = 'Tiles © Esri — Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community';
const dark = L.layerGroup([
  esri('Canvas/World_Dark_Gray_Base', ATTR_BASE),
  esri('Canvas/World_Dark_Gray_Reference', '')
]);
const light = L.layerGroup([
  esri('Canvas/World_Light_Gray_Base', ATTR_BASE),
  esri('Canvas/World_Light_Gray_Reference', '')
]);
const imagery = L.layerGroup([
  esri('World_Imagery', ATTR_IMG, 19),
  esri('Reference/World_Boundaries_and_Places', '', 16)
]);
dark.addTo(map);
L.control
  .layers({ 'ダーク（Esri）': dark, 'ライト（Esri）': light, '衛星写真（Esri）': imagery }, null, {
    position: 'topright'
  })
  .addTo(map);
