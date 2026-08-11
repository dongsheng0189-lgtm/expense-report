// 打包用的單一入口：把原本 index.html 分兩支 <script type="module"> 載入的入口
// 合併成一支，讓 esbuild 打成單一 bundle（45 個請求 → 1 個）。
// 兩者之間只透過 window.__openBootstrap 溝通（bootstrap.js 設定、auth.js 點擊時才讀），
// 所以合併安全；合併也避免共用的 camera.js 被打進兩份。
import './bootstrap.js';
import './main.js';
