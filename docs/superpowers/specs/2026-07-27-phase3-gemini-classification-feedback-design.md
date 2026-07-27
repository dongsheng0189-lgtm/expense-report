# Phase 3 — Gemini 分類回饋（會計修正 → 越用越準）設計

**日期**：2026-07-27
**分支**：`feat/phase3-classification-feedback`（疊在 `feat/phase2-security` 之上，含全部 Phase 2；規劃與 P2 一起整併上線）
**背景記憶**：Phase 3 方向「讓會計修正的分類回饋 Gemini、越用越準」。

## 1. 目的與範圍

會計是分類的權威、採**一套統一的歸類方式**。目標：把會計核銷時的分類決定累積成一份**全域「關鍵詞→分類」學習表**，用兩條路讓下一次辨識更準：

- **A 提示層**：把學到的慣例塞進 Gemini prompt，讓 Gemini 用自身語意**類推到相似的新物品**（學過牛肉/豬肉→食品，遇到沒見過的羊肉也歸食品）。
- **B 覆蓋層**：Gemini 跑完後，單內關鍵詞若命中**高信心**學習規則，直接把它設為建議分類（精準命中重複品）。

**核心原則**：只改「建議分類」的預設值，**絕不自動核銷**；人（員工/主管/會計）仍在既有流程中確認、可推翻，推翻本身又回饋成新訊號。

**YAGNI（v1 不做）**：學習表的管理/檢視 UI、每店分表、語意向量檢索、跨關鍵詞同義合併（交給 Gemini 語意處理）。

## 2. 現況與地基（訊號可導出）

- **Gemini 原始建議**：`app/ocr/prompt.py` 給 Gemini 分類清單、要它挑 `category_id`，輸出 JSON 存進 `Expense.ocr_raw`。
- **人工最終值**：`Expense.category_id`；會計對帳 PATCH `/reconcile/<eid>`（`app/reconcile/routes.py`）可改分類。
- **權威標籤**：`status` 走到 `reconciled` 時的 `category_id` ＝ 會計簽核過的最終分類。

## 3. 決策紀錄（本次 brainstorm，2026-07-27）

- 機制 = **混合 C**（A 提示 + B 覆蓋）。
- 匹配鍵 = **品名關鍵詞**（非商家、非整句 summary）。
- 取關鍵詞方式 = **讓 Gemini 多輸出 `items` 關鍵詞陣列**（乾淨、中文免斷詞）。
- 學習範圍 = **全域統一**（會計採一套歸類，不分店；學習表無 `store_id`）。
- 權威標籤 = **會計核銷（reconciled）時的最終分類**；只在此捕捉，員工/主管中途編輯不直接訓練。
- B 覆蓋強度 = **只改建議、不自動核銷**。
- 高信心門檻 = **count ≥ 3 且為該關鍵詞的多數分類**（數字可調）。
- v1 **無管理 UI**。

## 4. 學習迴路（資料流）

```
拍單 → 組 Gemini prompt（[A] 已含全域 top-N「關鍵詞→分類」慣例）
     → Gemini 輸出 {summary, items:[關鍵詞], category_id 建議, amount, ...}
     → [B] OCR 後覆蓋：單內每個 item 查全域學習表；命中高信心規則 → 設為建議分類
     → 存 Expense（category_id = 建議；ocr_raw 含 items）
員工確認 → 主管稽核 → 會計核銷（status→reconciled）
     → 對該單 ocr_raw.items 每個關鍵詞：upsert (keyword, 最終 category_id) count+1
     → 學習表同時餵回 [A] prompt 與 [B] 覆蓋
```

自我修正：會計改分類 → 頻率表偏移 → 下次 A/B 更準。

## 5. OCR 輸出改動（最小、純加法）

`app/ocr/prompt.py`：
- 指示新增 `items`：從單據抽出**短品名關鍵詞陣列**（如 `["牛肉","青菜"]`），濃縮、上限 5 個、不逐條羅列。
- `build_response_schema()` 加 `items`：`{"type":"array","items":{"type":"string"}}`（不列入 `required`，容錯回空陣列）。

`app/ocr/gemini.py`：解析結果加 `items`（預設 `[]`），寫進既有 `ocr_raw`。**不動既有欄位**，既有解析/測試不受影響。

## 6. 資料模型（新表 + alembic migration）

`KeywordCategoryStat`（全域）：
- `id`（PK）
- `keyword`（String，正規化後的關鍵詞，index）
- `category_id`（FK `categories.id`）
- `count`（Integer，預設 0）
- `last_seen_at`（DateTime，UTC）
- 唯一鍵 `(keyword, category_id)`。

**「學到分類」＝** 該 keyword 下 `count` 最高的 category。
**「高信心」的明確定義（唯一規則，全案共用）**：該 keyword 存在某 category 滿足 `count ≥ 3` **且**其 count **嚴格大於**同 keyword 其他所有 category 的 count（唯一領先）。若最高值並列（無唯一領先）→ 不算高信心（避免搖擺）。

**關鍵詞正規化**：`strip()` + 轉小寫（英數）+ 去除多餘空白；中文不斷詞（Gemini 已回乾淨關鍵詞）。正規化函式集中一處，捕捉與查詢共用。

## 7. 捕捉訊號（會計核銷時）

`app/reconcile/routes.py` 的核銷路徑（`_approve_one` / `approve` / `approve_batch`）：當 expense `status→reconciled` 時：
- 取該單 `ocr_raw.items`；對每個關鍵詞 `normalize()` 後 upsert `(keyword, expense.category_id)`：存在則 `count+1`、更新 `last_seen_at`；不存在則新增 count=1。
- **跳過**：`is_no_receipt` 單、`category_id` 為 null、無 items、關鍵詞正規化後為空。
- 批次核銷逐單套用。寫入失敗不得中斷核銷（try/except 包住、記 log）。

> 學「所有已核銷」而非「只有被改的」：正確的也增強、修正只是讓頻率偏移，表更穩。

## 8. B 覆蓋層（OCR 後、寫入 Expense 前）

`app/expenses/tasks.py`（Gemini 結果落地處，`e.category_id = _valid_category_id(...)` 附近）：
- 對 Gemini 回的每個 item `normalize()` 後查學習表；收集命中的高信心規則（§6 定義：count≥3 且唯一領先）。
- 決策：若有高信心命中且與 Gemini 建議不同 → **改用學到的分類當建議**；多個 item 命中不同分類時，取 count 最高者。無命中或未達門檻 → 保留 Gemini 原建議。
- 只寫 `category_id` 建議值；**不改 status、不核銷**。

## 9. A 提示層

`app/ocr/prompt.py` 組指示時：
- 查全域學習表 top-N（依 count 高 + 近期 `last_seen_at`；N 設上限如 30 控制 prompt 大小），組成「已知慣例：`關鍵詞 → 分類名`」清單附在分類清單之後。
- 學習表為空 → 不加該段（等同現狀）。

## 10. 測試（後端 TDD，皆用 mock，不需真 Gemini）

- prompt/schema：Gemini mock 回含 `items` → 解析寫進 `ocr_raw`；缺 `items` → 容錯回 `[]`。
- 捕捉：核銷單張/批次 → 對應 `(keyword, category)` upsert +1；跳過條件（無收據/null 分類/無 items/空關鍵詞）不寫；寫入失敗不中斷核銷。
- B 覆蓋：命中高信心（§6：count≥3 且唯一領先）→ 建議被改；未達門檻/並列/無命中 → 不改；多命中取最高。
- A 提示：學習表有資料 → prompt 含 top-N 慣例段；空表 → 不含。
- 正規化：大小寫/空白/中文關鍵詞一致。

## 11. 誠實限制

- 沒 prod 資料前，A/B 皆空、等同現狀；上線累積後才顯效。
- 純文字關鍵詞比對，成效上限取決於 Gemini 抽 `items` 的品質。
- 全域統一假設「會計一套歸類」成立；若未來多會計歸類不一致，需再議（v1 不處理）。
