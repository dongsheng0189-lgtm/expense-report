from calendar import monthrange
from datetime import date, datetime, timedelta, timezone

from app.expenses.logic import TW_TZ
from app.extensions import db
from app.models import AccountingPeriod, Expense
from app.periods.settings import get_close_day, get_lock_offset_hours


def _aware_utc(dt):
    """SQLite 存 DateTime(timezone=True) 讀回會變 naive；補回 UTC 才能跟
    tz-aware 的 now_utc 比較（同一個坑在 app/expenses/logic.py 等模組也有）。"""
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _clamped(year, month, day):
    """該月第 day 天；月份不足（如 2/31）clamp 到月底。"""
    last = monthrange(year, month)[1]
    return date(year, month, min(day, last))


def _add_month(year, month):
    return (year + 1, 1) if month == 12 else (year, month + 1)


def _sub_month(year, month):
    return (year - 1, 12) if month == 1 else (year, month - 1)


def _period_start(d, close_day):
    """d 所屬期間起始（<= d 的最近換期日）。"""
    this_month = _clamped(d.year, d.month, close_day)
    if d >= this_month:
        return this_month
    y, m = _sub_month(d.year, d.month)
    return _clamped(y, m, close_day)


def canonical_bounds(d, close_day):
    start = _period_start(d, close_day)
    ny, nm = _add_month(start.year, start.month)
    next_start = _clamped(ny, nm, close_day)
    return start, next_start - timedelta(days=1)


def lock_at_for(next_start, offset_hours):
    local_midnight = datetime(next_start.year, next_start.month, next_start.day,
                              tzinfo=TW_TZ)
    return (local_midnight + timedelta(hours=offset_hours)).astimezone(timezone.utc)


def label_for(start):
    return f"{start.year:04d}-{start.month:02d}"


def get_or_create_period(business_date):
    p = (AccountingPeriod.query
         .filter(AccountingPeriod.start_date <= business_date,
                 AccountingPeriod.end_date >= business_date)
         .first())
    if p is not None:
        return p

    close_day = get_close_day()
    start, end = canonical_bounds(business_date, close_day)

    # 尊重既有相鄰期：經理可能手動延長過上一期 end_date，順延起始避免重疊/留洞。
    prev = (AccountingPeriod.query
            .filter(AccountingPeriod.start_date < start)
            .order_by(AccountingPeriod.start_date.desc())
            .first())
    if prev is not None and prev.end_date >= start:
        start = prev.end_date + timedelta(days=1)

    next_start = end + timedelta(days=1)
    p = AccountingPeriod(
        label=label_for(start), start_date=start, end_date=end,
        lock_at=lock_at_for(next_start, get_lock_offset_hours()), status="open")
    db.session.add(p)
    db.session.flush()
    return p


def settlement_period_for(shift_date, now_utc):
    """結班帳務日該落的期：帳務日所屬期；若該期已封月（effective_status==closed），
    順延到下一個未封月的期（＝『剩下的合併下一個月』），避免單子卡在已封月的期。
    未來期（start > 今天）effective_status 一律 open，故正常一跳內終止；hops 上限只是
    防禦性保險。"""
    p = get_or_create_period(shift_date)
    hops = 0
    while p is not None and effective_status(p, now_utc) == "closed" and hops < 12:
        p = get_or_create_period(p.end_date + timedelta(days=1))
        hops += 1
    return p


def successor_bounds(period, close_day):
    """period 之後那一期（下一標籤月）的 (start, end, label)。
    start 接在 period.end_date+1；標籤月＝period.label 月 +1（權威，不看 start_date，
    因為調整後 start_date 可能落在上一個日曆月而算錯月份）。"""
    y, m = int(period.label[:4]), int(period.label[5:7])
    ny, nm = _add_month(y, m)          # 下一標籤月
    ny2, nm2 = _add_month(ny, nm)      # 再下個月，用來算 end 邊界
    start = period.end_date + timedelta(days=1)
    end = _clamped(ny2, nm2, close_day) - timedelta(days=1)
    return start, end, f"{ny:04d}-{nm:02d}"


def effective_status(period, now_utc):
    if period.status == "closed":
        return "closed"
    today_tw = now_utc.astimezone(TW_TZ).date()
    if today_tw <= period.end_date:
        return "open"
    # 寬限期已過 lock_at 即視為 closed（時間到即鎖，不等 maybe_autoclose 真正 flip DB）——
    # DB 欄位翻轉只在真的被碰觸（pending/reports 查看該期）時才發生，若只靠 period.status
    # 判斷，一個剛過鎖定時刻但還沒被任何人碰過的「上一期」會一直讀成 closing，寫入閘形同虛設。
    if _aware_utc(now_utc) >= _aware_utc(period.lock_at):
        return "closed"
    return "closing"


def is_period_closed(period_id, now_utc):
    """寫入閘：period_id 為 None（單子還沒歸期）一律不擋。"""
    if period_id is None:
        return False
    p = db.session.get(AccountingPeriod, period_id)
    if p is None:
        return False
    return effective_status(p, now_utc) == "closed"


def _do_close(period, now_utc, closed_by=None):
    """封月核心：條件更新設 closed（+ closed_by）並把**未定案**的單挪到下一期——
    除了 reconciled（已核銷，本期正式入帳）與 voided（已作廢）之外一律挪走，含主管
    還沒打勾的 submitted。封月＝把已定案的帳定版，沒定案的往後推繼續處理，單子不會
    卡死在已封月的期（舊行為讓 submitted 留原期，之後既不能打勾也不能挪期）。
    採反向列舉：日後新增狀態預設「跟著滾」而非「卡死」，失敗方向較安全。
    draft/pending_ocr 的 period_id 恆為 None（送出才指派期別），不受影響。
    以條件更新確保多個呼叫者（多個 worker，或系統自動封月與會計提前手動封月）同時碰到
    時只有一個真的封月。回傳這次呼叫是否真的封了月。不自行 commit，交由呼叫端。"""
    updated = (AccountingPeriod.query
               .filter(AccountingPeriod.id == period.id,
                       AccountingPeriod.status != "closed")
               .update({"status": "closed", "closed_at": now_utc, "closed_by": closed_by},
                       synchronize_session=False))
    if not updated:
        return False

    # 下一期本身也已封月時往後找第一個未封月的期（roll-forward），與結班
    # settlement_period_for 同一套規則——月結是被動翻轉的（有人碰到該期才 flip DB），
    # 「後面的期比前面的期先被封」是真的會發生的操作順序（例如會計在月報表月份下拉
    # 先點了較後面的月份）。若在那種情況下放棄搬移，這批單就卡死在剛封的期：不能改、
    # 不能打勾、也不能挪期，畫面上卻看不出原因。
    nxt = settlement_period_for(period.end_date + timedelta(days=1), now_utc)
    if nxt is not None and effective_status(nxt, now_utc) != "closed":
        (Expense.query
         .filter(Expense.period_id == period.id,
                 Expense.status.notin_(("reconciled", "voided")))
         .update({"period_id": nxt.id}, synchronize_session=False))
    db.session.refresh(period)
    return True


def maybe_autoclose(period, now_utc):
    """碰觸即檢查：若該期已過鎖定時刻且尚未封月，封月並把未定案的單（除 reconciled/voided
    外，含 submitted）挪到下一期。自動封月是系統動作、無 actor（closed_by=None），故不寫單據級
    audit_log（挪期由 period_id 現值 + 該期 closed_at 可追溯；move_period 的軌跡留給
    會計手動挪期的 Task 10）。不自行 commit，交由呼叫端。"""
    if period.status == "closed" or _aware_utc(now_utc) < _aware_utc(period.lock_at):
        return False
    return _do_close(period, now_utc)


def autoclose_expense_period(expense, now_utc):
    """碰到單就順手檢查它所屬的期該不該自動封月；封了的話這張單會被挪到下一期。

    月結是被動翻轉的（沒有排程，有人碰到該期才 flip DB），而原本的觸發點只有會計/經理
    的頁面（/reports/monthly、/reconcile/pending）。主管通常是早上第一個開 app 的人，
    卻沒有任何主管端路徑會觸發挪期 → 過了鎖定時刻但還沒人碰過那期時，主管打勾會撞到
    period_closed 而且無法自救，只能等會計開頁面。未打勾的單本來就不屬於這期（封月時
    一律挪走），不該卡在這個空窗期。

    回傳是否真的封了月。不自行 commit，交由呼叫端。"""
    if expense is None or expense.period_id is None:
        return False
    p = db.session.get(AccountingPeriod, expense.period_id)
    if p is None or not maybe_autoclose(p, now_utc):
        return False
    # _do_close 的挪期是 bulk update（synchronize_session=False），session 裡的 expense
    # 還是舊的 period_id，要重讀才看得到挪過去的新期。
    db.session.refresh(expense)
    return True


def close_period_now(period, now_utc, closed_by):
    """會計提前封月：限期間已結束（寬限期 closing）才可封。封月時未定案的單（除
    reconciled/voided 外，含 submitted）挪到下一期，與自動封月一致。
    open（進行中）不可封——會把該期剩餘日的單卡死（那些日子仍 canonically 屬本期），
    要提早鎖請先調 end_date 讓期間進入寬限期（Task 15）。"""
    if effective_status(period, now_utc) != "closing":
        return False
    return _do_close(period, now_utc, closed_by=closed_by)


def backfill_periods():
    """對所有 period_id 為 None 且 business_date 已知的既有單，依 business_date
    指派 period_id。冪等（無待補單時回 0）。不自行 commit，交由呼叫端。"""
    rows = (Expense.query
            .filter(Expense.period_id.is_(None),
                    Expense.business_date.isnot(None))
            .all())
    for e in rows:
        e.period_id = get_or_create_period(e.business_date).id
    return len(rows)
