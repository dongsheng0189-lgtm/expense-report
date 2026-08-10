from datetime import datetime, timezone
from app.extensions import db
from app.models import AuditLog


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
    db.session.add(AuditLog(
        expense_id=expense.id, actor_user_id=actor_user_id, action="edit",
        before_json=before, after_json=after, ts=ts,
    ))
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
    db.session.add(AuditLog(
        expense_id=expense.id, actor_user_id=actor_user_id, action="check",
        before_json=None, after_json={"status": "audited"},
        ts=datetime.now(timezone.utc),
    ))


def record_reconcile(expense, actor_user_id):
    db.session.add(AuditLog(
        expense_id=expense.id, actor_user_id=actor_user_id, action="reconcile",
        before_json=None, after_json={"status": "reconciled"},
        ts=datetime.now(timezone.utc),
    ))


def record_reject(expense, actor_user_id, reason):
    """要在改 status 之前呼叫，before_json 才記得到原狀態（audited 或 reconciled）。"""
    db.session.add(AuditLog(
        expense_id=expense.id, actor_user_id=actor_user_id, action="reject",
        before_json={"status": expense.status},
        after_json={"status": "rejected", "reason": reason},
        ts=datetime.now(timezone.utc),
    ))


def record_void(expense, actor_user_id):
    """主管作廢不需報帳的單。要在改 status 之前呼叫，before_json 才記得到原狀態。"""
    db.session.add(AuditLog(
        expense_id=expense.id, actor_user_id=actor_user_id, action="void",
        before_json={"status": expense.status},
        after_json={"status": "voided"},
        ts=datetime.now(timezone.utc),
    ))


def record_move_period(expense, actor_user_id, from_pid, to_pid):
    """會計手動把單挪到下一期的軌跡（跟 maybe_autoclose 的系統自動挪期區分開）。"""
    db.session.add(AuditLog(
        expense_id=expense.id, actor_user_id=actor_user_id, action="move_period",
        before_json={"period_id": from_pid}, after_json={"period_id": to_pid},
        ts=datetime.now(timezone.utc),
    ))
