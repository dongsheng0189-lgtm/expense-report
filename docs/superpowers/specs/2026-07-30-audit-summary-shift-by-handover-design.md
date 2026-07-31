# 總表改以「結班班次」歸日（不看 08:00）設計

日期：2026-07-30
狀態：設計已與使用者確認，待寫 plan

## 問題

主管總表「總表查詢」把單子依 `business_date`（08:00 營業日分界）分組顯示。實際營運上，一次「結班」收的是「昨晚到今早」整批單，可能跨過台灣時間 00:00 甚至 08:00（交班/結班常拖到早上 8 點後）。結果：

- 早上 8 點後才拍/簽核、被同一次結班收走的單，`business_date` 算「今天」，在總表被拆到「今天」那格，看起來「沒進昨天的結班」。
- 使用者回報：早上 10 點多主管簽核一張單、按結班，那張跑到「今天的班」，而非跟昨晚整批一起。

**根因**：班次歸屬有兩套並存邏輯。

| 檢視 | 依據 | 是否跨夜正確 |
|------|------|------|
| 待稽核即時小計 / 員工複查區 / `compute_summary` | 結班/交班（handover）區間 | ✅ 正確、不看 08:00 |
| 總表 `/audit/by-date` 顯示分組 | `business_date`（08:00） | ❌ 把同一次結班拆成兩天 |

後端 `/audit/handover` 本身沒問題：結班(day) 與交班(shift) 都把「本店已打勾（`CHECKED_STATUSES` + `audited_at` 有值）、未歸班」的單掃進新 handover。那張 10 點的單其實**有**被結班收走（`handover_id` 有設）。問題純在總表顯示層。

## 目標與非目標

**目標**：總表仍「選日期」（使用者習慣、最直覺），但「日期」代表的是「那一天的結班班次（昨晚到今早整批）」，班次邊界由結班/交班決定，**完全不看 08:00**。

**使用者確認的語意**：選日期 **D** → 看到「**D 那天開始、到隔天早上結班為止**」的整批（＝隔天早上按下結班收掉的那批）＋各交班小計＋整批總額。

**非目標（維持不變）**：
- 單號 `MMDD-NN`、`Expense.business_date`、月結 `AccountingPeriod`、月報：全部維持 08:00 原邏輯不動。
- 後端結班/交班行為 `/audit/handover`：不動。
- 待稽核即時小計、員工複查區：本來就已按 handover，不動。
- 會計核銷 `/reconcile/pending`：會計按月結期間逐筆核，非按班；不動。
- 未打勾的 submitted 單：不進總表，留在「待稽核」（使用者確認：那是今天開始的新班）。

## 「營業日班次」定義（核心）

以 `type="day"` 的 handover（結班）為界，把時間切成數個「營業日班次區間」：

- **區間 i** ＝ 上一次結班之後、到這次結班為止累積的所有 handover（含中間各交班 + 這次結班本身）所收的單。等同現有 `compute_summary(before_id=結班_i.id)` 計算的範圍。
- **區間代表日期（label）** ＝ **這次結班的台灣日期 −1 天**（＝「按下結班當下歸前一天」）。⚠️ **2026-07-31 修訂**：原本用「上一次結班的台灣日期」，但使用者一律「早上結昨天到今早的整批」、且會遇到「跳過某天沒結班／按了返回上一次刪掉前一次結班」——此時舊規則會用「上一次結班日」或「首個區間最早單 business_date」而標到更早的日期（使用者實測 7/31 早上結班卻標到 7/29）。改為固定「結班日 −1」後，不論上一次結班在哪天、也不看最早單，一律歸前一天。
  - 例：結班_i 在 7/31 早上 → 區間 i 的 label＝**7/30**；它涵蓋被這次結班收掉的整批（含深夜、7/31 早上 8~10 點的單），全部算 7/30。
- **首個區間 / 跳過某天**：不再有 fallback 差異——任何一次結班的區間都用「結班日 −1」。
- **目前尚未結班的區間（current/open）** ＝ 最後一次結班之後到現在：label ＝ **最後一次結班的台灣日期**（＝今天這班；若史上從未結班則 ＝ 今天 TW）。今天新開始的班掛在這裡。（未改動。）

**跨夜且整批都是早上 8 點後的單**也會正確算昨天——因為邊界看結班事件、label 看結班日 −1，皆不看 08:00。
**⚠️ 適用前提**：此規則假設「結班一律在早上、結的是前一天的帳」。若未來出現「傍晚結當天班」，需另訂規則（現行會把傍晚結的班也標成前一天）。

**多次結班同一天（罕見）**：若兩個區間 label 相同（同一天結兩次日班），選該日期時把這些區間的班次合併呈現（seq 連號）。屬邊界情況，正常營運一天一次結班。

## 架構與元件

改動集中在 `app/audit/`。

### 後端 `app/audit/service.py`（新增純函式，好單測）

1. `list_business_days(store_id) -> list[dict]`
   計算上述營業日班次區間清單，**新到舊**。每項：
   ```
   {"date": "YYYY-MM-DD",           # 區間代表日期（label）
    "before_id": <結班 handover id 或 None>}  # None = current/open 區間
   ```
   演算法：
   - 取本店所有 `type="day"` handover，依 `closed_at` 升序。
   - 相鄰兩個 (prev, cur) → 一個已結區間：`date = prev.closed_at 轉 TW 的 date`、`before_id = cur.id`。
   - 第一個 day-close 之前 → 首區間：`before_id = 第一個 day-close.id`、`date = 該區間最早單 business_date`（fallback；無單則略過）。
   - 最後一個 day-close 之後 → current 區間：`before_id = None`、`date = 最後 day-close.closed_at 轉 TW 的 date`（無 day-close 則 today TW）。
   - 依 date 新到舊排序輸出。

2. `day_view(store_id, date_str) -> dict`
   把 `date_str` 對應到 `list_business_days` 中 label==date 的區間（可能多個，合併），組出總表資料：
   ```
   {"date": date_str,
    "shifts": [ {"handover_id", "type", "seq", "closed_at", "subtotal", "count", "items":[...]}, ... ],
    "total": <該日總額>, "count": <該日筆數>}
   ```
   - shifts 來源＝該區間內各 handover（沿用 `compute_summary` 的區間切法）＋ current 區間的 open block（`handover_id=None`）。
   - 每個 shift 的 items＝該 handover_id（或 None）底下、`status ∈ CHECKED_STATUSES` 且 `audited_at IS NOT NULL` 的單，用既有 `serialize_audit_item` 序列化（沿用 `/by-date` 現有欄位）。
   - **不納入** 未打勾 submitted 單。
   - 重用既有 `_sum` / `compute_summary` 邏輯，避免重複實作區間切法。

### 後端 `app/audit/routes.py`（改兩個端點的資料來源，形狀盡量不變）

- `GET /audit/summary-dates`：改為回 `list_business_days` 的 `date` 清單（新到舊，含今天）。回傳形狀維持 `{"status":"ok","dates":[...]}`。
- `GET /audit/by-date?date=D`：改為回 `day_view(store_id, D)`。回傳形狀維持 `{"status":"ok","date","total","count","shifts":[...]}`，故前端 `renderSummary` 幾乎不用改。
- store scope 沿用現有 `_scope_store_id`（主管鎖本店、桌面 super_admin 選店）。

### 前端（形狀不變，改動極小）

- `app/static/js/manager_audit_mobile.js` `renderSummary`、桌面 `app/static/js/admin_audit.js` 對應總表：因 JSON 形狀不變，主要確認 `shiftLabel` 文案在新語意下仍合理（第 N 班／交班／結班／時間）。日期選擇器不變。
- **動到 `app/static` → 同 commit bump `app/static/sw.js` 的 `CACHE_NAME`**（鐵律）。

## 資料流

```
主管開總表
  → GET /audit/summary-dates
      service.list_business_days(store)  # 以 day-close 切區間、label=結班日−1（2026-07-31 修訂）
      → dates（新到舊，預設選最新）
  → GET /audit/by-date?date=D
      service.day_view(store, D)         # D→區間→各 handover + open block
      → shifts[]（各班小計+items）+ total
  → renderSummary 畫日期選擇器 + 班次卡（形狀同現在）
```

## 錯誤處理與邊界

- `date` 格式非法 → 400 `bad date`（沿用現況）。
- 該日期查無對應區間 → 回空 `shifts:[]`、`total:0`（前端顯示「當天沒有單據」）。
- current 區間：包含 open block（`handover_id=None`、已打勾未結）；歷史區間無 open block。
- 任何結班區間（含首個/跳過某天）：label 一律「結班日 −1」（2026-07-31 修訂，取代原「首個用最早單 business_date」fallback）。
- 多次結班同日：同 label 區間合併、seq 連號。
- 未打勾 submitted：一律不進總表。

## 測試

後端純函式 + 端點（pytest）：

1. **跨夜整批算昨天**：7/29 早上結班、7/30 早上結班；區間內混 business_date 7/29（含深夜/凌晨）與 7/30（早上 8~10 點）的已打勾單。`by-date?date=7/29` 含全部（含 7/30 早上那張）；`by-date?date=7/30` 不含它們。
2. **整批都是早上 8 點後**：區間內所有單 business_date 都是 7/30（>08:00），但被 7/30 早上結班收掉、上一次結班在 7/29 → 仍算 **7/29**（邊界看結班不看 8 點）。← 直接對應使用者回報情境。
3. **未打勾不進總表**：submitted 未 audited 的單不出現在任何 shift。
4. **多交班 seq/小計/總額**：2 交班 + 1 結班，seq=1,2,3、各小計與 total 正確。
5. **current 區間**：最後結班之後、含 open block（已打勾未結）掛在今天。
6. **單號不變**：序列化 items 的 `doc_no` 仍是各自 business_date 的 MMDD-NN。
7. `summary-dates` 回的是區間代表日期、新到舊、含今天。

前端純邏輯若有可測部分以 node test 補；UI 由使用者真機/桌面 QA。

## 風險

- 中低。不動 DB schema、不動 business_date/單號/月報/會計。純改總表兩個唯讀查詢端點的分組來源 + 少量前端。可 undo（`/audit/handover/undo`）行為不受影響。
- 主要驗證點：`list_business_days` 的區間切法與 label 對齊 `compute_summary`，避免與即時小計對不上。
