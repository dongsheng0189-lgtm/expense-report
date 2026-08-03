# 結班決定月結歸屬 + 單號改日曆日 — 設計文件

日期：2026-08-03
狀態：設計定案（待實作）
作者：sst + Claude

## 背景與問題

系統目前有**兩套獨立的日期系統**，在跨月時會不一致：

1. **單號 / 月結歸屬**：由 `business_date` 決定，`compute_business_date` 用「營業日 **08:00** 分界」（台灣時間 00:00–08:00 記前一日）。單子送出時 `period_id = get_or_create_period(business_date)`。
2. **主管總表班別分組**：由結班（Handover）決定，`list_business_days` 的班別 label = `結班台灣日期 − 1 天`（commit 7e753f3），**不看 08:00**。

跨月當天（例如 8/1 早上結 7/31 的班）這兩套會對不齊：

- 使用者常在 **8/1 早上、可能晚於 08:00** 才按結班（結前一天 7/31 的帳）。
- 8/1 早上 08:00 之後、結班之前若有新拍且已簽核的單，其 `business_date` 依 08:00 規則會是 8/1 → 落 8 月期，但被這次「總表標 7/31」的結班掃進去。
- 結果：同一張單，**總表算 7/31 那班，月結卻算 8 月**。

使用者要的正確語意是：**交接班（結班）＝會計日的邊界**，而不是 08:00 時鐘。主管以「簽核時機」明確決定一張單歸哪一班：

- 8/1 按結班前（不論幾點），所有**已簽核**的單都算 7/31（→ 7 月）。
- 例外：若主管判斷某張其實要算 8/1，就**先不簽核** → 這次結班掃不到 → 留到 8/2 早上結班，自動變 8/1（→ 8 月）。

## 目標

1. **月結 / 班別歸屬跟著結班走**，不由 08:00 時鐘決定。
2. **單號改成日曆日 00:00 分界**（8/1 00:00 起拍的單號都是 0801）。
3. 主管既有的「簽核 = 納入這次結班」機制不變，例外（不簽核以延到下次結班）自動成立。
4. 不破壞現有月結、封月、寬限期、提前自結、會計核銷流程。

## 非目標（範圍外）

- 不改提前自結的操作 UX（維持兩步：`調整結束日` → `封月`）。本功能只保證與它相容。
- 不新增資料庫欄位（採「做法 A」，見下）。
- 不改前端（單號由後端計算後序列化下發；若實作時發現前端有 08:00 邏輯，才同步 bump SW）。

## 設計決策

### 做法 A（採用）：結班時重蓋 `period_id`，不加欄位

- `business_date` 仍是每張單的日期（單號用），改成日曆日。
- 結班掃單時，把掃到的每張單的 `period_id` 重算成「本次結班帳務日所屬期別」。
- 會計核銷頁維持照 `business_date` 分組。跨月的凌晨單在會計清單裡日期會顯示單號日（例如 8/1），但**金額正確算在 7 月**。

**未採做法 B**（新增 `settlement_date` 帳務日欄位、全程一致）：使用者在意的是「錢算對月份」，做法 A 已百分百達成；做法 B 多出的一致性只在少數跨月凌晨單上看得出差別，代價（欄位 + migration + 回填 + 更多測試）不划算。

`period_id` 本就設計成可重蓋（欄位註解：「預設依 business_date 落期，挪下期即改此欄」；會計挪期、自動封月都會改它），所以結班重蓋與現有模式一致。

## 詳細設計

### 改動 1：`compute_business_date` 改日曆日 00:00

`app/expenses/logic.py`：

```python
def compute_business_date(created_at_utc: datetime) -> date:
    """UTC → 台灣時間；取台灣日曆日（00:00 分界）。"""
    return _aware_utc(created_at_utc).astimezone(TW_TZ).date()
```

- 移除 `BUSINESS_DAY_START_HOUR < 8` 分支（常數可留亦可刪，實作時決定）。
- 同步更新 `CLAUDE.md` 鐵律「營業日 08:00 分界」→「單號依台灣日曆日（00:00）」。

### 改動 2：`handover()` 結班重蓋 `period_id`（含 roll-forward）

`app/audit/routes.py` `handover()`：現況以一條 bulk update 蓋 `handover_id`。改為先算出「結算期」，再同一條 update 一起蓋 `period_id`。

**結算期計算（新 helper，放 `app/periods/service.py`）：**

```python
def settlement_period_for(shift_date, now_utc):
    """結班帳務日該落的期：帳務日所屬期；若該期已封月，順延到下一個未封月的期
    （＝『剩下的合併下一個月』），避免單子卡在已封月的期。"""
    p = get_or_create_period(shift_date)
    hops = 0
    while p is not None and effective_status(p, now_utc) == "closed" and hops < 12:
        p = get_or_create_period(p.end_date + timedelta(days=1))
        hops += 1
    return p
```

- 未來期（start > 今天）`effective_status` 一律 open，故正常一跳內終止；`hops` 上限只是防禦性保險。

**handover() 掃單：**

```python
shift_date = _tw_date(now) - timedelta(days=1)   # 本次結班帳務日，與 list_business_days 一致
target = settlement_period_for(shift_date, now)

updates = {Expense.handover_id: h.id}
if target is not None:
    updates[Expense.period_id] = target.id

count = (Expense.query
         .filter(Expense.store_id == store_id,
                 Expense.status.in_(Expense.CHECKED_STATUSES),
                 Expense.audited_at.isnot(None),
                 Expense.handover_id.is_(None))
         .update(updates, synchronize_session=False))
db.session.commit()
```

- 掃單條件不變（僅已簽核、未歸班、CHECKED_STATUSES、本店）；manual 補登單（audited_at NULL）自動排除、期別保留。
- 空班（count==0）：沒單可蓋，Handover 照建（與既有空班功能相容）。
- `_tw_date` 目前在 `app/audit/service.py`，實作時抽成可共用（或在 routes 內就地算台灣日期）。

### 帳務日公式與總表對齊

`list_business_days` 中，已結班區間的 label = `_tw_date(h.closed_at) − 1天`。本次結班的 `closed_at == now`，故 `shift_date = _tw_date(now) − 1天` 與總表分組**同一公式**——從此總表班別與月結期別由同一個帳務日驅動，天然對齊。

## 邊角決策（已與使用者確認）

- **邊角 1（目標期已封月）**：帳務日所屬期已封月 → 順延到下一個未封月的期（合併下個月），**不留在已封月的期**。實作即上面的 `settlement_period_for` roll-forward。好處：不會有單卡在已封月的期；就算會計手滑在某晚班結班前就封了月，那晚班的單也只是乾淨算進下個月，不遺失、不卡死。
- **邊角 2（已核銷單被掃到）**：一律一起重蓋（規則單純）。實務上會計只在結班後才核銷，被掃到的單一定尚未核銷，不會踩到。
- **邊角 3（−1 天前提）**：帳務日 = 結班日 − 1 天，假設「一早結前一天的班」。使用者日常符合。提醒：若傍晚結當天班，那批會算成前一天、可能跨錯月（既有已知邊角 [[audit-shift-date-grouping-quirks]]，以前只影響總表顯示，現在會影響月份）。

## 與現有機制的交互

### 未結班前的暫定期（transient）

單子送出時 `period_id` 仍由 `business_date` 落期（暫定）。例如 8/1 凌晨的單暫定 8 月；被 8/1 早上結班（帳務日 7/31）掃到後重蓋為 7 月。會計實務上在月底後才做月結，屆時結班已完成、期別已定，看到的是正確結果。暫定窗短暫、可接受。

### 正常月底 + 寬限期

- 8/1 早上結班（帳務日 7/31）→ 重蓋為 7 月期（此時 7 月在寬限期 closing、可寫）。
- 會計在寬限期（至 8/2 中午 lock_at）內把 7 月單核銷完。
- 8/2 中午 `maybe_autoclose` 自動封月：仍未核銷（audited/rejected）的 7 月單由 `_do_close` 挪到 8 月，已核銷（reconciled）留 7 月——沿用既有月結語意，與本功能一致。

### 提前自結（農曆年）相容性

提前自結流程不變：`PATCH /periods/<id>/end-date` 縮短結束日（自動接上下一期）→ 期間進 closing → `POST /period/<id>/close` 手動封月。**手動封月立即生效、無殘留寬限期**（`status=closed` → `effective_status` 立即回 closed → 即刻擋寫）；寬限期（36h）只作用在自動封月路徑。

與本功能相容。**建議（也是最安全）順序**：
1. 會計先 `PATCH end-date` 設 1 月結束日 = 1/27（1 月仍 open，門市照常拍/簽核；系統自動接出 2 月期從 1/28 起）。
2. 等 1/28 早上主管按結班（結 1/27 班，帳務日 1/27）→ 掃到的已簽核單重蓋落 1 月（此時 1 月 closing、可寫）。
3. 會計核銷 1 月（closing 期可寫）。
4. 全部確認無誤 → 手動封月，1 月立即鎖定；1/28 起的採買落 2 月。

依帳務日落期，1/27 班 → 1 月、1/28 班（帳務日 1/28）→ 2 月，自動切齊界線。

**roll-forward 保險**：若順序顛倒——某張 1/27 的單拖到 1 月封月「之後」才被結班 → 目標期(1月)已封 → 自動落 2 月（「剩下的合併下一個月」），不遺失、不卡死。正常照上面順序不會踩到。

## 測試計畫

**改既有：**
- `tests/test_expense_logic.py`：4 個 08:00 邊界測試改成 00:00 語意（07:59→當日；台灣 00:30→當日；08:00 / 08:01 仍當日不變）。
- `tests/test_period_gate.py:294` 附近：檢視是否引用 08:00 分界，隨改。
- `tests/test_doc_no.py`：現用台灣 10:00（>08:00，兩分界同結果）→ 預期不需改，實作時確認。

**新增（後端 TDD）：**
- 結班重蓋 period_id：7/31 班（帳務日 7/31）掃到一張 business_date=8/1 的凌晨已簽核單 → 該單 period_id 落 7 月。
- 例外：未簽核的 8/1 單不被 8/1 結班掃到、期別不變；8/2 結班（帳務日 8/1）掃到後落 8 月。
- roll-forward：帳務日所屬期已封月 → 掃到的單落下一個未封月的期。
- manual 補登單不被重蓋（audited_at NULL），期別保留。
- 空班（count==0）仍成立、無單可蓋。
- （整合）提前自結情境：設 1/27 結束日封月後，1/28 班落新期、1/27 遲到班 roll-forward 落新期。

**回歸：** 全套 pytest；node 前端（若未動前端則不影響）。既有 44 個日期脆弱測試屬正交問題，不在本功能處理。

## 風險與緩解

- **−1 天前提**（邊角 3）：錢綁上結班日，傍晚結班會跨錯月。緩解：操作說明明載「一早結前一天班」；未來若需傍晚結班，另議（可能需結班時手動指定帳務日）。
- **暫定期短暫錯月**：跨月凌晨單在結班前短暫落次月；月底做帳前已被結班校正。
- **roll-forward 迴圈**：以 `effective_status==closed` 為條件、未來期恆 open，正常一跳終止；加 hops 上限防禦。

## 待辦（實作時）

- 確認前端無 08:00 邏輯；若有才 bump `sw.js` CACHE_NAME。
- `_tw_date` 共用化（audit.service ↔ periods 或 routes）。
- 更新 `CLAUDE.md` 鐵律文字。
