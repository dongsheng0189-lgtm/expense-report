# 總表改以「結班班次」歸日 實作計畫

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 主管總表「選日期」語意改為「那天的結班班次（昨晚到今早整批）」，班次邊界由結班/交班(handover)決定、不看 08:00；單號/business_date/月報/會計核銷不動。

**Architecture:** 新增 `app/audit/service.py` 兩個純函式 `list_business_days` / `day_shifts`（以 `type='day'` handover 切「營業日班次區間」、label＝上一次結班的台灣日期），沿用既有 `compute_summary` 的區間切法與 `_sum` 小計。改寫 `/audit/summary-dates` 與 `/audit/by-date` 兩個唯讀端點改吃新服務、items 由 route 補序列化。前端 JSON 形狀不變故不改邏輯；獨立小改：移除員工「下一張」按鍵並 bump SW 快取。

**Tech Stack:** Python / Flask / SQLAlchemy、pytest；前端原生 JS + service worker。

## Global Constraints

- 單號 `MMDD-NN`、`Expense.business_date`、月結 `AccountingPeriod`、月報：維持 08:00 原邏輯，**不得更動**。
- 後端 `/audit/handover`（結班/交班掃單）行為**不得更動**。
- 會計 `/reconcile/pending` **不得更動**。
- 總表只納入**已打勾**：`status ∈ Expense.CHECKED_STATUSES`（＝`("audited","reconciled","rejected")`）且 `audited_at IS NOT NULL`；未打勾 submitted **不進總表**。
- 「營業日班次區間」label ＝ 上一次結班(`type='day'`)的台灣日期；首區間 fallback ＝ 該區間最早已打勾單 `business_date`；current(未結班)區間 label ＝ 最後一次結班的台灣日期（史上無結班則今天 TW）。
- 台灣時區 `UTC+8`；DB 存 UTC，SQLite 讀回可能 naive（需補 `tzinfo=utc` 再轉 TW）。
- 測試：後端 `.venv/bin/python -m pytest`；前端純邏輯 `node --test tests/js/*.mjs`。
- 動到 `app/static/*` 的 js/css **同 commit bump `app/static/sw.js` 的 `CACHE_NAME`**（現值 `calc-v90`）。
- Push 前先問使用者（commit 可逕行）。

---

### Task 1: `list_business_days` — 營業日班次區間清單

**Files:**
- Modify: `app/audit/service.py`（在既有 `compute_summary` 之後新增）
- Test: `tests/test_audit_business_days.py`（新建）

**Interfaces:**
- Consumes: 既有 `compute_summary(store_id, before_id=None)`（同檔）、`app.models.Expense`/`Handover`、`Expense.CHECKED_STATUSES`。
- Produces:
  - `_tw_date(dt) -> datetime.date | None`：UTC(可能 naive)→台灣日期。
  - `list_business_days(store_id) -> list[dict]`：每項 `{"date": "YYYY-MM-DD", "before_id": int | None}`，**新到舊**；`before_id=None` 為 current 區間。

- [ ] **Step 1: 寫失敗測試**

```python
# tests/test_audit_business_days.py
from datetime import datetime, timezone, date
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense, Handover
from app.audit.service import list_business_days, _tw_date


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        mgr = User(name="mgr", role="manager", store_id=s.id); mgr.set_password("1234")
        db.session.add_all([mgr, Device(client_uid="dev1", store_id=s.id, is_approved=True)])
        db.session.commit()
        return mgr.id, s.id


def _close(sid, mgr_id, when, htype="day"):
    h = Handover(store_id=sid, closed_at=when, closed_by=mgr_id, type=htype)
    db.session.add(h); db.session.flush()
    return h


def _audited(sid, mgr_id, amt, bd, handover_id=None):
    return Expense(store_id=sid, created_by=mgr_id, status="audited",
                   created_at=datetime.now(timezone.utc), amount=Decimal(str(amt)),
                   amount_parse_ok=True, business_date=bd, handover_id=handover_id,
                   audited_by=mgr_id, audited_at=datetime.now(timezone.utc),
                   submitted_at=datetime.now(timezone.utc))


def test_tw_date_converts_naive_utc_to_taiwan():
    # 2026-07-30 01:00 UTC → 台灣 09:00 → 7/30
    assert _tw_date(datetime(2026, 7, 30, 1, 0)) == date(2026, 7, 30)
    # 2026-07-29 20:00 UTC → 台灣隔日 04:00 → 7/30
    assert _tw_date(datetime(2026, 7, 29, 20, 0)) == date(2026, 7, 30)
    assert _tw_date(None) is None


def test_interval_label_is_previous_day_close_date(app):
    mgr_id, sid = _seed(app)
    with app.app_context():
        # 兩次結班：7/29 09:00 TW(=01:00 UTC)、7/30 10:00 TW(=02:00 UTC)
        c1 = _close(sid, mgr_id, datetime(2026, 7, 29, 1, 0, tzinfo=timezone.utc))
        c2 = _close(sid, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))
        # c2 收的那批：business_date 全是 7/30（早上 8 點後）
        db.session.add_all([_audited(sid, mgr_id, 100, date(2026, 7, 30), c2.id)])
        db.session.commit()
        days = list_business_days(sid)
    labels = [d["date"] for d in days]
    # 由 c2 關閉的區間 label＝前一次結班(c1)的台灣日期＝7/29
    assert any(d["date"] == "2026-07-29" and d["before_id"] == c2.id for d in days)
    # current 區間（c2 之後）label＝c2 台灣日期＝7/30，before_id=None
    assert any(d["date"] == "2026-07-30" and d["before_id"] is None for d in days)
    # 新到舊
    assert labels == sorted(labels, reverse=True)


def test_no_day_close_gives_single_current_interval(app):
    mgr_id, sid = _seed(app)
    with app.app_context():
        db.session.add(_audited(sid, mgr_id, 50, date(2026, 7, 7)))  # 未歸班、無結班
        db.session.commit()
        days = list_business_days(sid)
    # 史上無結班 → 只有 current 區間、label=今天
    assert len(days) == 1 and days[0]["before_id"] is None
```

- [ ] **Step 2: 執行、確認失敗**

Run: `.venv/bin/python -m pytest tests/test_audit_business_days.py -q`
Expected: FAIL — `ImportError: cannot import name 'list_business_days'`（及 `_tw_date`）。

- [ ] **Step 3: 實作**

在 `app/audit/service.py` 檔頭補 import（若尚無）：

```python
from datetime import datetime, timezone, timedelta
from sqlalchemy import func
```

在 `compute_summary` 之後新增：

```python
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
```

- [ ] **Step 4: 執行、確認通過**

Run: `.venv/bin/python -m pytest tests/test_audit_business_days.py -q`
Expected: PASS（3 passed）。

- [ ] **Step 5: Commit**

```bash
git add app/audit/service.py tests/test_audit_business_days.py
git commit -m "feat(audit): list_business_days 以結班切營業日班次區間"
```

---

### Task 2: `day_shifts` — 某日期的班次結構（不含 items）

**Files:**
- Modify: `app/audit/service.py`（在 `list_business_days` 之後）
- Test: `tests/test_audit_day_shifts.py`（新建）

**Interfaces:**
- Consumes: `list_business_days`、`compute_summary`（同檔）。
- Produces:
  - `day_shifts(store_id, date_str) -> dict`：
    `{"date": str, "shifts": [{"handover_id": int|None, "type": str, "seq": int|None, "closed_at": str|None, "subtotal": float, "count": int}], "total": float, "count": int}`
    shifts 依 `closed_at` 升序、`handover_id=None`（open）殿後、`seq` 連號；已濾掉 `count==0` 的空班；不含 `items`（由 route 補）。

- [ ] **Step 1: 寫失敗測試**

```python
# tests/test_audit_day_shifts.py
from datetime import datetime, timezone, date
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense, Handover
from app.audit.service import day_shifts


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        mgr = User(name="mgr", role="manager", store_id=s.id); mgr.set_password("1234")
        db.session.add_all([mgr, Device(client_uid="dev1", store_id=s.id, is_approved=True)])
        db.session.commit()
        return mgr.id, s.id


def _close(sid, mgr_id, when, htype="day"):
    h = Handover(store_id=sid, closed_at=when, closed_by=mgr_id, type=htype)
    db.session.add(h); db.session.flush()
    return h


def _audited(sid, mgr_id, amt, bd, handover_id=None):
    return Expense(store_id=sid, created_by=mgr_id, status="audited",
                   created_at=datetime.now(timezone.utc), amount=Decimal(str(amt)),
                   amount_parse_ok=True, business_date=bd, handover_id=handover_id,
                   audited_by=mgr_id, audited_at=datetime.now(timezone.utc),
                   submitted_at=datetime.now(timezone.utc))


def test_all_morning_batch_counts_as_previous_day(app):
    """整批單 business_date 都是 7/30（>08:00），但被 7/30 早上結班收掉、
    上一次結班在 7/29 → 全算 7/29（邊界看結班不看 8 點）。使用者回報情境。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        _close(sid, mgr_id, datetime(2026, 7, 29, 1, 0, tzinfo=timezone.utc))       # 7/29 09:00 TW
        c2 = _close(sid, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))  # 7/30 10:00 TW
        db.session.add_all([_audited(sid, mgr_id, 100, date(2026, 7, 30), c2.id),
                            _audited(sid, mgr_id, 50, date(2026, 7, 30), c2.id)])
        db.session.commit()
        v29 = day_shifts(sid, "2026-07-29")
        v30 = day_shifts(sid, "2026-07-30")
    assert v29["total"] == 150.0 and v29["count"] == 2
    assert [s["handover_id"] for s in v29["shifts"]] == [c2.id]
    assert v30["shifts"] == [] and v30["total"] == 0    # 那批不在今天


def test_multi_shift_seq_and_totals(app):
    """一營業日內 2 交班 + 1 結班：seq=1,2,3、各小計與 total 正確。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        # 先前有一次結班 7/28 開啟本營業日；本日 3 個 handover
        _close(sid, mgr_id, datetime(2026, 7, 28, 2, 0, tzinfo=timezone.utc))            # 7/28 10:00 TW
        s1 = _close(sid, mgr_id, datetime(2026, 7, 29, 4, 0, tzinfo=timezone.utc), "shift")
        s2 = _close(sid, mgr_id, datetime(2026, 7, 29, 8, 0, tzinfo=timezone.utc), "shift")
        d1 = _close(sid, mgr_id, datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc), "day")
        db.session.add_all([_audited(sid, mgr_id, 100, date(2026, 7, 29), s1.id),
                            _audited(sid, mgr_id, 200, date(2026, 7, 29), s2.id),
                            _audited(sid, mgr_id, 30, date(2026, 7, 29), d1.id)])
        db.session.commit()
        v = day_shifts(sid, "2026-07-28")    # 本營業日 label＝前次結班 7/28
    seqs = [(s["seq"], s["type"], s["subtotal"]) for s in v["shifts"]]
    assert seqs == [(1, "shift", 100.0), (2, "shift", 200.0), (3, "day", 30.0)]
    assert v["total"] == 330.0 and v["count"] == 3


def test_current_interval_includes_open_block(app):
    """最後結班之後、含 open block（已打勾未結）掛在 current(今天)。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        c = _close(sid, mgr_id, datetime(2026, 7, 29, 1, 0, tzinfo=timezone.utc))
        db.session.add(_audited(sid, mgr_id, 70, date(2026, 7, 29), None))  # 未歸班、已打勾
        db.session.commit()
        label = _tw_after(c)  # 見下：current label = c 台灣日期
        v = day_shifts(sid, label)
    open_shifts = [s for s in v["shifts"] if s["handover_id"] is None]
    assert len(open_shifts) == 1 and open_shifts[0]["subtotal"] == 70.0
    assert open_shifts[0]["type"] == "open" and open_shifts[0]["seq"] is None


def _tw_after(handover):
    from app.audit.service import _tw_date
    return _tw_date(handover.closed_at).isoformat()
```

- [ ] **Step 2: 執行、確認失敗**

Run: `.venv/bin/python -m pytest tests/test_audit_day_shifts.py -q`
Expected: FAIL — `ImportError: cannot import name 'day_shifts'`。

- [ ] **Step 3: 實作**

在 `app/audit/service.py` 的 `list_business_days` 之後新增：

```python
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
```

- [ ] **Step 4: 執行、確認通過**

Run: `.venv/bin/python -m pytest tests/test_audit_day_shifts.py -q`
Expected: PASS（3 passed）。

- [ ] **Step 5: Commit**

```bash
git add app/audit/service.py tests/test_audit_day_shifts.py
git commit -m "feat(audit): day_shifts 依結班區間組班次（濾空班、seq 連號）"
```

---

### Task 3: 端點改吃新服務 + 重寫端點測試

**Files:**
- Modify: `app/audit/routes.py`（`summary_dates`、`by_date` 兩個函式本體）
- Test: `tests/test_audit_by_date.py`（**重寫**，取代舊 business_date 語意的測試）

**Interfaces:**
- Consumes: `app.audit.service.list_business_days` / `day_shifts`；既有 `_scope_store_id`、`_audit_maps`、`serialize_audit_item`、`get_storage`、`Expense.CHECKED_STATUSES`。
- Produces（回傳 JSON 形狀不變，故前端不改）：
  - `GET /audit/summary-dates` → `{"status":"ok","dates":[...]}`（新語意：區間代表日期、去重、新到舊）。
  - `GET /audit/by-date?date=D` → `{"status":"ok","date","total","count","shifts":[{...,"items":[...]}]}`。

- [ ] **Step 1: 重寫端點測試（失敗）**

用以下內容**整檔覆蓋** `tests/test_audit_by_date.py`（保留 `_seed`/`_client` 形狀、改用 handover 建真實區間；斷言新語意）：

```python
import time
from datetime import datetime, timezone, date
from decimal import Decimal
from app.extensions import db
from app.models import Store, User, Device, Expense, Handover
from app.audit.service import _tw_date


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A", code="A"); db.session.add(s); db.session.commit()
        mgr = User(name="mgr", role="manager", store_id=s.id); mgr.set_password("1234")
        db.session.add_all([mgr, Device(client_uid="dev1", store_id=s.id, is_approved=True)])
        db.session.commit()
        return mgr.id, s.id


def _client(app, uid):
    c = app.test_client(); c.set_cookie("device_uid", "dev1")
    with c.session_transaction() as sess:
        sess["user_id"] = uid; sess["_last_request_at"] = int(time.time())
    return c


def _close(sid, mgr_id, when, htype="day"):
    h = Handover(store_id=sid, closed_at=when, closed_by=mgr_id, type=htype)
    db.session.add(h); db.session.flush()
    return h


def _audited(sid, mgr_id, amt, bd, handover_id=None, day_seq=None):
    return Expense(store_id=sid, created_by=mgr_id, status="audited",
                   created_at=datetime.now(timezone.utc), amount=Decimal(str(amt)),
                   amount_parse_ok=True, business_date=bd, day_seq=day_seq,
                   handover_id=handover_id, audited_by=mgr_id,
                   audited_at=datetime.now(timezone.utc),
                   submitted_at=datetime.now(timezone.utc))


def test_cross_night_batch_all_under_previous_day(app):
    """跨夜整批（深夜 business_date=7/29 + 早上 8 點後 business_date=7/30）被 7/30 早上
    結班收掉、上一次結班在 7/29 → 選 7/29 看得到整批；選 7/30 看不到。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        _close(sid, mgr_id, datetime(2026, 7, 29, 1, 0, tzinfo=timezone.utc))       # 7/29 09:00 TW
        c2 = _close(sid, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))  # 7/30 10:00 TW
        db.session.add_all([
            _audited(sid, mgr_id, 100, date(2026, 7, 29), c2.id),   # 深夜單
            _audited(sid, mgr_id, 40, date(2026, 7, 30), c2.id),    # 早上 8 點後單
        ])
        db.session.commit()
    c = _client(app, mgr_id)
    b29 = c.get("/audit/by-date?date=2026-07-29").get_json()
    assert b29["total"] == 140.0 and b29["count"] == 2
    assert [s["handover_id"] for s in b29["shifts"]] == [c2.id]
    assert "light" in b29["shifts"][0]["items"][0]     # 帶主管端燈號
    b30 = c.get("/audit/by-date?date=2026-07-30").get_json()
    assert b30["shifts"] == [] and b30["total"] == 0.0


def test_submitted_not_in_summary(app):
    """未打勾 submitted 不進總表。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        c2 = _close(sid, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))
        e_ok = _audited(sid, mgr_id, 100, date(2026, 7, 29), c2.id)
        e_sub = Expense(store_id=sid, created_by=mgr_id, status="submitted",
                        created_at=datetime.now(timezone.utc), amount=Decimal("999"),
                        amount_parse_ok=True, business_date=date(2026, 7, 29),
                        submitted_at=datetime.now(timezone.utc))
        db.session.add_all([e_ok, e_sub]); db.session.commit()
    b = _client(app, mgr_id).get("/audit/by-date?date=2026-07-29").get_json()
    assert b["total"] == 100.0 and b["count"] == 1


def test_multi_shift_groups_seq(app):
    mgr_id, sid = _seed(app)
    with app.app_context():
        _close(sid, mgr_id, datetime(2026, 7, 28, 2, 0, tzinfo=timezone.utc))              # 開啟營業日 7/28
        s1 = _close(sid, mgr_id, datetime(2026, 7, 29, 4, 0, tzinfo=timezone.utc), "shift")
        d1 = _close(sid, mgr_id, datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc), "day")
        db.session.add_all([_audited(sid, mgr_id, 100, date(2026, 7, 29), s1.id),
                            _audited(sid, mgr_id, 30, date(2026, 7, 29), d1.id)])
        db.session.commit()
    b = _client(app, mgr_id).get("/audit/by-date?date=2026-07-28").get_json()
    shifts = b["shifts"]
    assert [(s["seq"], s["type"], s["subtotal"]) for s in shifts] == [(1, "shift", 100.0), (2, "day", 30.0)]
    assert b["total"] == 130.0


def test_doc_no_unchanged(app):
    """單號仍以各自 business_date 產出（MMDD-NN），不因歸到別的日期而變。"""
    mgr_id, sid = _seed(app)
    with app.app_context():
        c2 = _close(sid, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))
        db.session.add(_audited(sid, mgr_id, 100, date(2026, 7, 30), c2.id, day_seq=1))
        db.session.commit()
    b = _client(app, mgr_id).get("/audit/by-date?date=2026-07-29").get_json()
    assert b["shifts"][0]["items"][0]["doc_no"] == "0730-01"   # 用 7/30，不受歸日影響


def test_by_date_bad_date_400(app):
    mgr_id, sid = _seed(app)
    r = _client(app, mgr_id).get("/audit/by-date?date=notadate")
    assert r.status_code == 400


def test_by_date_scoped_to_store(app):
    mgr_id, sid = _seed(app)
    with app.app_context():
        other = Store(name="B", code="B"); db.session.add(other); db.session.commit()
        c_other = _close(other.id, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))
        c_self = _close(sid, mgr_id, datetime(2026, 7, 30, 2, 0, tzinfo=timezone.utc))
        db.session.add_all([_audited(other.id, mgr_id, 777, date(2026, 7, 29), c_other.id),
                            _audited(sid, mgr_id, 100, date(2026, 7, 29), c_self.id)])
        db.session.commit()
    b = _client(app, mgr_id).get("/audit/by-date?date=2026-07-29").get_json()
    assert b["total"] == 100.0 and b["count"] == 1


def test_summary_dates_lists_interval_labels_desc(app):
    mgr_id, sid = _seed(app)
    with app.app_context():
        _close(sid, mgr_id, datetime(2026, 7, 28, 2, 0, tzinfo=timezone.utc))       # 7/28 10:00 TW
        c2 = _close(sid, mgr_id, datetime(2026, 7, 29, 2, 0, tzinfo=timezone.utc))  # 7/29 10:00 TW
        db.session.add(_audited(sid, mgr_id, 100, date(2026, 7, 28), c2.id))
        db.session.commit()
    b = _client(app, mgr_id).get("/audit/summary-dates").get_json()
    assert b["status"] == "ok"
    # 由 c2 關的區間 label=7/28；current 區間 label=7/29
    assert "2026-07-28" in b["dates"] and "2026-07-29" in b["dates"]
    assert b["dates"] == sorted(b["dates"], reverse=True)
    assert b["dates"].count("2026-07-28") == 1     # 去重
```

- [ ] **Step 2: 執行、確認失敗**

Run: `.venv/bin/python -m pytest tests/test_audit_by_date.py -q`
Expected: FAIL（端點仍是舊 business_date 分組，多條斷言不符）。

- [ ] **Step 3: 改端點實作**

在 `app/audit/routes.py` 把 `summary_dates` 整個函式本體換成：

```python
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
```

把 `by_date` 整個函式本體換成：

```python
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
```

- [ ] **Step 4: 執行、確認通過**

Run: `.venv/bin/python -m pytest tests/test_audit_by_date.py -q`
Expected: PASS（7 passed）。

- [ ] **Step 5: 全套後端回歸**

Run: `.venv/bin/python -m pytest -q`
Expected: 全綠（若 `test_audit_summary.py` 等其他測試因舊語意失敗，逐條檢視：`compute_summary`/handover 行為未改應仍過；若有測試依賴舊 `by-date`/`summary-dates` business_date 語意，比照新語意修正該測試並於本步驟一併處理）。

- [ ] **Step 6: Commit**

```bash
git add app/audit/routes.py tests/test_audit_by_date.py
git commit -m "feat(audit): 總表 /by-date /summary-dates 改以結班班次歸日（不看 08:00）"
```

---

### Task 4: 移除員工「下一張」按鍵（獨立小改）+ bump SW 快取

**Files:**
- Modify: `app/static/js/capture.js:18`（移除 `#mb-next` 按鈕的 markup）、`:44`（移除其事件監聽）
- Modify: `app/static/sw.js:10`（`CACHE_NAME` `calc-v90` → `calc-v91`）

**Interfaces:**
- Consumes: 無（純前端移除）。
- Produces: 員工拍照畫面不再有「下一張」按鈕；拍照鍵本身已自動進下一張（既有行為）。

- [ ] **Step 1: 移除按鈕 markup**

在 `app/static/js/capture.js` 第 18 行，把含 `id="mb-next"` 的整個 `<div class="mb-cam-side">…</div>` 移除（若該 side 容器僅裝此按鈕；若還有其他元素則只移除該 `<button id="mb-next">…</button>`）。實作前先讀該檔第 10–50 行確認容器內容，只刪「下一張」相關節點、勿動取景框/拍照鍵。

- [ ] **Step 2: 移除事件監聽**

在 `app/static/js/capture.js` 第 44 行移除：

```js
container.querySelector('#mb-next').addEventListener('click', () => mbToast('請拍下一張'));
```

（若 `mbToast` 因此不再被使用，順手移除其 import 以免 lint 警告；若仍有他處使用則保留。）

- [ ] **Step 3: bump SW 快取**

在 `app/static/sw.js` 第 10 行：

```js
const CACHE_NAME = 'calc-v91';
```

- [ ] **Step 4: 前端純邏輯測試（若有）**

Run: `node --test tests/js/*.mjs`
Expected: 全綠（本改動無新增純邏輯測試；確認未破壞既有）。若 `capture.js` 無對應 node 測試，改以下一步人工驗證為準。

- [ ] **Step 5: 人工驗證（實證）**

啟本機 server：`FLASK_APP=wsgi.py SECRET_KEY=dev E2E_LOGIN_BYPASS=true .venv/bin/python -m flask run --port 5001`，用員工身分進拍照畫面，確認：①無「下一張」按鈕；②按拍照鍵仍自動進下一張。（真機/PWA 快取行為由使用者最終確認。）

- [ ] **Step 6: Commit**

```bash
git add app/static/js/capture.js app/static/sw.js
git commit -m "feat(capture): 移除員工「下一張」按鍵（拍照即自動下一張）+ bump SW calc-v91"
```

---

## Self-Review

**Spec coverage：**
- 營業日班次定義（label＝前次結班日、首區間 fallback、current＝最後結班日/今天）→ Task 1 `list_business_days`/`_first_interval_label`。✓
- 不看 08:00、跨夜/純早上批算昨天 → Task 2 `test_all_morning_batch_counts_as_previous_day`、Task 3 `test_cross_night_batch_all_under_previous_day`。✓
- 只納已打勾、未打勾留待稽核 → Task 3 `test_submitted_not_in_summary`。✓
- 多交班 seq/小計/總額 → Task 2/3 multi-shift 測試。✓
- current 區間 + open block → Task 2 `test_current_interval_includes_open_block`。✓
- 單號不變 → Task 3 `test_doc_no_unchanged`。✓
- summary-dates 為區間標籤、新到舊、去重 → Task 3 `test_summary_dates_lists_interval_labels_desc`。✓
- 前端形狀不變（JSON 同）→ 不改前端邏輯；#2「下一張」為使用者另一需求 → Task 4。✓
- 會計核銷/月報/business_date/handover 行為不動 → Global Constraints，無任務更動。✓

**Placeholder scan：** 無 TBD/TODO；每個 code step 皆含完整程式碼。Task 4 Step 1 需先讀檔確認容器結構（已明述判斷準則），非佔位。

**Type consistency：** `list_business_days`→`[{"date","before_id"}]`；`day_shifts`→`{"date","shifts":[{"handover_id","type","seq","closed_at","subtotal","count"}],"total","count"}`（route 再補 `items`）。`_tw_date`/`_first_interval_label`/`compute_summary` 簽章一致；`CHECKED_STATUSES` 值一致；`CACHE_NAME` calc-v90→v91 一致。✓
