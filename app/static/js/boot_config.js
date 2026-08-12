// per-device 開機設定：原本在 index.html 的 #app-config，現在改由 /api/v1/fx 帶回來。
//
// 移出 HTML 的理由：HTML 要能進 Service Worker 快取（開 App 不必等網路），就不能帶
// 「這台裝置有沒有被核准」這種狀態——快取之後，新核准的裝置會拿到沒有暗號雜湊的舊
// HTML，打暗號完全沒反應，而且沒有任何錯誤訊息。順帶好處：HTML 原始碼裡不再出現暗號
// 雜湊（原本已核准的裝置在前 6 秒內檢視原始碼就看得到）。
export function applyBootConfig(cfg, boot) {
  const b = boot || {};
  cfg.seedMode = b.seed_mode || false;
  cfg.secretHash = b.secret_hash || null;
  cfg.accountantSecretHash = b.accountant_secret_hash || null;
  cfg.identity = b.identity || null;
  cfg.e2e = b.e2e || false;
  cfg.reportUrl = b.report_url || null;
  return cfg;   // 就地填入：其他模組已經拿著 cfg 的參照
}
