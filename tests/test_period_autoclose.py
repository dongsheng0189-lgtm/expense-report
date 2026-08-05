from datetime import date, datetime, timezone, timedelta
from decimal import Decimal

from app.expenses.logic import TW_TZ
from app.extensions import db
from app.models import Expense, AccountingPeriod, Store, User
from app.periods.service import (get_or_create_period, maybe_autoclose,
                                 close_period_now, effective_status)


def _seed_store_user(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A店", code="A")
        db.session.add(s)
        db.session.commit()
        u = User(name="員工A", role="employee", store_id=s.id)
        u.set_password("0000")
        db.session.add(u)
        db.session.commit()
        return s.id, u.id


def _mk_expense(store_id, created_by, bd, status, period_id, amount=100):
    e = Expense(store_id=store_id, created_by=created_by, created_at=datetime.now(timezone.utc),
                business_date=bd, status=status, amount=Decimal(str(amount)), amount_parse_ok=True,
                period_id=period_id)
    db.session.add(e)
    db.session.flush()
    return e


def test_autoclose_moves_unsettled_leaves_settled(app):
    """封月：除已核銷/已作廢外一律挪到下一期（含主管未打勾的 submitted）。"""
    sid, uid = _seed_store_user(app)
    with app.app_context():
        jan = get_or_create_period(date(2026, 1, 15))
        db.session.commit()
        audited = _mk_expense(sid, uid, date(2026, 1, 20), "audited", jan.id)
        rejected = _mk_expense(sid, uid, date(2026, 1, 22), "rejected", jan.id)
        submitted = _mk_expense(sid, uid, date(2026, 1, 21), "submitted", jan.id)
        reconciled = _mk_expense(sid, uid, date(2026, 1, 23), "reconciled", jan.id)
        voided = _mk_expense(sid, uid, date(2026, 1, 24), "voided", jan.id)
        db.session.commit()

        now = jan.lock_at + timedelta(hours=1)
        closed = maybe_autoclose(jan, now)
        db.session.commit()

        assert closed is True
        assert jan.status == "closed"
        for e in (audited, rejected, submitted, reconciled, voided):
            db.session.refresh(e)
        assert audited.period_id != jan.id             # 挪到下一期
        assert rejected.period_id != jan.id            # 挪到下一期
        assert submitted.period_id != jan.id           # 未打勾也跟著滾（本次變更）
        assert audited.period_id == rejected.period_id == submitted.period_id
        assert reconciled.period_id == jan.id          # 已核銷＝已定案，留原期
        assert voided.period_id == jan.id              # 已作廢，留原期
        nxt = db.session.get(AccountingPeriod, submitted.period_id)
        assert nxt.start_date == date(2026, 2, 1)
        assert nxt.status == "open"
        # 只改期別，單據事實不動
        assert submitted.business_date == date(2026, 1, 21)


def test_manual_close_also_moves_submitted(app):
    """會計提前手動封月走同一條 _do_close，未打勾的單一樣要挪。"""
    sid, uid = _seed_store_user(app)
    with app.app_context():
        jan = get_or_create_period(date(2026, 1, 15))
        db.session.commit()
        submitted = _mk_expense(sid, uid, date(2026, 1, 21), "submitted", jan.id)
        reconciled = _mk_expense(sid, uid, date(2026, 1, 23), "reconciled", jan.id)
        db.session.commit()

        # 期間已結束但還沒到 lock_at＝寬限期(closing)，才可提前手動封
        now = datetime(2026, 2, 1, 6, 0, tzinfo=TW_TZ).astimezone(timezone.utc)
        assert effective_status(jan, now) == "closing"
        assert close_period_now(jan, now, closed_by=uid) is True
        db.session.commit()

        db.session.refresh(submitted)
        db.session.refresh(reconciled)
        assert submitted.period_id != jan.id
        assert reconciled.period_id == jan.id
        assert jan.closed_by == uid


def test_close_rolls_forward_when_next_period_already_closed(app):
    """下一期本身也已封月時，往後找第一個未封月的期，不把單留在剛封的期。

    月結是被動翻轉的（有人碰到才 flip DB），所以「後面的期比前面的期先被封」是
    真的會發生的操作順序——例如會計在月報表月份下拉先點了較後面的月份。舊行為在
    這種情況下選擇不搬，那批單就卡死在剛封的期（不能改/不能打勾/不能挪期）。
    """
    sid, uid = _seed_store_user(app)
    with app.app_context():
        jan = get_or_create_period(date(2026, 1, 15))
        feb = get_or_create_period(date(2026, 2, 15))
        feb.status = "closed"
        db.session.commit()
        jan_id, feb_id = jan.id, feb.id
        submitted = _mk_expense(sid, uid, date(2026, 1, 21), "submitted", jan.id)
        db.session.commit()

        now = jan.lock_at + timedelta(hours=1)
        assert maybe_autoclose(jan, now) is True
        db.session.commit()

        db.session.refresh(submitted)
        assert submitted.period_id not in (jan_id, feb_id)   # 跳過已封的 feb
        mar = db.session.get(AccountingPeriod, submitted.period_id)
        assert mar.label == "2026-03"
        assert mar.status == "open"


def test_autoclose_idempotent_and_time_gated(app):
    with app.app_context():
        db.create_all()
        jan = get_or_create_period(date(2026, 1, 15))
        db.session.commit()
        before = jan.lock_at - timedelta(hours=1)
        assert maybe_autoclose(jan, before) is False   # 還沒到鎖定時刻
        assert jan.status == "open"
        after = jan.lock_at + timedelta(hours=1)
        assert maybe_autoclose(jan, after) is True
        db.session.commit()
        assert jan.status == "closed"
        assert maybe_autoclose(jan, after) is False     # 已封，不重複
