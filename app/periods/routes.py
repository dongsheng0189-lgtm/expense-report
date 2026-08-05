from datetime import date, datetime, timedelta, timezone
from flask import request, jsonify
from app.extensions import db
from app.models import AccountingPeriod, Expense
from app.auth.decorators import role_required
from app.periods import period_bp
from app.periods.settings import get_close_day, get_lock_offset_hours, set_setting
from app.periods.service import lock_at_for, successor_bounds, effective_status


@period_bp.get("/")
@role_required("accountant", "super_admin")   # 會計 + 經理可看；給月份下拉／月報表選期用
def list_periods():
    now = datetime.now(timezone.utc)
    periods = AccountingPeriod.query.order_by(AccountingPeriod.start_date.desc()).all()
    out = [{
        "id": p.id,
        "label": p.label,
        "status": effective_status(p, now),   # open / closing / closed（衍生，不動 DB）
        "start_date": p.start_date.isoformat(),
        "end_date": p.end_date.isoformat(),
    } for p in periods]
    return jsonify(status="ok", periods=out)


@period_bp.get("/settings")
@role_required("accountant", "super_admin")   # 會計可改、經理唯讀 → 兩者皆可觀看
def get_settings():
    return jsonify(status="ok",
                    period_close_day=get_close_day(),
                    period_lock_offset_hours=get_lock_offset_hours())


@period_bp.patch("/settings")
@role_required("accountant")                  # 僅會計可編輯（經理唯讀）
def patch_settings():
    data = request.get_json(silent=True) or {}
    if "period_close_day" in data:
        try:
            d = int(data["period_close_day"])
        except (TypeError, ValueError):
            return jsonify(status="error", message="bad_close_day"), 400
        if not (1 <= d <= 28):
            return jsonify(status="error", message="bad_close_day"), 400
        set_setting("period_close_day", d)
    if "period_lock_offset_hours" in data:
        try:
            h = int(data["period_lock_offset_hours"])
        except (TypeError, ValueError):
            return jsonify(status="error", message="bad_offset"), 400
        if not (0 <= h <= 168):
            return jsonify(status="error", message="bad_offset"), 400
        set_setting("period_lock_offset_hours", h)
    db.session.commit()
    return jsonify(status="ok")


@period_bp.patch("/<int:pid>/end-date")
@role_required("accountant")                  # 農曆年調整：僅會計（經理唯讀）
def edit_end_date(pid):
    p = db.session.get(AccountingPeriod, pid)
    if p is None:
        return jsonify(status="error", message="not found"), 404
    if p.status == "closed":
        return jsonify(status="error", message="period_closed"), 409
    try:
        new_end = date.fromisoformat((request.get_json(silent=True) or {}).get("end_date", ""))
    except (TypeError, ValueError):
        return jsonify(status="error", message="bad_date"), 400
    if new_end < p.start_date:
        return jsonify(status="error", message="end_before_start"), 400

    offset = get_lock_offset_hours()
    close_day = get_close_day()
    p.end_date = new_end
    # 本期 lock_at 依新 end_date 重算（換期日=new_end+1 起算 offset）
    p.lock_at = lock_at_for(new_end + timedelta(days=1), offset)

    # 明確維護「下一期」，保證首尾相接、不留孤兒日、不與 canonical 重疊。
    nxt = (AccountingPeriod.query
           .filter(AccountingPeriod.start_date > p.start_date)
           .order_by(AccountingPeriod.start_date.asc()).first())
    if nxt is not None:
        if nxt.status == "closed":
            db.session.rollback()
            return jsonify(status="error", message="next_period_closed"), 409
        nxt.start_date = new_end + timedelta(days=1)
        nxt.lock_at = lock_at_for(nxt.end_date + timedelta(days=1), offset)
        if nxt.start_date > nxt.end_date:
            db.session.rollback()
            return jsonify(status="error", message="would_invert_next"), 400
    else:
        # 下一期還沒被建過 → 現在就建，讓 new_end 之後的日子有歸屬
        s, e, label = successor_bounds(p, close_day)
        nxt = AccountingPeriod(
            label=label, start_date=s, end_date=e,
            lock_at=lock_at_for(e + timedelta(days=1), offset), status="open")
        db.session.add(nxt)
    db.session.flush()                     # 新建的 nxt 先取得 id

    # 邊界移動後，把兩期之間的單依新邊界重新分派——期別必須跟著 business_date 走。
    # 不做的話 period_id 會與 business_date 不一致：縮短時，被砍掉那幾天的單仍掛在本期，
    # 本期一封月就被封月閘擋死（不能改、不能打勾、不能挪期），但畫面顯示的日期看起來
    # 明明還沒封月，完全無從理解（實際 prod 事故：8/4 送出的單在 8 月期縮到 8/3 後卡死）。
    # 延長時反向亦然，否則該回本期的單會算到下一期的月報。
    # business_date 為 NULL（draft/pending_ocr）的單 period_id 恆為 None，不會被選中。
    Expense.query.filter(Expense.period_id == p.id,
                         Expense.business_date > new_end
                         ).update({"period_id": nxt.id}, synchronize_session=False)
    Expense.query.filter(Expense.period_id == nxt.id,
                         Expense.business_date <= new_end
                         ).update({"period_id": p.id}, synchronize_session=False)
    db.session.commit()
    return jsonify(status="ok")
