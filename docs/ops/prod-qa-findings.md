# Prod QA 清單（上線後發現）

首次 prod 部署後（2026-07-28）發現的問題。**F1／F2／F3 已於 2026-07-29 全部修復並上 prod（master `407fa3d`）。** 以下保留原始問題描述供追溯，各項標註修復 commit。

## F1 · PWA 沒有 app 圖示（加到桌面是空白/預設 icon）
> ✅ **已修（2026-07-29, commit 7225926）**：`scripts/gen_icons.py`（Pillow 畫 iOS 計算機風圖示）產 192/512/180 + maskable 到 `app/static/icons/`，填入 `manifest.json`、`base.html` 加 apple-touch-icon、`sw.js` cache v82→v83。維持計算機偽裝、無公司/報表 logo。
- **現況**：`app/static/manifest.json` 的 `"icons": []` 為空；無 apple-touch-icon。
- **期望**：像 iPhone 一樣，加到主畫面有正式 app 圖示。
- **注意**：app 偽裝成「計算機」（`manifest.json` name=「計算機」、登入走計算機暗號）→ 圖示應該是**計算機風格**以維持偽裝，不要放公司/報表 logo（會破壞偽裝設計）。
- **要做**：
  - 產計算機風格圖示 PNG：至少 `192x192`、`512x512`（Android/PWA）、`180x180`（iOS apple-touch-icon）；建議再加 `maskable` 版。
  - 放 `app/static/icons/`，填進 `manifest.json` 的 `icons`（含 `"purpose":"any maskable"`）。
  - `app/templates/base.html` 加 `<link rel="apple-touch-icon" href=...>`。
  - 動到靜態資源要順手 bump `sw.js` 的 cache 版本，否則舊 icon 被快取。
- **影響**：沒圖示時 Android 加到桌面會是預設/字母 icon，且可能無法觸發完整 PWA 安裝（standalone）。

## F2 · 計算機登入畫面版面：需下滑才看到完整計算機、頂部有空白
> ✅ **已修（2026-07-29, commit 119a479）**：`app.css` body 拿掉 `align-items:flex-end`、改 `100dvh` 直向填滿、加 safe-area padding、`overflow:hidden`；`#calc-display`/`#fx-panel` 用 `:not([hidden])` flex 吸收上方空間、`.keys` 貼底。headless Chrome 390×844 驗證：不需捲動、tabs 距頂 12px、全部按鍵在畫面內。
- **現況**：開啟時計算機沒佔滿、上方留白，要往下滑才看到全貌。
- **期望**：整個計算機往上移、置中填滿，不用捲動。
- **位置**：`app/templates/index.html`（計算機 markup）+ `app/static/css/app.css`（計算機容器樣式）。
- **可能修法（之後做）**：容器改 `min-height:100dvh` + flex 垂直置中；處理 `env(safe-area-inset-top)`（瀏覽器網址列/瀏海）；移除固定的上方間距；`overflow:hidden` 避免整頁可捲。需真機（Android Chrome）調。

## F3 ·（延伸自 F1）Android 加桌面體驗
> ✅ **已修（2026-07-29, 隨 F1 commit 7225926）**：F1 補齊 icons（含 maskable）+ manifest `display:standalone` 後，Android Chrome 可正式「安裝應用程式」→ standalone + 真圖示。
- 加圖示（F1）前：可加到桌面但 icon 是預設、可能只是捷徑非 standalone。
- 加圖示後：Chrome 會提供「安裝應用程式」→ 全螢幕 standalone、真 app 圖示。

---
> 記錄時間：2026-07-28 首次 prod 部署後。**2026-07-29 F1／F2／F3 全數修復並上 prod（master 407fa3d）。**
