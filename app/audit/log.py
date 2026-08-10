from datetime import datetime, timezone
from app.extensions import db
from app.models import AuditLog, User


def _actor_role(actor_user_id):
    """取 actor **寫入這筆 log 當下**的角色，固化進 AuditLog.actor_role。

    ⚠️ 這不違反本專案「用明確欄位標記、不看建立者角色」的鐵律，而正是那條鐵律的正解。
    鐵律禁止的是「事後判斷時去查 actor **現在**的角色」——角色會變（先前發生過
    「會計角色改掉後自建單判斷失準」的事故），那會讓已發生的歷史軌跡顯示隨帳號角色
    變動而改變。這裡查的是寫入當下的角色、當場寫成欄位，與 action 一樣是**不變的
    歷史事實**；之後把這個人改成別的角色，不會回頭改動任何一筆既有軌跡。
    ⇒ 請不要把匿名判斷改回「顯示時查 User.role」，那才是踩鐵律。

    只在這一支查，六個 record_* helper 不各自查一次；同一個 session 內
    db.session.get 走 identity map，actor 通常已在 session 裡、連 SQL 都不會多發。
    """
    u = db.session.get(User, actor_user_id) if actor_user_id is not None else None
    return u.role if u is not None else None


# 會計動作的匿名判斷（§1c／§1d）：單據歷程（/expenses/<id>/logs）與操作記錄（/audit/logs）
# 共用同一支，兩邊行為必須完全一致——才不會出現「單據歷程藏起來、操作記錄卻補回姓名」
# 這種主管/經理繞去操作記錄分頁就能反推是哪個會計處理的漏洞（§1d 就是在補這個洞）。
# 改看 AuditLog.actor_role —— 寫入 log 當下固化的角色，與 action 一樣是不變的歷史事實
# （**不是**查 actor 現在的角色：角色會變，事後查現在角色會讓已發生的歷史軌跡顯示隨帳號
# 角色變動而改變，先前發生過「會計角色改掉後自建單判斷失準」的事故，同一個坑不能再踩；
# 詳細理由見上面 _actor_role 的說明）。
# 下面這組動作清單**只用於 actor_role IS NULL 的既有 log**（本欄位之前寫的，無從得知當時
# 角色），讓舊資料維持 §1b 的行為、不會有任何一列從匿名變回顯示姓名。新資料一律走 actor_role。
# 為什麼不繼續用動作清單：會計改金額/分類走的是 action="edit"（app/reconcile/routes.py edit()），
# 而 edit 同時也是主管/員工的動作，把它加進清單會連主管自己的姓名一起蓋掉。
_ACCOUNTANT_LOG_ACTIONS = {"reject", "reconcile", "move_period"}


def _hide_log_actor(row):
    """是否隱藏這筆 log 的 actor 姓名：會計的動作一律匿名——只匿名退回不夠，主管/經理
    看到核銷/改金額那幾列帶著會計姓名，還是能反推出是哪個會計處理的。
    §1d 使用者裁決：操作記錄（/audit/logs）比照辦理，且不分呼叫者角色（連 super_admin
    也看不到）——App 裡沒有任何畫面該讓人反推出是哪個會計處理的，資料本身沒少，
    真要追責查 AuditLog.actor_user_id 即可。
    在後端就不給名字，姓名根本不離開伺服器，比前端隱藏安全。"""
    if row.actor_role == "accountant":
        return True
    return row.actor_role is None and row.action in _ACCOUNTANT_LOG_ACTIONS


def _add_log(expense_id, actor_user_id, action, before_json, after_json, ts):
    """本模組所有 AuditLog 的唯一建立點——一律補上 actor_role，
    新增動作時走這支就不會漏記（見 _actor_role 的說明）。"""
    db.session.add(AuditLog(
        expense_id=expense_id, actor_user_id=actor_user_id, action=action,
        actor_role=_actor_role(actor_user_id),
        before_json=before_json, after_json=after_json, ts=ts,
    ))


def log_changes(before, after, cat_names):
    """比對一筆 edit 的 before/after，回改動內容 [{field, from, to}]（供軌跡/操作記錄顯示 A→B）。
    分類轉名稱；check 等 before=None → 回空。"""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return []
    out = []
    if before.get("amount") != after.get("amount"):
        out.append({"field": "金額", "from": before.get("amount"), "to": after.get("amount")})
    if before.get("category_id") != after.get("category_id"):
        out.append({"field": "分類",
                    "from": cat_names.get(before.get("category_id")),
                    "to": cat_names.get(after.get("category_id"))})
    if before.get("note") != after.get("note"):
        out.append({"field": "備註", "from": before.get("note"), "to": after.get("note")})
    if before.get("summary") != after.get("summary"):
        out.append({"field": "摘要", "from": before.get("summary"), "to": after.get("summary")})
    return out


def _amt_cat(expense, include_summary=False):
    d = {
        "amount": float(expense.amount) if expense.amount is not None else None,
        "category_id": expense.category_id,
        "note": expense.note,
    }
    if include_summary:
        d["summary"] = expense.summary
    return d


def snapshot(expense, include_summary=False):
    """在改動前呼叫，取金額/分類/備註快照。include_summary=True 才一併納入摘要——
    目前只有主管稽核（app/audit/routes.py edit()）改摘要要留軌跡；員工在送出前改草稿摘要
    （修正 OCR 辨識結果）不算需要軌跡的動作，維持原行為（見 test_expense_audit_log.py
    test_employee_patch_summary_only_no_log），呼叫端不指定就跟以前一樣不含摘要。"""
    return _amt_cat(expense, include_summary=include_summary)


def log_edit_if_changed(expense, actor_user_id, before, include_summary=False):
    """before 為改動前 snapshot；與現值不同才寫一筆 edit，軌跡完整看得到。
    include_summary 要跟產生 before 時的 snapshot() 呼叫一致，否則 before/after 的
    key 對不上，會被誤判成「有改動」或漏抓真正的改動。
    回傳值＝金額/分類是否有變動——只有這個才算「主管改過金額/分類」，
    單純改備註/摘要不算，不能牽動 last_modified_fields／is_modified_by_manager，
    不然主管稽核清單的「主管改」標籤/燈號會被備註/摘要改動誤觸發。"""
    after = _amt_cat(expense, include_summary=include_summary)
    if after == before:
        return False
    ts = datetime.now(timezone.utc)
    _add_log(expense.id, actor_user_id, "edit", before, after, ts)
    changed = []
    if after["amount"] != before["amount"]:
        changed.append("amount")
    if after["category_id"] != before["category_id"]:
        changed.append("category")
    if changed:
        # 累積「曾被改過的欄位」聯集：分類/金額常分兩次 PATCH 送出，
        # 只記最後一次會漏標先改的欄位。順序保留 amount 在前。
        existing = expense.last_modified_fields.split(",") if expense.last_modified_fields else []
        merged = [f for f in ("amount", "category") if f in existing or f in changed]
        expense.last_modified_by = actor_user_id
        expense.last_modified_at = ts
        expense.last_modified_fields = ",".join(merged)
    return bool(changed)


def record_check(expense, actor_user_id):
    _add_log(expense.id, actor_user_id, "check",
             None, {"status": "audited"}, datetime.now(timezone.utc))


def record_reconcile(expense, actor_user_id):
    _add_log(expense.id, actor_user_id, "reconcile",
             None, {"status": "reconciled"}, datetime.now(timezone.utc))


def record_reject(expense, actor_user_id, reason):
    """要在改 status 之前呼叫，before_json 才記得到原狀態（audited 或 reconciled）。"""
    _add_log(expense.id, actor_user_id, "reject",
             {"status": expense.status}, {"status": "rejected", "reason": reason},
             datetime.now(timezone.utc))


def record_void(expense, actor_user_id):
    """主管作廢不需報帳的單。要在改 status 之前呼叫，before_json 才記得到原狀態。"""
    _add_log(expense.id, actor_user_id, "void",
             {"status": expense.status}, {"status": "voided"},
             datetime.now(timezone.utc))


def record_move_period(expense, actor_user_id, from_pid, to_pid):
    """會計手動把單挪到下一期的軌跡（跟 maybe_autoclose 的系統自動挪期區分開）。"""
    _add_log(expense.id, actor_user_id, "move_period",
             {"period_id": from_pid}, {"period_id": to_pid},
             datetime.now(timezone.utc))
