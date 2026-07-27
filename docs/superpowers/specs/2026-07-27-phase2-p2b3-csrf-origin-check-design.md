# Phase 2 P2-b③ — CSRF Origin 檢查 設計

- 分支：`feat/phase2-security`（續疊，不 merge）
- 上游 spec：`2026-07-23-phase2-security-design.md`（L1「CSRF」項）
- 日期：2026-07-27

## 目標與威脅

擋 **跨站請求偽造（CSRF）**：惡意網站誘導「已登入本系統的瀏覽器」在背景送出改狀態請求（POST/PATCH/DELETE），冒用受害者已建立的 session cookie 執行核銷、改密碼、刪帳號等動作。

本檢查與既有 `SESSION_COOKIE_SAMESITE="Lax"` **疊加**（縱深防禦）：SameSite=Lax 已能擋大多數跨站 cookie 附帶，本層再以 Origin 比對堵住 Lax 的邊角（例如頂層導航型 POST、瀏覽器差異）。

務實預期：這是「大幅提高門檻」，非「100% 不可能」。

## 範圍界定

- **純後端**：新增一個 `before_request` 守門，**零前端改動**。
- **不做 token / double-submit**：採 Origin 比對即可達標，避免全前端加 CSRF token 的大改動（YAGNI）。
- **不做 Referer 後援**：Origin 於現代瀏覽器的 unsafe 請求皆會送出；Referer 可能被 `Referrer-Policy` 剝除，加後援增複雜度無實益。

## 機制

新增第 5 個 `@app.before_request` → `_csrf_gate`，置於 `app/auth/gates.py`（與 `_device_gate` / `_idle_gate` / `_location_gate` 同檔同模式）。純檢查、不依賴 session，順序放在其餘 gate 之後。

### 判定流程

```
1. 方法為 GET / HEAD / OPTIONS（safe）      → 放行
2. 無 Origin 標頭                            → 放行（交給 SameSite=Lax 兜底）
3. Origin 的 host ∈ ({request.host} ∪ CSRF_TRUSTED_ORIGINS) → 放行
4. 其餘                                       → 403 {"status": "csrf_failed"}
```

### 設計決策

- **以「方法」為準，非路徑**：只檢查 unsafe 方法 `POST` / `PUT` / `PATCH` / `DELETE`。已普查確認全站改狀態端點皆用 `@bp.post/.patch/.delete`，**無任何以 GET 改狀態**者，故 safe 方法一律放行安全無虞。
- **不重用 device/idle 的 `_EXEMPT` 清單**：那些豁免（`/api/v1/`、`/auth/verify`、`/auth/reverify` 等）是為了裝置綁定/登入 bootstrap 而對 device/idle gate 放行；但它們正是要防護的改狀態 POST，且其正常 Origin 必來自本站，故 **應納入 CSRF 檢查**。`/health`（Zeabur 直連、無 Origin）是 GET，已被方法過濾，**無需任何路徑豁免**。
- **只比對 host（含 port），不比 scheme**：避免 http/https 混用誤擋（scheme 交由 HSTS/CF 保證）。Origin 解析取 `netloc`（含 port，如 `localhost:5001`）。
- **無 Origin → 放行**：測試 client、非瀏覽器直連、Zeabur 健康檢查皆不送 Origin；fail-open 於此是刻意選擇，殘餘風險由 SameSite=Lax 承接。
- **比對對象 = `request.host` ∪ `CSRF_TRUSTED_ORIGINS`**：
  - 本機 / 單一公開網域：Origin 與 `request.host` 相同 → **零設定即生效**。
  - Cloudflare 後若 `Host` 被改寫成 Zeabur 內部網域（`*.zeabur.app`），或未來多網域：於 `CSRF_TRUSTED_ORIGINS`（逗號分隔 host 清單，預設空）填公開網域即可救，**免改碼重部署**。
- **永遠開啟、無 config flag**：因「無 Origin → 放行」的 fail-open 特性，現有測試（測試 client 不送 Origin）不會壞，亦無地點閘那種需逐店設定的上線風險，故不設開關。

## 設定

- 新增 `Config.CSRF_TRUSTED_ORIGINS`：讀 `os.environ.get("CSRF_TRUSTED_ORIGINS", "")`，於 gate 內以逗號分隔並去空白解析為 host 集合。預設空 → 僅比對 `request.host`。

## 測試（後端 TDD）

1. safe 方法（GET）帶跨站 Origin → 放行（不受影響）
2. POST 無 Origin → 放行
3. POST Origin host == request.host → 放行
4. POST 跨站 Origin（`https://evil.example`）→ 403 `{"status": "csrf_failed"}`
5. POST Origin ∈ `CSRF_TRUSTED_ORIGINS`（設定後）→ 放行
6. 帶 port 的 host 比對（`http://localhost:5001` vs Host `localhost:5001`）→ 放行
7. 回歸：既有 628 pytest 全綠（測試 client 不送 Origin → 全放行，不受影響）

## 不影響 / 相容性

- 前端零改動；PWA 同源請求 Origin 恆等於本站 → 全放行。
- 與 `_cloudflare_only`（edge.py）獨立：後者驗 CF 共享密鑰，前者驗瀏覽器 Origin，兩者正交。
- 與「藏原站」相容：只比對公開網域 host，不碰原站真實 URL。

## 交付

- `app/config.py`：加 `CSRF_TRUSTED_ORIGINS`。
- `app/auth/gates.py`：加 `_csrf_gate` before_request + Origin 解析輔助。
- `tests/`：CSRF gate 測試。
