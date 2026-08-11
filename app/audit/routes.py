from datetime import datetime, timezone, timedelta, date
from flask import request, jsonify
from app.extensions import db
from app.models import Expense, Store, Handover, User, Category, AuditLog
from app.models.user import display_name
from app.auth.decorators import current_user, role_required
from app.expenses.tasks import _valid_category_id
from app.expenses.logic import iso_utc, format_doc_no
from app.expenses.amount import parse_amount
from app.expenses.note import validate_note
from app.storage.r2 import get_storage
from app.audit import audit_bp
from app.audit.log import (snapshot, log_edit_if_changed, record_check, record_void,
                           log_changes, _hide_log_actor)
from app.audit.service import compute_summary, last_handover_for_business_date
from app.audit.serialize import serialize_audit_item
# is_period_closed 用 local import（見 check()），避免 app.periods.service 頂層
# import app.expenses.logic 觸發的循環引用（app.expenses → app.audit → app.periods）。

_TW = timezone(timedelta(hours=8))


def _scope_store_id(from_body=False):
    """回 (store_id, error)。manager→本店；super_admin→需帶 store_id（GET 讀 query、POST 讀 body）。"""
    actor = current_user()
    if actor.role == "manager":
        return actor.store_id, None
    # super_admin
    if from_body:
        raw = (request.get_json(silent=True) or {}).get("store_id")
    else:
        raw = request.args.get("store_id")
    try:
        sid = int(raw)
    except (TypeError, ValueError):
        return None, (jsonify(status="error", message="store_id required"), 400)
    if db.session.get(Store, sid) is None:
        return None, (jsonify(status="error", message="store not found"), 400)
    return sid, None


@audit_bp.get("/pending")
@role_required("manager", "super_admin")
def pending():
    store_id, err = _scope_store_id()
    if err:
        return err
    rows = (Expense.query
            .filter(Expense.store_id == store_id, Expense.status.in_(["submitted", "rejected"]))
            .order_by(Expense.business_date.asc(), Expense.submitted_at.asc())
            .all())
    storage = get_storage()
    groups = {}
    for e in rows:
        key = e.business_date.isoformat() if e.business_date else "none"
        groups.setdefault(key, []).append(e)
    out = []
    for bd in sorted(groups):
        items = groups[bd]
        subtotal = sum(float(x.amount) for x in items if x.amount is not None)
        names, cats, log_ids = _audit_maps(items)
        out.append({
            "business_date": bd, "subtotal": subtotal,
            "items": [serialize_audit_item(x, storage, names, cats, log_ids) for x in items],
        })
    return jsonify(status="ok", groups=out)


@audit_bp.get("/overdue")
@role_required("manager", "super_admin")
def overdue():
    from app.expenses.logic import compute_business_date
    store_id, err = _scope_store_id()
    if err:
        return err
    today_bd = compute_business_date(datetime.now(timezone.utc))
    rows = (Expense.query
            .filter(Expense.store_id == store_id,
                    Expense.status == "submitted",
                    Expense.business_date < today_bd)
            .order_by(Expense.business_date.asc()).all())
    oldest = rows[0].business_date.isoformat() if rows else None
    return jsonify(status="ok", count=len(rows), oldest_business_date=oldest)


def _audit_maps(expenses):
    uids = {e.audited_by for e in expenses if e.audited_by}
    uids |= {e.created_by for e in expenses}
    uids |= {e.last_modified_by for e in expenses if e.last_modified_by}
    cids = {e.category_id for e in expenses if e.category_id}
    names = {u.id: display_name(u) for u in User.query.filter(User.id.in_(uids)).all()} if uids else {}
    cats = {c.id: c.name for c in Category.query.filter(Category.id.in_(cids)).all()} if cids else {}
    # 哪些單有 AuditLog（含純改備註那種不會動 last_modified_at 的）——軌跡按鈕要不要顯示靠這個判斷。
    # 一定要套保留期濾網（與 /expenses/<id>/logs 用同一支 retention_cutoff），否則會出現
    # 「按鈕顯示可點、按下去卻是空的」：AuditLog 超過保留期後查詢端立刻濾掉，但真刪是機會式
    # 節流跑的，兩者之間有空窗，資料還在 DB 裡但已經查不到。
    from app.audit.retention import retention_cutoff
    cutoff = retention_cutoff(datetime.now(timezone.utc))
    eids = [e.id for e in expenses]
    log_ids = ({r[0] for r in db.session.query(AuditLog.expense_id)
               .filter(AuditLog.expense_id.in_(eids), AuditLog.ts >= cutoff)
               .distinct().all()}
               if eids else set())
    return names, cats, log_ids


def _load_in_scope(eid, store_id):
    e = db.session.get(Expense, eid)
    if e is None:
        return None, (jsonify(status="error", message="not found"), 404)
    if e.store_id != store_id:
        return None, (jsonify(status="error", message="forbidden"), 403)
    return e, None


@audit_bp.patch("/<int:eid>")
@role_required("manager", "super_admin")
def edit(eid):
    store_id, err = _scope_store_id()
    if err:
        return err
    e, err = _load_in_scope(eid, store_id)
    if err:
        return err
    if e.status not in ("submitted", "rejected"):
        return jsonify(status="error", message="not editable"), 409
    from app.periods.service import is_period_closed, autoclose_expense_period
    now = datetime.now(timezone.utc)
    # 碰到就順手封月：過了鎖定時刻但還沒被翻的期，就地封月並把這張未定案的單挪到下一期，
    # 主管才不會卡在「等會計開頁面」的空窗期（前端打勾會先送這個 PATCH，擋在這裡會顯示
    # 「金額/分類/備註儲存失敗」，使用者完全看不懂）。
    autoclose_expense_period(e, now)
    if is_period_closed(e.period_id, now):
        return jsonify(status="error", message="period_closed"), 409
    data = request.get_json(silent=True) or {}
    # include_summary=True：只有主管稽核這個端點改摘要要留軌跡（見 app/audit/log.py:snapshot 說明）。
    before = snapshot(e, include_summary=True)
    if "category_id" in data:
        e.category_id = _valid_category_id(data["category_id"])
    if "amount" in data:
        new_amount, err = parse_amount(data["amount"])
        if err:
            return jsonify(status="error", message=err), 400
        e.amount = new_amount
        e.amount_parse_ok = new_amount is not None
    if "note" in data:
        # 主管/經理改備註（留軌跡）；規則同員工端（Task 3）：>200 拒絕、空白/空字串存 NULL
        note, err = validate_note(data["note"])
        if err:
            return jsonify(status="error", message=err), 400
        e.note = note
    if "summary" in data:
        # 主管改摘要（留軌跡，同金額/分類/備註）；沿用 Text 型別，不驗長度，只 strip 空白。
        s = (data["summary"] or "").strip()
        e.summary = s or None
    if log_edit_if_changed(e, current_user().id, before, include_summary=True):
        e.is_modified_by_manager = True
    db.session.commit()
    return jsonify(status="ok")


@audit_bp.post("/manual-entry")
@role_required("manager", "super_admin")
def manual_entry():
    """主管無單據建帳（例如計程車費沒收據）。與員工端 /expenses/no-receipt 的差別：
    ①可指定帳務日（主管知道這筆該歸哪一天）②直接建成 submitted 進自己的待稽核清單
    ③標記 is_manager_entry（員工複查區要排除）。
    使用者要求主管自己再打勾確認一次，所以不預設成 audited；歸班一律等打勾之後才決定，
    這裡不碰 handover_id / audited_at。"""
    from app.expenses.logic import next_day_seq
    from app.periods.service import get_or_create_period, is_period_closed
    store_id, err = _scope_store_id(from_body=True)
    if err:
        return err
    if store_id is None:
        # 跨店角色沒帶店別會建出不屬於任何店的孤兒單（沒有任何清單看得到它）
        return jsonify(status="error", message="store_id required"), 400

    data = request.get_json(silent=True) or {}
    try:
        bd = date.fromisoformat((data.get("business_date") or "").strip())
    except (AttributeError, ValueError):
        return jsonify(status="error", message="business_date required"), 400
    # 上界要在後端擋：表單的 <input max> 只影響 :invalid 與日期選擇器 UI，送出走的是
    # <button type="button"> + click handler，沒有 form validation 會執行它。放行的傷害不是
    # 多一張單，而是下面的 get_or_create_period 會生出一列未來期別，永久出現在會計的月結
    # 管理與月報表下拉，且沒有任何 UI 刪得掉。故必須擺在 get_or_create_period 之前。
    # 帳務日依台灣日曆日（見鐵律），用 UTC 判斷會在台灣凌晨誤殺「今天」。
    if bd > datetime.now(_TW).date():
        return jsonify(status="error", message="business_date_future"), 400
    raw_summary = data.get("summary")
    if raw_summary is not None and not isinstance(raw_summary, str):
        # 非字串（int/list/dict）直接 .strip() 會 AttributeError → 500，一律當沒給合法摘要
        return jsonify(status="error", message="summary_invalid"), 400
    amount, err = parse_amount(data.get("amount"))
    if err or amount is None:
        return jsonify(status="error", message=err or "amount required"), 400
    note, err = validate_note(data.get("note"))
    if err:
        return jsonify(status="error", message=err), 400

    now = datetime.now(timezone.utc)
    # 封月閘：看「所選帳務日本來所屬的期」，不做結班那套 roll-forward——主管挑了已封月的
    # 日期就該被擋下來重挑（spec §2b），悄悄把它塞進下一期等於幫他改了歸屬。
    period = get_or_create_period(bd)
    if is_period_closed(period.id, now):
        db.session.rollback()      # get_or_create_period 可能已 flush 出一個新期，不留下它
        return jsonify(status="error", message="該期間已封月，請改歸到其他日期"), 400

    e = Expense(
        store_id=store_id, created_by=current_user().id, status="submitted",
        created_at=now, submitted_at=now,
        business_date=bd, day_seq=next_day_seq(store_id, bd),
        period_id=period.id,
        is_no_receipt=True, is_manager_entry=True, is_modified_by_user=True,
        summary=(raw_summary or "").strip() or None,
        category_id=_valid_category_id(data.get("category_id")),
        amount=amount, amount_parse_ok=True,
        no_receipt_reason=((data.get("reason") or "").strip() or None),
        note=note,
    )
    db.session.add(e)
    db.session.commit()
    return jsonify(status="ok", id=e.id)


@audit_bp.post("/<int:eid>/check")
@role_required("manager", "super_admin")
def check(eid):
    from app.periods.service import (is_period_closed, autoclose_expense_period,
                                     settlement_period_for)
    store_id, err = _scope_store_id()
    if err:
        return err
    e, err = _load_in_scope(eid, store_id)
    if err:
        return err
    # rejected 只有「先前真的經過主管打勾過」（audited_at 已存在）才可再次 check——
    # 會計自建的 manual 單被退回也會落在 status=="rejected"，但它從沒被主管打勾過
    # （audited_at 一律 NULL，且 business_date 可能回溯數月）。若這裡放行，會替它蓋上
    # audited_at，讓它變成可被下一次交班掃描收編，污染該班現金小計。
    checkable = e.status == "submitted" or (e.status == "rejected" and e.audited_at is not None)
    if not checkable:
        return jsonify(status="error", message="not checkable"), 409
    now = datetime.now(timezone.utc)
    autoclose_expense_period(e, now)   # 見 edit()：主管端也要能觸發自動封月+挪期
    if is_period_closed(e.period_id, now):
        return jsonify(status="error", message="period_closed"), 409
    # 這裡讀 e.status 一定要在改成 "audited" 之前：判斷「這是被會計退回後的重送」。
    # 首次從 submitted 打勾不算重送，不設 resubmitted_at（Addendum 10.1）。
    if e.status == "rejected":
        e.resubmitted_at = datetime.now(timezone.utc)
    e.status = "audited"
    e.reject_reason = None          # 重送後清掉退回原因
    e.audited_by = current_user().id
    e.audited_at = datetime.now(timezone.utc)
    # 不動 handover_id：班別＝當初交接的歷史事實，那一班主管已交接核對過，
    # 被退回後重新確認也不該把單抽走或追加進別班（2026-08-06 使用者裁決）。
    # 主管要辨識「這張被退回過又處理好了」，靠的是 resubmitted_at → 總表的 🔄 標記。
    #
    # 但主管自建的回溯單（/audit/manual-entry，帳務日可選過去某天）是例外：若那一天的班
    # 早就結掉了，結班掃描（只掃 handover_id IS NULL 的單）再也不會回頭收編它，這張單會
    # 永遠懸空在「未歸班」而且沒有任何操作能把它清掉。所以在打勾當下就補掛。
    # 同一天結兩次班（早班/晚班）時掛那天最後一次（已與使用者確認）。
    # period_id 刻意用 handover() 那支 settlement_period_for（內含已封月則順延的
    # roll-forward），讓「補掛」與「結班收編」的期別歸屬走同一套規則、不會因為路徑不同
    # 而歸到不同期。位置必須留在上面的封月閘之後，否則已封月的單會先被掛上班別才被擋。
    if e.is_manager_entry and e.handover_id is None and e.business_date is not None:
        target_h = last_handover_for_business_date(e.store_id, e.business_date)
        if target_h is not None:
            e.handover_id = target_h.id
            target_p = settlement_period_for(e.business_date, now)
            if target_p is not None:
                e.period_id = target_p.id
    record_check(e, current_user().id)
    db.session.commit()
    return jsonify(status="ok")


@audit_bp.post("/<int:eid>/void")
@role_required("manager", "super_admin")
def void(eid):
    """主管把不需報帳的單作廢：軟刪(status=voided)——從待稽核/彙整/報表消失但保留可查，
    留 AuditLog(action=void) 軌跡(操作記錄頁看得到誰/何時作廢了哪張)。只限待稽核(未打勾)。"""
    from app.periods.service import is_period_closed, autoclose_expense_period
    store_id, err = _scope_store_id()
    if err:
        return err
    e, err = _load_in_scope(eid, store_id)
    if err:
        return err
    if e.status not in ("submitted", "rejected"):
        return jsonify(status="error", message="not voidable"), 409
    now = datetime.now(timezone.utc)
    autoclose_expense_period(e, now)   # 見 edit()：主管端也要能觸發自動封月+挪期
    if is_period_closed(e.period_id, now):
        return jsonify(status="error", message="period_closed"), 409
    record_void(e, current_user().id)   # 改 status 前記，before 才是原狀態
    e.status = "voided"
    db.session.commit()
    return jsonify(status="ok")


@audit_bp.post("/handover")
@role_required("manager", "super_admin")
def handover():
    data = request.get_json(silent=True) or {}
    htype = data.get("type")
    if htype not in ("shift", "day"):
        return jsonify(status="error", message="bad type"), 400
    store_id, err = _scope_store_id(from_body=True)
    if err:
        return err
    now = datetime.now(timezone.utc)
    h = Handover(store_id=store_id, closed_at=now,
                 closed_by=current_user().id, type=htype)
    db.session.add(h); db.session.flush()
    # 結班＝會計日邊界：把掃到的單的 period_id 一併重蓋成「本次結班帳務日所屬期」。
    # 帳務日 = 結班台灣日期 −1 天，與 app/audit/service.py::list_business_days 班別公式一致，
    # 使總表班別與月結期別由同一帳務日驅動、天然對齊。period_id 本就設計成可重蓋
    # （會計挪期、自動封月都會改它）。settlement_period_for 內含 roll-forward：帳務日所屬期
    # 已封月則順延下一未封月期（合併下個月），不讓單卡在已封月的期。
    # local import 避開 app.periods.service 頂層 import app.expenses.logic 觸發的循環引用
    # （app.expenses → app.audit → app.periods）；_tw_date 就地由 audit.service 引用。
    from app.audit.service import _tw_date
    from app.periods.service import settlement_period_for
    shift_date = _tw_date(now) - timedelta(days=1)
    target = settlement_period_for(shift_date, now)
    # 「主管已打勾」現在對應 CHECKED_STATUSES（audited/reconciled/rejected），不只 audited——
    # 會計可能在主管結班前就先核銷/退回，那筆單這時已經不是 audited 了，但仍要被這次交班掃到。
    # 但要排除會計自建的 manual 單（/reconcile/manual）：它從沒被主管打勾過（也可能回溯到
    # 幾個月前的營業日），handover_id 該永遠是 NULL。判別依據＝ audited_at IS NOT NULL：
    # 只有 /audit/<id>/check 會蓋這個時間戳，manual() 不蓋（見 app/reconcile/routes.py）。
    # 不可改用「audited_by 這個人現在是不是 accountant」來判斷——User.role 是可變的
    # （/admin/users/<id>/role），會計一改角色，歷史 manual 單就會突然變成可掃描。
    updates = {Expense.handover_id: h.id}
    if target is not None:
        updates[Expense.period_id] = target.id
    count = (Expense.query
             .filter(Expense.store_id == store_id,
                     Expense.status.in_(Expense.CHECKED_STATUSES),
                     Expense.audited_at.isnot(None),
                     Expense.handover_id.is_(None))
             .update(updates, synchronize_session=False))
    # 空班（count == 0）也允許：門市當班沒單子仍要能交班/結班（忠實記錄「這天有結班、無單」），
    # 該次交班在總表會顯示一格 0 筆。Handover 照建照 commit。
    db.session.commit()
    return jsonify(status="ok", handover_id=h.id, type=htype, count=count)


@audit_bp.post("/handover/undo")
@role_required("manager", "super_admin")
def handover_undo():
    store_id, err = _scope_store_id(from_body=True)
    if err:
        return err
    last = (Handover.query.filter_by(store_id=store_id)
            .order_by(Handover.closed_at.desc(), Handover.id.desc()).first())
    if last is None:
        return jsonify(status="error", message="no handover"), 400
    reopened = (Expense.query.filter_by(handover_id=last.id)
                .update({Expense.handover_id: None}, synchronize_session=False))
    db.session.delete(last)
    db.session.commit()
    return jsonify(status="ok", reopened=reopened)


@audit_bp.get("/summary")
@role_required("manager", "super_admin")
def summary():
    store_id, err = _scope_store_id()
    if err:
        return err
    before_id = request.args.get("before", type=int)
    if before_id is not None:
        end = db.session.get(Handover, before_id)
        if end is None:
            return jsonify(status="error", message="not found"), 404
        if end.store_id != store_id:
            return jsonify(status="error", message="forbidden"), 403
        if end.type != "day":
            return jsonify(status="error", message="before must be a day-close"), 400
    data = compute_summary(store_id, before_id)
    return jsonify(status="ok", **data)


@audit_bp.get("/handover/<int:hid>/items")
@role_required("manager", "super_admin")
def handover_items(hid):
    store_id, err = _scope_store_id()
    if err:
        return err
    h = db.session.get(Handover, hid)
    if h is None:
        return jsonify(status="error", message="not found"), 404
    if h.store_id != store_id:
        return jsonify(status="error", message="forbidden"), 403
    rows = (Expense.query
            .filter_by(store_id=store_id, handover_id=hid)
            .order_by(Expense.submitted_at.asc(), Expense.created_at.asc()).all())
    storage = get_storage()
    names, cats, log_ids = _audit_maps(rows)
    return jsonify(status="ok",
                   items=[serialize_audit_item(e, storage, names, cats, log_ids) for e in rows])


@audit_bp.get("/open-items")
@role_required("manager", "super_admin")
def open_items():
    store_id, err = _scope_store_id()
    if err:
        return err
    # audited_at IS NOT NULL＝真的經過主管打勾。會計自建的 manual 單沒有這個時間戳，
    # 也不該進「未歸班」清單：交班掃描（上面 handover()）同樣排除它，
    # 它一旦進來就永遠關不掉（唯一會清掉它的地方正是排除它的地方）。
    rows = (Expense.query
            .filter(Expense.store_id == store_id,
                    Expense.status.in_(Expense.CHECKED_STATUSES),
                    Expense.audited_at.isnot(None),
                    Expense.handover_id.is_(None))
            .order_by(Expense.audited_at.asc()).all())
    storage = get_storage()
    names, cats, log_ids = _audit_maps(rows)
    return jsonify(status="ok",
                   items=[serialize_audit_item(e, storage, names, cats, log_ids) for e in rows])


@audit_bp.get("/summary-dates")
@role_required("manager", "super_admin")
def summary_dates():
    """總表日期清單：以結班切的營業日班次區間代表日期（新到舊、去重）。"""
    from app.audit.service import list_business_days
    store_id, err = _scope_store_id()
    if err:
        return err
    seen, dates = set(), []
    for d in list_business_days(store_id):
        if d["date"] not in seen:
            seen.add(d["date"]); dates.append(d["date"])
    return jsonify(status="ok", dates=dates)


@audit_bp.get("/by-date")
@role_required("manager", "super_admin")
def by_date():
    """總表查詢：date 對應到「那天的結班班次（昨晚到今早整批）」，依班別分組 + 小計 + 總額。
    班次邊界看結班/交班(handover)、不看 08:00。只納入已打勾（CHECKED_STATUSES + audited_at）。"""
    from datetime import date as _date
    from app.audit.service import day_shifts
    store_id, err = _scope_store_id()
    if err:
        return err
    date_str = request.args.get("date", "")
    try:
        _date.fromisoformat(date_str)
    except (TypeError, ValueError):
        return jsonify(status="error", message="bad date"), 400
    view = day_shifts(store_id, date_str)
    storage = get_storage()
    for s in view["shifts"]:
        q = Expense.query.filter(Expense.store_id == store_id,
                                 Expense.status.in_(Expense.CHECKED_STATUSES),
                                 Expense.audited_at.isnot(None))
        q = (q.filter(Expense.handover_id.is_(None)) if s["handover_id"] is None
             else q.filter(Expense.handover_id == s["handover_id"]))
        items = q.order_by(Expense.submitted_at.asc(), Expense.created_at.asc()).all()
        names, cats, log_ids = _audit_maps(items)
        s["items"] = [serialize_audit_item(e, storage, names, cats, log_ids) for e in items]
    return jsonify(status="ok", **view)


@audit_bp.get("/days")
@role_required("manager", "super_admin")
def days():
    store_id, err = _scope_store_id()
    if err:
        return err
    rows = (Handover.query
            .filter_by(store_id=store_id, type="day")
            .order_by(Handover.closed_at.desc(), Handover.id.desc()).all())
    return jsonify(status="ok",
                   days=[{"handover_id": h.id, "closed_at": iso_utc(h.closed_at)} for h in rows])


@audit_bp.get("/logs")
@role_required("manager", "super_admin")
def audit_logs():
    from datetime import date as _date
    from app.audit.retention import maybe_purge_audit_logs
    store_id, err = _scope_store_id()
    if err:
        return err
    try:
        d = _date.fromisoformat(request.args.get("date", ""))
    except (TypeError, ValueError):
        return jsonify(status="error", message="bad date"), 400
    now = datetime.now(timezone.utc)
    # 機會式清理（近 2 個日曆月真刪）+ 24h 節流；於此端點載入時觸發並 commit。
    maybe_purge_audit_logs(now)
    db.session.commit()
    # available_dates：本店近 7 天（含今天）有 ≥1 筆 log 的台灣日期（新→舊），與 actor 篩選無關。
    today_tw = now.astimezone(_TW).date()
    window_start = datetime(today_tw.year, today_tw.month, today_tw.day,
                            tzinfo=_TW).astimezone(timezone.utc) - timedelta(days=6)
    ts_rows = (db.session.query(AuditLog.ts)
               .join(Expense, AuditLog.expense_id == Expense.id)
               .filter(Expense.store_id == store_id, AuditLog.ts >= window_start).all())
    avail = {ts.astimezone(_TW).date().isoformat() for (ts,) in ts_rows}
    available_dates = sorted(avail, reverse=True)
    start = datetime(d.year, d.month, d.day, tzinfo=_TW).astimezone(timezone.utc)
    end = start + timedelta(days=1)
    q = (db.session.query(AuditLog, Expense)
         .join(Expense, AuditLog.expense_id == Expense.id)
         .filter(Expense.store_id == store_id,
                 AuditLog.ts >= start, AuditLog.ts < end))
    actor_id = request.args.get("actor_id", type=int)
    if actor_id is not None:
        q = q.filter(AuditLog.actor_user_id == actor_id)
    rows = q.order_by(AuditLog.ts.desc(), AuditLog.id.desc()).all()
    uids = {lg.actor_user_id for lg, _ in rows}
    names = {u.id: display_name(u) for u in User.query.filter(User.id.in_(uids)).all()} if uids else {}
    # 解析軌跡涉及的分類 id→名稱（before/after 存 category_id），供「修改」顯示 A→B 改了什麼
    cids = set()
    for lg, _ in rows:
        for j in (lg.before_json, lg.after_json):
            if isinstance(j, dict) and j.get("category_id") is not None:
                cids.add(j["category_id"])
    cat_names = ({c.id: c.name for c in Category.query.filter(Category.id.in_(cids)).all()}
                 if cids else {})
    # 會計的動作一律不顯示是哪個會計做的（判斷共用 _hide_log_actor，見 app/audit/log.py）。
    # §1d 使用者裁決：這裡不分呼叫者角色——這支端點的裝飾器同時放行 manager／super_admin，
    # 「操作記錄」正是主管 App 自己的分頁，主管切過來就能看到姓名反推是哪個會計處理的；
    # 使用者二次確認連經理（super_admin）也不要看到，所以刻意不做 caller 角色分支。
    items = [{"expense_id": lg.expense_id, "summary": exp.summary,
              "doc_no": format_doc_no(exp.business_date, exp.day_seq),
              "actor_name": None if _hide_log_actor(lg) else names.get(lg.actor_user_id),
              "ts": iso_utc(lg.ts), "action": lg.action,
              "changes": log_changes(lg.before_json, lg.after_json, cat_names)}
             for lg, exp in rows]
    actors = [{"id": u.id, "name": u.name}
              for u in User.query.filter_by(store_id=store_id, active=True)
              .order_by(User.name).all()]
    return jsonify(status="ok", items=items, actors=actors,
                   available_dates=available_dates)
