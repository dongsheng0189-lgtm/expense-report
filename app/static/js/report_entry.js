// 報帳層入口。shell（計算機幌子）只透過這兩個函式進來，其餘模組一律由這裡往下拉。
//
// 這一包是獨立產物（js/report.js），走 network-only（見 sw.js）：**報帳程式碼一律最新、
// 不吃快取**；而 shell 走 cache-first 讓開 App 不必等網路。兩者的取捨不同，所以要分開。
// 副作用：沒打暗號之前，裝置上根本沒下載過報帳程式碼——對「裝成計算機」是加分。
//
// ⚠️ 這兩個名字是 shell → report 的唯一介面，改名要同步 main.js 的 loadReport()。
export { openAuth, openAuthTotp } from './auth.js';
