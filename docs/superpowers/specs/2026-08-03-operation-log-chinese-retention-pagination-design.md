# 操作紀錄：中文化 + 兩層保留 + 每日分頁 + 選日防呆 — 設計文件

日期：2026-08-03
狀態：設計定案（待實作）
作者：sst + Claude

## 背景

經理/主管的「操作紀錄」頁（`/audit/logs` → `admin_logs.js`）目前：
- 動作欄有些顯示英文（`action_label` 只翻了 `edit/check`，`reconcile/reject/move_period` fall-through 成英文）。
- 選一天回整天全部、前端一次渲染、**無分頁**。
- **無保留期**：`AuditLog` 永久累積。
- 可任選任何過去日期（含沒資料的日）。

`AuditLog` 一份資料**同時餵兩處**：①操作紀錄頁 ②每張單的「軌跡」（`/expenses/<id>/logs`，稽核清單展開時看誰改/簽核/核銷/退回）。動保留期會連帶影響軌跡。

## 目標（使用者定案）

1. **中文化**：操作紀錄動作全中文。
2. **每日選日期 + 分頁**：維持「選一天」，每頁 20 筆翻頁。
3. **選日防呆**：只能選「近 7 天內有資料」的日期。
4. **兩層保留**：
   - 顯示層：操作紀錄頁只涵蓋近 7 天。
   - 資料層：`AuditLog` 只留**近 2 個日曆月**，超過**真刪、不給查詢**（軌跡一起清）。

## 設計

### 1. 中文化（前端）

`app/static/js/audit_util.js` 補完 `action_label()`：
- 既有：`edit→修改`、`check→簽核`
- 補：`reconcile→核銷`、`reject→退回`、`move_period→挪期`
- 未知 action 仍回原字串（防禦）。

### 2. 選日防呆 + 每日分頁（前端 + 後端）

**防呆做法（真防呆）**：HTML `<input type=date>` 無法停用個別日期 → 改用**日期下拉 `<select>`**，只列「近 7 天內有操作記錄」的日期（新→舊），預設選最新那天。若近 7 天完全無記錄 → 顯示「近 7 天沒有操作記錄」。

**後端 `/audit/logs`（擴充回傳）**：
- 新增 `available_dates`：本店近 7 天（含今天）中，**有 ≥1 筆 `AuditLog` 的台灣日期清單**（`YYYY-MM-DD`，新→舊）。與 actor 篩選無關（列所有有資料的日）。
- `date` 參數沿用；若帶的 `date` 不在近 7 天 → 視為無效、回空 items（或回最新有資料日，實作時擇一，spec 採「照 date 查、前端只會送 available_dates 內的值」）。
- items 仍回整天（單店單日量小）。

**分頁（前端）**：`admin_logs.js` 把某天 items 前端切片 **20 筆/頁**，加「上一頁／下一頁／第 X/Y 頁」。切日期或換 actor 時回第 1 頁。保留 actor 篩選。

### 3. 兩層保留

**顯示層**：`available_dates` 只給近 7 天 → 頁面自然只看得到近一週。

**資料層（真刪，近 2 個日曆月）**：
- 保留邊界 `cutoff` = 台灣時間「**本月 1 號的前一個月 1 號**」（＝當月 + 前一個日曆月，共 2 個日曆月）。例：台灣 8/3 → cutoff = 7/1（保留 7 月、8 月；6/30 以前真刪）。
- **機會式清理 + 每日節流**（無 cron）：在 `/audit/logs` 載入時檢查 `AppSetting` 的 `audit_log_last_purge` 時戳；距上次 > 24h 才跑 `DELETE FROM audit_log WHERE ts < cutoff`，並更新時戳。清理是全域維護（不分店）。
- **軌跡端點濾網**：`/expenses/<id>/logs` 加 `AuditLog.ts >= cutoff` 過濾——確保「超過 2 個月不給查詢」即使 purge 尚未跑也即時成立、行為一致（>2 月的單軌跡回空）。

**helper**：`app/audit/retention.py`（或併入 `audit/log.py`）：
- `retention_cutoff(now_utc) -> datetime`：算上述 cutoff（台灣月界 → UTC）。
- `maybe_purge_audit_logs(now_utc)`：節流 + DELETE + 更新時戳；不自 commit，交呼叫端（`/audit/logs` 已改為會 commit）。

### 4. 檔案異動

- `app/static/js/audit_util.js`：補 `action_label`。
- `app/static/js/admin_logs.js`：日期 `<select>`（available_dates）、分頁、換頁/換日回第 1 頁。
- `app/audit/routes.py` `audit_logs()`：回 `available_dates`、載入時 `maybe_purge_audit_logs` + commit。
- `app/expenses/routes.py` 軌跡端點：加 `ts >= cutoff` 濾網。
- 新增 `app/audit/retention.py`：`retention_cutoff` + `maybe_purge_audit_logs`。
- `app/static/sw.js`：bump CACHE_NAME（動前端）。

## 測試計畫

**後端（pytest）：**
- `available_dates`：造近 7 天中某幾天有 log、某幾天無 → 只回有 log 的日、新→舊；>7 天前的不列。
- purge：造 >2 月與 <2 月的 log → 跑 purge 後舊的刪、新的留；`retention_cutoff` 邊界（cutoff 當天保留、前一刻刪）；節流（24h 內第二次呼叫不重跑、以 AppSetting 時戳為準）。
- 軌跡濾網：某單有 >2 月與 <2 月的 log → `/expenses/<id>/logs` 只回 <2 月的。
- store scope 不變（他店 log 不外洩）。

**前端（node）：**
- `action_label` 五種 action 全中文、未知回原字串。
- 分頁切片邏輯（可抽純函式）：N 筆 → 頁數、每頁 20、邊界頁。

**回歸：** 全套 pytest / node。

## 邊角與決策

- **2 個日曆月定義**：當月 + 前一個日曆月（cutoff = 前一月 1 號）。足夠涵蓋月結寬限期（跨月時上一月的軌跡仍在）；跨到再下個月時上上月才被清，屆時該月已封月、失去軌跡可接受（使用者定「超過不給查詢」）。門檻集中在 `retention_cutoff`，日後要改成 3 個月只動一處。
- **purge 觸發依賴有人開操作紀錄頁**：若長期沒人開，資料會累積到有人開才清。可接受（軌跡端點的 cutoff 濾網已保證「查不到 >2 月」不依賴 purge 時機）。
- **available_dates 不吃 actor 篩選**：避免「選了某員工後某天消失」的混淆；先選日期、再用 actor 篩當天。
- **既有 discard 清 AuditLog**（`expenses/routes.py` 丟棄草稿刪該單 log）與本保留機制正交、不衝突。
