# Phase 2 P2-b④：重開 app 重驗 PIN（二階段閒置鎖）設計文件

> 分支 `feat/phase2-security`。針對「手機遺失被撿走、session 尚未逾時」的殘留風險：閒置超過短門檻即鎖定，需重驗 PIN 才解鎖（不必重拍臉、不必完全登出）；閒置超過長門檻仍完全登出（現況）。

## 背景與目標
現有防護對遺失手機已覆蓋：離線資料不快取（sw.js network-first 絕不快取 auth/api/expenses）、登入需 PIN+人臉+鎖定、地點閘（P2-a）對非本店 employee/manager 每請求皆擋、遠端撤銷裝置（P2-b②）。**殘留窗**：撿到手機、在可用網路、上一位使用者 session 未逾時（目前閒置 30 分登出）→ 可能看到即時資料。本功能收掉這個窗：**閒置超過短門檻（預設 5 分）即鎖，重開/回前台要重驗 PIN**。

## 全域約束（binding）
- **後端強制**（非前端裝飾）：鎖定判斷在 `_idle_gate`（before_request），前端繞過也擋得住。
- 重驗只收 **PIN**（同一 session 使用者），**不需人臉**、**不清 session**（保留是誰）；錯誤 PIN **記入既有登入鎖定**（P2-b①，防在撿到的手機上猜 PIN）。
- 不改既有「閒置 30 分 → 完全登出」的外層行為；本功能在其內加一層「短閒置 → 鎖（reauth）」。
- 時間 UTC；回應沿用 `jsonify(status=..., message=...)`。裝置閘/地點閘對 `/auth/reverify` 照常適用（同機、且 employee/manager 需在本店才解得開）。
- 不新增第三方套件。TDD。

## 資料/設定
- `app/config.py` 加：`REAUTH_LOCK_SECONDS = int(os.environ.get("REAUTH_LOCK_SECONDS", "300"))`（5 分鐘）。
- 沿用既有 `IDLE_MAX_SECONDS = 30*60`（`app/auth/gates.py`）。**約束**：`REAUTH_LOCK_SECONDS < IDLE_MAX_SECONDS`。

## 守門邏輯（`app/auth/gates.py` `_idle_gate` 改二階段）
```
_is_exempt(path) → 放行（沿用既有豁免）
未登入（無 session user_id）→ 放行
now = int(time.time()); last = session["_last_request_at"]
若 last 且 now-last > IDLE_MAX_SECONDS → session.clear(); return session_expired 401   # 外層完全登出（現況）
若 path == "/auth/reverify" → return None   # 解鎖端點：不在此滑動/不鎖，交給 view（成功才刷新）
若 last 且 now-last > REAUTH_LOCK_SECONDS → return jsonify(status="reauth_required"), 401  # 鎖定：不滑動、不清 session
session["_last_request_at"] = now   # 滑動續期（現況）
```
> 鎖定時**不滑動** `_last_request_at`（否則自我解鎖）、**不清 session**（reverify 要知道是誰）。`/auth/reverify` 早退在「35 分完全登出」判斷**之後**：故閒置>35 分時 reverify 也會 session_expired、需完全重登（PIN+臉），符合兩階段。

## 解鎖端點（`app/auth/routes.py`）
`POST /auth/reverify`（PIN-only 同使用者解鎖）：
```python
@auth_bp.post("/reverify")
def reverify():
    uid = session.get("user_id")
    if not uid:
        return jsonify(status="not_logged_in"), 401
    user = User.query.filter_by(id=uid, active=True).filter(User.deleted_at.is_(None)).first()
    if user is None:
        session.clear()
        return jsonify(status="not_logged_in"), 401
    key = attempt_key()
    if check_locked(key) is not None:
        return jsonify(status="too_many_attempts", message="嘗試過多，請 30 分鐘後再試"), 429
    data = request.get_json(silent=True) or {}
    password = str(data.get("password") or "")
    if not user.check_password(password):
        record_failure(key, "reauth_wrong_password")
        return jsonify(status="wrong_password")
    clear_attempts(key)
    session["_last_request_at"] = int(time.time())   # 解鎖續期
    return jsonify(status="ok")
```
> 不發新 session（沿用現有）；只刷新續期。裝置閘（同機已核准）與地點閘（employee/manager 需本店 IP）在 before_request 照常先跑——off-site 的 employee/manager 連解鎖都不行（與地點閘一致）。

## 前端
- 全域處理 `reauth_required`（401）：新增 `app/static/js/reauth_lock.js`（比照 `location_block.js` 模式），提供 `reportIfReauthRequired(status, data)`；掛進 employee/manager 會走的 fetch wrapper（`admin_api.js` `req`、`expenses_api.js` `jsonFetch`、`mb_util.js` `postJSON`）。
- 觸發時顯示**全屏 PIN 鎖畫面**（6 位數字輸入，比照登入 PIN 樣式；**不含人臉**）：輸入 PIN → `POST /auth/reverify`：
  - `ok` → 移除鎖畫面，續用（可 reload 當前 pane 或提示「已解鎖」）。
  - `wrong_password` → 顯示「PIN 錯誤」留在鎖畫面。
  - `too_many_attempts`（429）→ 顯示鎖定訊息。
  - `not_logged_in`（401）→ 導回完整登入（session 已失效）。
- 效果：閒置>門檻後任一請求回 `reauth_required` → 立刻跳 PIN 鎖；正常使用（滑動續期）不觸發。重開 app 冷啟動也會在首個受管請求觸發鎖。

## 測試策略
- `tests/test_reauth_lock.py`（新）：
  - `_idle_gate`：閒置 < 門檻放行（滑動）；門檻 < 閒置 < 35 分 → `reauth_required` 401、session 未清、`_last_request_at` 未滑動；閒置 > 35 分 → `session_expired` 401、session 清。
  - `/auth/reverify`：無 session → 401 not_logged_in；PIN 對 → ok、`_last_request_at` 刷新（後續請求不再 reauth_required）；PIN 錯 → wrong_password 且記入鎖定（連錯達門檻 → 429）；鎖定中 → 429。
  - reverify 路徑在鎖定狀態可通過 `_idle_gate`（不被 reauth_required 擋）。
  - 豁免路徑（`/`、`/health` 等）不受影響。
- 既有測試不回歸：既有測試單一請求或設 `_last_request_at=now`，閒置 < 門檻，不觸發 reauth（確認基準綠）。前端純邏輯（PIN 格式）若抽 helper 再 node 測。

## 範圍外 / YAGNI
- 不做「回前台（visibilitychange）即時鎖」的前端加值（反應式 `reauth_required` 已足；未來可加）。
- 不做人臉重驗（PIN-only 快速解鎖即符合需求）。
- 不改 sw.js（離線不快取資料已足）。
- CSRF（Origin 檢查）為另案 P2-b③，不在本 spec。

## 介面 / 決策紀錄
- config `REAUTH_LOCK_SECONDS`（預設 300）。
- `_idle_gate` 二階段：短閒置→`reauth_required`（不清 session/不滑動）、長閒置→`session_expired`（清）。
- `POST /auth/reverify`：PIN-only 同使用者解鎖、錯誤記入 P2-b① 鎖定、成功刷新續期。
- 前端 `reauth_lock.js` + 掛 3 wrapper + PIN 鎖畫面。
- 決策：短門檻 5 分鐘（可調）／PIN-only 不用臉／後端強制／不改登出外層。
