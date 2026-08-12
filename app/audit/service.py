from datetime import datetime, timezone, timedelta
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


def _pending(store_id):
    # 待打勾＝主管還沒處理的單。條件刻意跟 /audit/pending（app/audit/routes.py:pending）
    # 用同一組 status（submitted/rejected），這樣主管看到的「待打勾 N 筆」永遠等於待稽核
    # 清單的筆數，方便對帳；也不查 handover_id——這些單還沒被打勾，本來就沒有班別可歸。
    rows = (Expense.query
            .filter_by(store_id=store_id)
            .filter(Expense.status.in_(["submitted", "rejected"])).all())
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
    pending_block = None
    if include_open:
        s, c = _sum(store_id, None)
        open_block = {"subtotal": s, "count": c}
        day_total += s
        # pending 只在看「當前班」時有意義；查歷史結班日（before_id 有值）的待打勾沒有
        # 意義（那些單本來就不屬於任何已結的班），保留 pending=None 讓前端知道「不適用」，
        # 跟 open 恆為 0 的情況區分開來。
        ps, pc = _pending(store_id)
        pending_block = {"subtotal": ps, "count": pc}
    return {"intervals": intervals, "open": open_block, "day_total": day_total,
            "pending": pending_block}


_TW = timezone(timedelta(hours=8))


def _tw_date(dt):
    """UTC（SQLite 讀回可能 naive）→台灣日期。"""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(_TW).date()


def last_handover_for_business_date(store_id, business_date):
    """該帳務日的**結班**（type='day'）；回 None＝那一班還沒結。

    帳務日↔結班的對應＝『台灣日期(closed_at) − 1 天』（與 list_business_days 同一套規則，
    見 2026-07-31 的修正），所以反推：closed_at 要落在「帳務日 +1 天」那個台灣日曆日內。
    用 UTC 區間 filter 而不是全撈回來再 loop：台灣沒有日光節約（固定 UTC+8），台灣日→UTC
    區間是精確換算不會有邊界誤差；讓 DB 端就收窄，且 closed_at 不論存成 naive UTC（SQLite）
    或 aware UTC（Postgres）比較結果都一致（同 audit_logs() 既有的時間區間查法）。

    ⚠️ **只找 type='day'**：營業日的邊界只由結班切（見 list_business_days），結班之後再按的
    交班已經屬於**下一個營業日的當前班**。少了這個條件，主管在結班後又交班、再補建前一天的
    單，就會掛到那次交班而跑到隔天去（2026-08-12 真機踩到：12 號下午結班歸 11 號，之後交了
    一次班，補建的 11 號單子打勾後出現在 12 號、11 號反而看不到）。
    同一個帳務日若結了兩次班（早班/晚班都按結班），仍取最後一次。"""
    if business_date is None:
        return None
    close_day = business_date + timedelta(days=1)
    start = datetime(close_day.year, close_day.month, close_day.day,
                     tzinfo=_TW).astimezone(timezone.utc)
    end = start + timedelta(days=1)
    return (Handover.query
            .filter(Handover.store_id == store_id,
                    Handover.type == "day",
                    Handover.closed_at >= start, Handover.closed_at < end)
            .order_by(Handover.closed_at.desc(), Handover.id.desc())
            .first())


def list_business_days(store_id):
    """營業日班次區間清單（新到舊）。每項 {"date","before_id"}；before_id=None＝current。
    以 type='day' handover 切區間：
    - 已結班的區間 label＝『該次結班台灣日期 −1 天』（＝按下結班當下歸前一天；
      使用者一律早上結昨天到今早的整批，故該批算前一天。跳過某天沒結班時，這次
      結班仍算前一天，不看上一次結班是哪天，也不用最早單子的 business_date）。
    - current（尚未結班）區間 label＝最後一次結班的台灣日期（＝今天這班；史上從未
      結班則＝今天 TW）。"""
    closes = (Handover.query
              .filter_by(store_id=store_id, type="day")
              .order_by(Handover.closed_at.asc(), Handover.id.asc()).all())
    out = []
    prev = None
    for h in closes:
        d = _tw_date(h.closed_at)
        if d is not None:
            out.append({"date": (d - timedelta(days=1)).isoformat(), "before_id": h.id})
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
