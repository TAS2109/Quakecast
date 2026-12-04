'use strict';

/* ---------- 表示モード（強震モニタ／地震の再現のみ） ---------- */
let appMode = 'monitor';
try {
  if (localStorage.getItem('appMode') === 'sim') appMode = 'sim';
} catch (_) {}
function applyMode() {
  $('appMode').value = appMode;
  document.body.classList.toggle('modeSim', appMode === 'sim');
  if (appMode === 'sim' && (curTab === 'info' || curTab === 'tsu')) showTab('mon', false);
}
$('appMode').addEventListener('change', () => {
  appMode = $('appMode').value === 'sim' ? 'sim' : 'monitor';
  try {
    localStorage.setItem('appMode', appMode);
  } catch (_) {}
  applyMode();
  $('appModeHint').style.display = sim && sim.mode !== appMode ? 'block' : 'none';
});
applyMode();
