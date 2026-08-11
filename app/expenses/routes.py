import base64
import uuid
from datetime import datetime, timezone

from flask import request, jsonify, current_app
from app.extensions import db
from app.models import Expense, Category, User, AuditLog, Handover
from app.models.user import display_name
from app.auth.decorators import current_user
from app.audit.log import snapshot, log_edit_if_changed, log_changes, _hide_log_actor
from app.images.image_utils import process_upload_image_async
from app.storage.r2 import get_storage
from app.expenses import expense_bp
from app.expenses.tasks import schedule_ocr, reconcile_stale, _valid_category_id
from app.expenses.serialize import serialize_expense
from app.expenses.logic import compute_business_date, iso_utc, next_day_seq
from app.expenses.amount import parse_amount
from app.expenses.note import validate_note


# 單據歷程的匿名判斷：_hide_log_actor 搬到 app/audit/log.py（§1d 起與操作記錄
# /audit/logs 共用同一支判斷邏輯，說明見該處註解）。


def _make_key(store_id):
    yyyymm = datetime.now(timezone.utc).strftime("%Y%m")
    return f"expenses/{store_id}/{yyyymm}/{uuid.uuid4().hex}.jpg"


@expense_bp.post("")
def capture():
    user = current_user()
    if user is None:
        return jsonify(status="error", message="unauthenticated"), 401
    if user.store_id is None:
        return jsonify(status="error", message="no store"), 400
    data = request.get_json(silent=True) or {}
    image = data.get("image")
    if not image:
        return jsonify(status="error", message="no image"), 400
    try:
        raw = base64.b64decode(str(image).split(",")[-1])
    except Exception:
        return jsonify(status="error", message="bad image"), 400
    content_type = data.get("content_type", "image/jpeg")

    main_bytes, thumb_bytes = process_upload_image_async(raw, content_type)
    storage = get_storage()
    key = _make_key(user.store_id)
    thumb_key = key[:-4] + "_thumb.jpg" if thumb_bytes else None
    storage.put(key, main_bytes, "image/jpeg")
    if thumb_bytes:
        storage.put(thumb_key, thumb_bytes, "image/jpeg")

    now = datetime.now(timezone.utc)
    e = Expense(store_id=user.store_id, created_by=user.id, status="pending_ocr",
                image_key=key, thumb_key=thumb_key,
                created_at=now, ocr_scheduled_at=now)
    db.session.add(e); db.session.commit()
    schedule_ocr(e.id, main_bytes, "image/jpeg")
    return jsonify(status="ok", id=e.id), 202


def _load_owned(eid, user):
    e = db.session.get(Expense, eid)
    if e is None:
        return None, (jsonify(status="error", message="not found"), 404)
    if e.created_by != user.id:
        return None, (jsonify(status="error", message="forbidden"), 403)
    return e, None


@expense_bp.get("/pending")
def pending():
    user = current_user()
    if user is None:
        return jsonify(status="error", message="unauthenticated"), 401
    reconcile_stale(user.id)
    rows = (Expense.query
            .filter(Expense.created_by == user.id,
                    Expense.status.in_(["pending_ocr", "draft"]))
            .order_by(Expense.created_at.desc()).all())
    storage = get_storage()
    uids = {e.created_by for e in rows} | {e.last_modified_by for e in rows if e.last_modified_by}
    names = {u.id: display_name(u) for u in User.query.filter(User.id.in_(uids)).all()} if uids else {}
    return jsonify(status="ok",
                    expenses=[serialize_expense(e, storage, with_main=True, name_by_id=names) for e in rows])


@expense_bp.get("/<int:eid>")
def detail(eid):
    user = current_user()
    if user is None:
        return jsonify(status="error", message="unauthenticated"), 401
    e, err = _load_owned(eid, user)
    if err:
        return err
    uids = {e.created_by} | ({e.last_modified_by} if e.last_modified_by else set())
    names = {u.id: display_name(u) for u in User.query.filter(User.id.in_(uids)).all()} if uids else {}
    return jsonify(status="ok", expense=serialize_expense(e, get_storage(), with_main=True, name_by_id=names))




@expense_bp.get("/<int:eid>/logs")
def logs(eid):
    user = current_user()
    if user is None:
        return jsonify(status="error", message="unauthenticated"), 401
    e = db.session.get(Expense, eid)
    if e is None:
        return jsonify(status="error", message="not found"), 404
    allowed = (e.created_by == user.id
               or user.role == "super_admin"
               or (user.role == "manager" and e.store_id == user.store_id))
    if not allowed:
        return jsonify(status="error", message="forbidden"), 403
    # 保留濾網：超過 2 個日曆月的軌跡不給查詢（即使機會式 purge 尚未跑亦即時成立）。
    from app.audit.retention import retention_cutoff
    cutoff = retention_cutoff(datetime.now(timezone.utc))
    rows = (AuditLog.query.filter_by(expense_id=eid)
            .filter(AuditLog.ts >= cutoff)
            # 單據歷程新→舊：使用者打開歷程最關心「最近發生什麼」。
            .order_by(AuditLog.ts.desc(), AuditLog.id.desc()).all())
    uids = {r.actor_user_id for r in rows}
    names = {u.id: display_name(u) for u in User.query.filter(User.id.in_(uids)).all()} if uids else {}
    # 解析軌跡涉及的分類 id→名稱（before/after 存的是 category_id）
    cids = set()
    for r in rows:
        for j in (r.before_json, r.after_json):
            if isinstance(j, dict) and j.get("category_id") is not None:
                cids.add(j["category_id"])
    cat_names = ({c.id: c.name for c in Category.query.filter(Category.id.in_(cids)).all()}
                 if cids else {})
    # 會計的動作一律不顯示是哪個會計做的（判斷見 _hide_log_actor）。
    return jsonify(status="ok", logs=[
        {"actor_name": None if _hide_log_actor(r) else names.get(r.actor_user_id),
         "ts": iso_utc(r.ts), "action": r.action,
         "changes": log_changes(r.before_json, r.after_json, cat_names)}
        for r in rows
    ])


@expense_bp.patch("/<int:eid>")
def edit(eid):
    user = current_user()
    if user is None:
        return jsonify(status="error", message="unauthenticated"), 401
    e, err = _load_owned(eid, user)
    if err:
        return err
    if e.status != "draft":
        return jsonify(status="error", message="not editable"), 409
    data = request.get_json(silent=True) or {}
    before = snapshot(e)
    if "summary" in data:
        e.summary = data["summary"]
    # 送出前前端會無條件帶 amount/category_id；只有「值真的變了」才算員工改過（Decimal 比較忽略 1290 vs 1290.00）
    if "category_id" in data:
        new_cat = _valid_category_id(data["category_id"])
        if new_cat != e.category_id:
            e.category_id = new_cat
            e.is_modified_by_user = True
    if "amount" in data:
        new_amount, err = parse_amount(data["amount"])
        if err:
            return jsonify(status="error", message=err), 400
        new_parse_ok = new_amount is not None
        if new_amount != e.amount or new_parse_ok != e.amount_parse_ok:
            e.amount = new_amount
            e.amount_parse_ok = new_parse_ok
            e.is_modified_by_user = True
    if "note" in data:
        # note 只在 draft 可寫；送出後鎖（不能事後改說法），主管/經理才能改（Task 4）
        # draft 鎖已由上方 handler 頂層的 status!=draft 409 guard 擋下，這裡不重複判斷
        note, err = validate_note(data["note"])
        if err:
            return jsonify(status="error", message=err), 400
        e.note = note
    log_edit_if_changed(e, user.id, before)
    db.session.commit()
    return jsonify(status="ok", expense=serialize_expense(e, get_storage()))


@expense_bp.post("/<int:eid>/submit")
def submit(eid):
    user = current_user()
    if user is None:
        return jsonify(status="error", message="unauthenticated"), 401
    e, err = _load_owned(eid, user)
    if err:
        return err
    if e.status != "draft":
        return jsonify(status="error", message="not submittable"), 409
    if e.amount is None or e.amount_parse_ok is not True:
        return jsonify(status="error", message="amount required"), 400
    e.status = "submitted"
    e.business_date = compute_business_date(e.created_at)
    e.day_seq = next_day_seq(e.store_id, e.business_date)
    from app.periods.service import get_or_create_period, is_period_closed
    period = get_or_create_period(e.business_date)
    if is_period_closed(period.id, datetime.now(timezone.utc)):
        db.session.rollback()
        return jsonify(status="error", message="period_closed"), 409
    e.period_id = period.id
    e.submitted_at = datetime.now(timezone.utc)
    db.session.commit()
    return jsonify(status="ok")


@expense_bp.delete("/<int:eid>")
def discard(eid):
    user = current_user()
    if user is None:
        return jsonify(status="error", message="unauthenticated"), 401
    e, err = _load_owned(eid, user)
    if err:
        return err
    if e.status != "draft":
        return jsonify(status="error", message="not deletable"), 409
    storage = get_storage()
    for k in (e.image_key, e.thumb_key):
        if k:
            try:
                storage.delete(k)
            except Exception:
                pass
    # 先刪子表再刪本單：ocr_log/audit_log 以 FK 指向 expenses 且無 ON DELETE CASCADE，
    # Postgres 會強制 FK 擋刪（SQLite 預設不強制故本機/測試測不出）。
    from app.models.ocr_log import OcrLog
    from app.models.audit_log import AuditLog
    OcrLog.query.filter_by(expense_id=e.id).delete()
    AuditLog.query.filter_by(expense_id=e.id).delete()
    db.session.delete(e); db.session.commit()
    return jsonify(status="ok")


@expense_bp.post("/<int:eid>/reocr")
def reocr(eid):
    user = current_user()
    if user is None:
        return jsonify(status="error", message="unauthenticated"), 401
    e, err = _load_owned(eid, user)
    if err:
        return err
    if e.status != "draft" or not e.ocr_failed:
        return jsonify(status="error", message="not re-ocr-able"), 409
    if not e.image_key:
        return jsonify(status="error", message="no image"), 400
    try:
        image_bytes = get_storage().get(e.image_key)
    except Exception:
        image_bytes = None
    if not image_bytes:
        return jsonify(status="error", message="image unavailable"), 400
    e.status = "pending_ocr"
    e.ocr_failed = False
    e.ocr_attempts = 0
    e.ocr_last_error = None
    e.ocr_scheduled_at = datetime.now(timezone.utc)
    db.session.commit()
    schedule_ocr(e.id, image_bytes, "image/jpeg")
    return jsonify(status="ok"), 202


@expense_bp.post("/no-receipt")
def no_receipt():
    user = current_user()
    if user is None:
        return jsonify(status="error", message="unauthenticated"), 401
    if user.store_id is None:
        return jsonify(status="error", message="no store"), 400
    data = request.get_json(silent=True) or {}
    reason = (data.get("reason") or "").strip()  # 原因（備註）非必填
    amount, err = parse_amount(data.get("amount"))
    if err or amount is None:
        return jsonify(status="error", message=err or "amount required"), 400
    # 跟 PATCH 共用同一套驗證：不擋長度的話 >200 字直接打到 String(200) 欄位，在 Postgres 會炸 500
    note, err = validate_note(data.get("note"))
    if err:
        return jsonify(status="error", message=err), 400

    # 可選附一張佐證照：壓縮存 R2，但不跑 OCR（純佐證，非收據）
    image_key = thumb_key = None
    image = data.get("image")
    if image:
        try:
            raw = base64.b64decode(str(image).split(",")[-1])
        except Exception:
            return jsonify(status="error", message="bad image"), 400
        main_bytes, thumb_bytes = process_upload_image_async(
            raw, data.get("content_type", "image/jpeg"))
        storage = get_storage()
        image_key = _make_key(user.store_id)
        storage.put(image_key, main_bytes, "image/jpeg")
        if thumb_bytes:
            thumb_key = image_key[:-4] + "_thumb.jpg"
            storage.put(thumb_key, thumb_bytes, "image/jpeg")

    now = datetime.now(timezone.utc)
    # 進暫存區 draft，讓員工確認正確再送出；business_date/submitted_at 由 submit 時設
    e = Expense(
        store_id=user.store_id, created_by=user.id, status="draft",
        created_at=now, is_no_receipt=True,
        image_key=image_key, thumb_key=thumb_key,
        summary=data.get("summary"), category_id=_valid_category_id(data.get("category_id")),
        amount=amount, amount_parse_ok=True, is_modified_by_user=True,
        no_receipt_reason=(reason or None),
        note=note,
    )
    db.session.add(e); db.session.commit()
    return jsonify(status="ok", id=e.id)


def _menu_order_key(rows):
    """扁平選單的排序鍵：CATEGORY_ORDER 裡的照指定索引排最前面，其餘回到 CATEGORY_DATA
    的宣告順序＝(所屬大類的 sort, 在大類內的 sort)。

    不能直接用 Category.sort 排：它存的是「在自己大類底下的第幾個」（每個大類從 0 重數），
    不是全域順序。扁平化後拿它排，尾段會變成「所有大類的第 0 個子項、再所有第 1 個…」的
    跨大類交錯，而使用者要的是「分類群組內聚」的原順序（spec 第 4 項列舉的 36 項）。

    末尾補 r.id 讓鍵完全唯一：相等鍵在 Postgres（prod）沒有任何順序保證，SQLite（dev）
    照 rowid 穩定回來會給出假的安全感，線上尾段順序可能與本機不同、也可能隨資料更動而變。
    """
    from app.seeds.categories_data import CATEGORY_ORDER
    order = {name: i for i, name in enumerate(CATEGORY_ORDER)}
    sort_by_id = {r.id: r.sort for r in rows}

    def key(r):
        # 無子項的 level-1（如「特支」）用自己的 sort 當大類序，並排在該大類位置的最前面
        group = sort_by_id.get(r.parent_id, r.sort) if r.level == 2 else r.sort
        within = r.sort if r.level == 2 else -1
        return (order.get(r.name, len(order)), group, within, r.id)
    return key


def _category_tree(rows):
    """會計專用：回傳「大類 > 小類」的樹狀選單 [{id, name, items:[{id, name}, …]}, …]。
    2026-08-11 使用者真機測試裁決：分組跟「常用 34 項排最前面」互斥，會計 74 項太多、
    要靠大類結構定位，這裡不套用 CATEGORY_ORDER，順序＝宣告順序 (大類 sort, 大類內 sort)。

    順序鍵一律補 id 兜底：Category.sort 相等在 Postgres（prod）沒有順序保證，SQLite
    （本機）照 rowid 穩定回來只會給假的安全感（同一件事在 _menu_order_key 也做了）。

    沒有子項的大類（如「特支」）items 給空陣列——前端 categoryOptionsHtml 靠這個訊號
    渲染成『自成一個 optgroup、底下放同名可選 option』（原生 <select> 沒有單一
    <option> 的粗體，只能靠 optgroup 讓大類名稱跟其他大類長得一樣）。"""
    children = {}
    for r in rows:
        if r.level == 2:
            children.setdefault(r.parent_id, []).append(r)
    for kids in children.values():
        kids.sort(key=lambda c: (c.sort, c.id))
    groups = sorted((r for r in rows if r.level == 1), key=lambda g: (g.sort, g.id))
    return [
        {"id": g.id, "name": g.name,
         "items": [{"id": c.id, "name": c.name} for c in children.get(g.id, [])]}
        for g in groups
    ]


@expense_bp.get("/categories")
def categories():
    """分類選單。會計看樹狀「大類 > 小類」（見 _category_tree）；員工/主管維持扁平清單、
    常用的排最前面（選項太多、常用的埋在下面對員工才成立，會計要用到全部 74 項、需要
    靠大類結構定位——2026-08-10 給的「拿掉分組」理由對會計不成立，2026-08-11 使用者
    真機測試後裁決會計改回分組）。大類仍留在資料庫（parent_id 不動），月報表照樣按大類
    分組。排序與隱藏純程式碼處理，不寫入資料庫任何欄位。"""
    from app.seeds.categories_data import (
        ACCOUNTANT_ONLY_CATEGORIES, HIDDEN_CATEGORIES)
    user = current_user()
    if user is None:
        return jsonify(status="error", message="unauthenticated"), 401
    rows = Category.query.filter_by(active=True).all()
    # 會計看得到全部分類（含 ACCOUNTANT_ONLY 與 HIDDEN）：要能用這些分類補登舊帳、
    # 也要能在核銷頁把舊單改回去——下面的角色過濾只對非會計生效，這裡直接繞過。
    if user.role == "accountant":
        return jsonify(status="ok", categories=_category_tree(rows))
    # 可選項＝細項，加上「沒有子項的大類」（如「特支」，它要能被直接選）。
    # has_child 用過濾前的 rows 算：某大類的子項全被隱藏時，它不該因此變成可選項。
    has_child = {r.parent_id for r in rows if r.level == 2}
    sel = [r for r in rows if r.level == 2 or (r.level == 1 and r.id not in has_child)]
    # 「神秘彩金」「公關費」只有會計會用；隱藏 4 項也只對員工/主管隱藏——2026-08-10
    # 使用者裁決「會計要全部看到帳務跟分類」：會計要能用這些分類補登舊帳、也要能在核銷頁
    # 把舊單改回去。員工拍單、主管稽核、會計核銷都共用這支 /expenses/categories，這裡
    # 單點過濾即涵蓋全部非會計端。不刪分類、不動 migration，純角色過濾
    # （spec 2026-07-31-accountant-reconcile-adjustments-design.md 問題③ +
    #   spec 2026-08-07-audit-and-category-adjustments-design.md 第 4 項）。
    excluded = ACCOUNTANT_ONLY_CATEGORIES | HIDDEN_CATEGORIES
    sel = [r for r in sel if r.name not in excluded]
    sel.sort(key=_menu_order_key(rows))
    return jsonify(status="ok", categories=[{"id": r.id, "name": r.name} for r in sel])


@expense_bp.get("/submitted")
def submitted():
    """員工唯讀複查區：本店這一班已送出、主管尚未交/結班的單（不分帳號——門市是共用
    手機多人輪班，員工要能看到同事送的單）。主管自建的單排除：那是主管的帳，員工不該看到。
    界定＝本店 + 非主管自建 + (submitted 或真的經過主管打勾) + handover_id 空
    + submitted_at 晚於本店最近一次 handover。
    交班與結班都建 Handover，故兩者一致地以時間界清空複查區（含主管沒核到的 submitted）。"""
    user = current_user()
    if user is None:
        return jsonify(status="error", message="unauthenticated"), 401
    last = (Handover.query.filter_by(store_id=user.store_id)
            .order_by(Handover.closed_at.desc(), Handover.id.desc()).first())
    # 已打勾的狀態集合＝CHECKED_STATUSES（audited/reconciled/rejected）：會計在主管結班前
    # 就核銷/退回時，該筆仍屬於「本班未交班」，不能提早從複查區消失（清空時機只有 handover）。
    # 但光看 status 會連會計自建的補帳單（POST /reconcile/manual，補登舊帳用）一起撈進來：
    # 它一出生就是 reconciled、handover_id 永遠 NULL、is_manager_entry 是預設 False、店別就是
    # 這家店——每一個條件都符合。那筆錢不是這一班的現金（可能回溯數月），員工拿複查區的總額
    # 對現金永遠對不平，而且白名單含 note，會計寫的備註與敏感科目（年終獎金/薪資）會外流。
    # 判別依據沿用主管端三處既有寫法（handover() / 未歸班清單 / audit.service._sum）：
    # audited_at IS NOT NULL＝真的經過主管 /audit/<id>/check 打勾，manual 單刻意不蓋這個時間戳。
    q = (Expense.query
         .filter(Expense.store_id == user.store_id,
                 Expense.is_manager_entry.is_(False),
                 Expense.status.in_(("submitted",) + Expense.CHECKED_STATUSES),
                 db.or_(Expense.status == "submitted", Expense.audited_at.isnot(None)),
                 Expense.handover_id.is_(None)))
    if last is not None:
        q = q.filter(Expense.submitted_at > last.closed_at)
    rows = q.order_by(Expense.day_seq.asc(), Expense.submitted_at.asc()).all()
    storage = get_storage()
    cids = {e.category_id for e in rows if e.category_id}
    cat_names = ({c.id: c.name for c in Category.query.filter(Category.id.in_(cids)).all()}
                 if cids else {})
    out = []
    keep = ("id", "doc_no", "summary", "amount", "thumb_url", "image_url", "note", "created_at")
    for e in rows:
        d = serialize_expense(e, storage, with_main=True)
        row = {k: d[k] for k in keep if k in d}
        row["category_name"] = cat_names.get(e.category_id)
        out.append(row)
    return jsonify(status="ok", expenses=out)
