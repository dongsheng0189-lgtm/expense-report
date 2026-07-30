from datetime import datetime, timezone, timedelta
from sqlalchemy import func
from app.extensions import db
from app.models import Expense, Handover
from app.expenses.logic import iso_utc


def _sum(store_id, handover_id):
    # audited_at IS NOT NULL＝真的經過主管打勾（/audit/<id>/check）。會計自建的 manual 單
    # 沒有這個時間戳，且永遠不會被交班掃描收編（handover_id 恆為 NULL），所以若不排除，
    # 它會永久灌進 open 小計與 day_total，且沒有任何操作能把它清掉。
    # 主管端彙整＝「這幾班門市花了多少」，manual 是會計自己補的帳，不屬於任何班別。
    rows = (Expense.query
            .filter_by(store_id=store_id, handover_id=handover_id)
            .filter(Expense.status.in_(Expense.CHECKED_STATUSES),
                    Expense.audited_at.isnot(None)).all())
    subtotal = sum(float(x.amount) for x in rows if x.amount is not None)
    return subtotal, len(rows)


def compute_summary(store_id, before_id=None):
    """當前稽核日（before_id=None）或指定結班日的分區間彙整。"""
    if before_id is None:
        last_day = (Handover.query
                    .filter_by(store_id=store_id, type="day")
                    .order_by(Handover.closed_at.desc(), Handover.id.desc()).first())
        lower = last_day.closed_at if last_day else None
        q = Handover.query.filter_by(store_id=store_id)
        if lower is not None:
            q = q.filter(Handover.closed_at > lower)
        handovers = q.order_by(Handover.closed_at.asc(), Handover.id.asc()).all()
        include_open = True
    else:
        end = db.session.get(Handover, before_id)
        prev = (Handover.query
                .filter(Handover.store_id == store_id, Handover.type == "day",
                        Handover.closed_at < end.closed_at)
                .order_by(Handover.closed_at.desc(), Handover.id.desc()).first())
        q = Handover.query.filter(Handover.store_id == store_id,
                                  Handover.closed_at <= end.closed_at)
        if prev is not None:
            q = q.filter(Handover.closed_at > prev.closed_at)
        handovers = q.order_by(Handover.closed_at.asc(), Handover.id.asc()).all()
        include_open = False

    intervals = []
    day_total = 0.0
    for i, h in enumerate(handovers, start=1):
        subtotal, count = _sum(store_id, h.id)
        intervals.append({"handover_id": h.id, "type": h.type, "seq": i,
                          "closed_at": iso_utc(h.closed_at), "subtotal": subtotal,
                          "count": count})
        day_total += subtotal

    open_block = {"subtotal": 0.0, "count": 0}
    if include_open:
        s, c = _sum(store_id, None)
        open_block = {"subtotal": s, "count": c}
        day_total += s
    return {"intervals": intervals, "open": open_block, "day_total": day_total}


_TW = timezone(timedelta(hours=8))


def _tw_date(dt):
    """UTC（SQLite 讀回可能 naive）→台灣日期。"""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(_TW).date()


def _first_interval_label(store_id, first_close):
    """首個區間（史上第一次結班之前）label：該區間最早已打勾單的 business_date；
    無單則 fallback 用結班當天台灣日期。區間＝所有 closed_at <= first_close 的 handover。"""
    hids = [h.id for h in
            Handover.query.filter(Handover.store_id == store_id,
                                  Handover.closed_at <= first_close.closed_at).all()]
    d = None
    if hids:
        d = (db.session.query(func.min(Expense.business_date))
             .filter(Expense.store_id == store_id,
                     Expense.handover_id.in_(hids),
                     Expense.status.in_(Expense.CHECKED_STATUSES),
                     Expense.audited_at.isnot(None)).scalar())
    return d or _tw_date(first_close.closed_at)


def list_business_days(store_id):
    """營業日班次區間清單（新到舊）。每項 {"date","before_id"}；before_id=None＝current。
    以 type='day' handover 切區間，label＝上一次結班的台灣日期。"""
    closes = (Handover.query
              .filter_by(store_id=store_id, type="day")
              .order_by(Handover.closed_at.asc(), Handover.id.asc()).all())
    out = []
    prev = None
    for h in closes:
        label = _first_interval_label(store_id, h) if prev is None else _tw_date(prev.closed_at)
        if label is not None:
            out.append({"date": label.isoformat(), "before_id": h.id})
        prev = h
    cur_label = _tw_date(prev.closed_at) if prev is not None else _tw_date(datetime.now(timezone.utc))
    out.append({"date": cur_label.isoformat(), "before_id": None})
    out.sort(key=lambda x: x["date"], reverse=True)
    return out


def day_shifts(store_id, date_str):
    """date_str 對應到 list_business_days 中 date 相符的區間（可能多個，合併），
    回班次結構（不含 items；items 由 route 補、需 storage/序列化）。"""
    matches = [b for b in list_business_days(store_id) if b["date"] == date_str]
    shifts = []
    for m in matches:
        summ = compute_summary(store_id, before_id=m["before_id"])
        shifts.extend(summ["intervals"])
        if m["before_id"] is None and summ["open"]["count"]:
            shifts.append({"handover_id": None, "type": "open", "seq": None,
                           "closed_at": None,
                           "subtotal": summ["open"]["subtotal"],
                           "count": summ["open"]["count"]})
    shifts = [s for s in shifts if s["count"] > 0]
    shifts.sort(key=lambda s: (s["closed_at"] is None, s["closed_at"] or ""))
    seq = 0
    for s in shifts:
        if s["handover_id"] is not None:
            seq += 1
            s["seq"] = seq
    return {"date": date_str,
            "shifts": shifts,
            "total": sum(s["subtotal"] for s in shifts),
            "count": sum(s["count"] for s in shifts)}
