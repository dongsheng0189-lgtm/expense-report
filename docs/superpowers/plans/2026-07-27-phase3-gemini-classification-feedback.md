# Phase 3 Gemini 分類回饋 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把會計核銷時的分類決定累積成全域「關鍵詞→分類」學習表，讓 Gemini 辨識越用越準（A 提示層讓 Gemini 類推相似品、B 覆蓋層高信心命中改建議），並給會計一個管理 UI（檢視/刪/釘選/種子）。

**Architecture:** Gemini 多輸出 `items` 關鍵詞。學習邏輯集中在 `app/learning/service.py`（normalize / resolve_category / 捕捉 / A conventions / B override / CRUD）。捕捉掛在會計核銷共同 chokepoint `_approve_one`；B 覆蓋掛在 OCR 落地 `_run_ocr`；A 由 `gemini.py` 把 conventions 傳進 `build_prompt`。會計管理走新 `learning_bp`（`role_required("accountant")`）+ reconcile 前端新分頁。

**Tech Stack:** Flask / SQLAlchemy / alembic、既有 OCR provider 介面、pytest / node --test。

## Global Constraints

- 匹配鍵 = 品名關鍵詞（Gemini 輸出的 `items`）；學習範圍 **全域**（表無 `store_id`）。
- 權威標籤 = 會計核銷（`status→reconciled`）時的最終 `category_id`；只在此捕捉。
- `resolve_category(keyword)` 唯一規則（A/B 共用）：① 有 `pinned=True` → 回該 category；② 否則某 category `count ≥ 3` 且**嚴格大於**同 keyword 其他所有 category 的 count（唯一領先）→ 回該 category；③ 否則 None。並列最高（無唯一領先且無釘選）→ None。
- 每個 keyword 至多一條釘選（pin 端點保證：釘新的先取消舊的）。手動新增 = 建立一條釘選（count=0）＝種子。
- B **只改建議 `category_id`、絕不改 status/不自動核銷**。
- 捕捉/覆蓋失敗**不得中斷**核銷或 OCR 落地（try/except；捕捉用 savepoint 隔離）。
- 管理端點**只給 `accountant`**（`role_required("accountant")`），寫入自動落在 P2-b③ CSRF 閘內。
- 時間存 UTC。關鍵詞正規化集中一處，捕捉/查詢/覆蓋/端點共用。
- 後端測試 `.venv/bin/python -m pytest -q`；前端 `node --test tests/js/*.mjs`。
- 分支 `feat/phase3-classification-feedback`。

---

### Task 1: KeywordCategoryStat model + migration

**Files:**
- Create: `app/models/keyword_category_stat.py`
- Modify: `app/models/__init__.py`
- Create: `migrations/versions/<rev>_add_keyword_category_stats.py`
- Test: `tests/test_keyword_category_stat_model.py`

**Interfaces:**
- Produces: `KeywordCategoryStat(id, keyword, category_id, count, pinned, last_seen_at)`；唯一鍵 `(keyword, category_id)`。

- [ ] **Step 1: Write the failing test**

```python
# tests/test_keyword_category_stat_model.py
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Category
from app.models.keyword_category_stat import KeywordCategoryStat


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
    yield app


def test_persist_and_unique(app):
    with app.app_context():
        c = Category(name="食品", level=1, sort=0)
        db.session.add(c); db.session.commit()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=c.id, count=1))
        db.session.commit()
        row = KeywordCategoryStat.query.one()
        assert row.pinned is False and row.count == 1
        # 同 (keyword, category_id) 再插 → IntegrityError
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=c.id, count=1))
        with pytest.raises(Exception):
            db.session.commit()
        db.session.rollback()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_keyword_category_stat_model.py -q`
Expected: FAIL（`ModuleNotFoundError: app.models.keyword_category_stat`）

- [ ] **Step 3: Create the model**

```python
# app/models/keyword_category_stat.py
from datetime import datetime, timezone
from app.extensions import db


class KeywordCategoryStat(db.Model):
    """全域「關鍵詞→分類」學習統計。會計核銷累積 count；pinned=人手釘選＝權威。"""
    __tablename__ = "keyword_category_stats"

    id = db.Column(db.Integer, primary_key=True)
    keyword = db.Column(db.String(100), nullable=False, index=True)
    category_id = db.Column(
        db.Integer, db.ForeignKey("categories.id", ondelete="CASCADE"), nullable=False
    )
    count = db.Column(db.Integer, nullable=False, default=0)
    pinned = db.Column(db.Boolean, nullable=False, default=False)
    last_seen_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    __table_args__ = (
        db.UniqueConstraint("keyword", "category_id", name="uq_kw_cat"),
    )
```

- [ ] **Step 4: Register in models package**

`app/models/__init__.py`：import 區加一行、`__all__` 加 `"KeywordCategoryStat"`。

```python
from app.models.keyword_category_stat import KeywordCategoryStat
```
`__all__` 末尾加 `"KeywordCategoryStat",`。

- [ ] **Step 5: Confirm alembic head, then write migration**

Run: `FLASK_APP=wsgi.py .venv/bin/python -m flask db heads`
記下印出的 head（本分支含 P2-c，預期 `7c334fbf38e2`）。用實際 head 當下方 `down_revision`。用不與現有檔撞號的新 revision id（可 `FLASK_APP=wsgi.py .venv/bin/python -m flask db revision -m tmp` 產生一個空檔取其 id 後刪掉，或自取一個未使用的 12 位 hex）。

```python
# migrations/versions/<rev>_add_keyword_category_stats.py
"""add keyword_category_stats (P3 classification feedback)

Revision ID: <rev>
Revises: 7c334fbf38e2
Create Date: 2026-07-27
"""
from alembic import op
import sqlalchemy as sa

revision = '<rev>'
down_revision = '7c334fbf38e2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'keyword_category_stats',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('keyword', sa.String(length=100), nullable=False),
        sa.Column('category_id', sa.Integer(), nullable=False),
        sa.Column('count', sa.Integer(), nullable=False),
        sa.Column('pinned', sa.Boolean(), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['category_id'], ['categories.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('keyword', 'category_id', name='uq_kw_cat'),
    )
    with op.batch_alter_table('keyword_category_stats', schema=None) as batch_op:
        batch_op.create_index('ix_keyword_category_stats_keyword', ['keyword'])


def downgrade():
    with op.batch_alter_table('keyword_category_stats', schema=None) as batch_op:
        batch_op.drop_index('ix_keyword_category_stats_keyword')
    op.drop_table('keyword_category_stats')
```

- [ ] **Step 6: Run test + apply migration**

Run: `.venv/bin/python -m pytest tests/test_keyword_category_stat_model.py -q` → PASS
Run: `FLASK_APP=wsgi.py .venv/bin/python -m flask db upgrade` → 套用無錯

- [ ] **Step 7: Commit**

```bash
git add app/models/keyword_category_stat.py app/models/__init__.py \
  migrations/versions/*_add_keyword_category_stats.py tests/test_keyword_category_stat_model.py
git commit -m "feat(learning): KeywordCategoryStat 模型 + migration（P3）"
```

---

### Task 2: 學習服務核心 — normalize + resolve_category

**Files:**
- Create: `app/learning/__init__.py`（空）
- Create: `app/learning/service.py`
- Test: `tests/test_learning_resolve.py`

**Interfaces:**
- Consumes: `KeywordCategoryStat`（Task 1）。
- Produces:
  - `normalize_keyword(raw) -> str`
  - `_resolve_from_rows(rows) -> int|None`（給定同一 keyword 的列，回權威 category_id）
  - `resolve_category(keyword) -> int|None`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_learning_resolve.py
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Category
from app.models.keyword_category_stat import KeywordCategoryStat
from app.learning import service


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
    yield app


def _cats(n=3):
    cs = [Category(name=f"C{i}", level=1, sort=i) for i in range(n)]
    db.session.add_all(cs); db.session.commit()
    return [c.id for c in cs]


def test_normalize():
    assert service.normalize_keyword("  Beef  ") == "beef"
    assert service.normalize_keyword("牛 肉") == "牛肉"
    assert service.normalize_keyword(None) == ""


def test_resolve_none_when_below_threshold(app):
    with app.app_context():
        a, b, _ = _cats()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=a, count=2))
        db.session.commit()
        assert service.resolve_category("牛肉") is None   # count<3


def test_resolve_unique_lead(app):
    with app.app_context():
        a, b, _ = _cats()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=a, count=4))
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=b, count=1))
        db.session.commit()
        assert service.resolve_category("牛肉") == a


def test_resolve_tie_returns_none(app):
    with app.app_context():
        a, b, _ = _cats()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=a, count=3))
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=b, count=3))
        db.session.commit()
        assert service.resolve_category("牛肉") is None   # 並列

def test_pin_overrides_higher_count(app):
    with app.app_context():
        a, b, _ = _cats()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=a, count=99))
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=b, count=1, pinned=True))
        db.session.commit()
        assert service.resolve_category("牛肉") == b   # 釘選蓋過 count
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_learning_resolve.py -q`
Expected: FAIL（`app.learning` 不存在）

- [ ] **Step 3: Create the service**

```python
# app/learning/__init__.py
```

```python
# app/learning/service.py
import re
from datetime import datetime, timezone
from app.extensions import db
from app.models.keyword_category_stat import KeywordCategoryStat


def normalize_keyword(raw):
    """關鍵詞正規化：非字串→""；trim + 英數轉小寫 + 去所有空白。"""
    if not isinstance(raw, str):
        return ""
    return re.sub(r"\s+", "", raw.strip().lower())


def _resolve_from_rows(rows):
    """給定同一 keyword 的 KeywordCategoryStat 列，回權威 category_id 或 None。
    ① 有 pinned → 該 category；② count≥3 且唯一領先 → 該 category；③ None。"""
    if not rows:
        return None
    for r in rows:
        if r.pinned:
            return r.category_id
    ordered = sorted(rows, key=lambda r: r.count, reverse=True)
    top = ordered[0]
    if top.count >= 3 and (len(ordered) == 1 or ordered[1].count < top.count):
        return top.category_id
    return None


def resolve_category(keyword):
    kw = normalize_keyword(keyword)
    if not kw:
        return None
    rows = KeywordCategoryStat.query.filter_by(keyword=kw).all()
    return _resolve_from_rows(rows)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_learning_resolve.py -q`
Expected: PASS（5 passed）

- [ ] **Step 5: Commit**

```bash
git add app/learning/ tests/test_learning_resolve.py
git commit -m "feat(learning): normalize_keyword + resolve_category（釘選優先/唯一領先）"
```

---

### Task 3: 捕捉訊號 — record_reconciled + 掛進 _approve_one

**Files:**
- Modify: `app/learning/service.py`
- Modify: `app/reconcile/routes.py`
- Test: `tests/test_learning_capture.py`

**Interfaces:**
- Consumes: `KeywordCategoryStat`、`normalize_keyword`（Task 2）。
- Produces: `record_reconciled(expense) -> None`（對 `expense.ocr_raw["items"]` 每個關鍵詞 upsert `(kw, expense.category_id)` +1；跳過條件見下）。
- 行為：`_approve_one` 於 `record_reconcile` 之後，用 savepoint 呼叫 `record_reconciled`，失敗只記 log 不中斷核銷。

- [ ] **Step 1: Write the failing test**

```python
# tests/test_learning_capture.py
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Category
from app.models.keyword_category_stat import KeywordCategoryStat
from app.learning import service


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
    yield app


class _Exp:
    """最小假 expense：只提供 record_reconciled 讀的欄位。"""
    def __init__(self, category_id, items, is_no_receipt=False):
        self.category_id = category_id
        self.is_no_receipt = is_no_receipt
        self.ocr_raw = {"items": items}


def test_capture_upserts_and_increments(app):
    with app.app_context():
        c = Category(name="食品", level=1, sort=0); db.session.add(c); db.session.commit()
        service.record_reconciled(_Exp(c.id, ["牛肉", "青菜"])); db.session.commit()
        service.record_reconciled(_Exp(c.id, ["牛肉"])); db.session.commit()
        beef = KeywordCategoryStat.query.filter_by(keyword="牛肉", category_id=c.id).one()
        veg = KeywordCategoryStat.query.filter_by(keyword="青菜", category_id=c.id).one()
        assert beef.count == 2 and veg.count == 1


def test_capture_skips(app):
    with app.app_context():
        c = Category(name="食品", level=1, sort=0); db.session.add(c); db.session.commit()
        service.record_reconciled(_Exp(None, ["牛肉"]))                  # 無分類
        service.record_reconciled(_Exp(c.id, []))                        # 無 items
        service.record_reconciled(_Exp(c.id, ["  "]))                    # 空關鍵詞
        service.record_reconciled(_Exp(c.id, ["牛肉"], is_no_receipt=True))  # 無收據
        db.session.commit()
        assert KeywordCategoryStat.query.count() == 0


def test_capture_dedupes_within_one_expense(app):
    with app.app_context():
        c = Category(name="食品", level=1, sort=0); db.session.add(c); db.session.commit()
        service.record_reconciled(_Exp(c.id, ["牛肉", "牛肉"])); db.session.commit()
        assert KeywordCategoryStat.query.filter_by(keyword="牛肉").one().count == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_learning_capture.py -q`
Expected: FAIL（`record_reconciled` 不存在）

- [ ] **Step 3: Add record_reconciled to service**

在 `app/learning/service.py` 末尾加：

```python
def record_reconciled(expense):
    """會計核銷後捕捉：對 ocr_raw.items 每個關鍵詞 upsert (kw, category) +1。
    不 commit（隨核銷交易一起）；跳過無收據/無分類/無 items/空關鍵詞；單內去重。"""
    if expense is None or getattr(expense, "is_no_receipt", False):
        return
    category_id = getattr(expense, "category_id", None)
    if category_id is None:
        return
    raw = getattr(expense, "ocr_raw", None) or {}
    items = raw.get("items") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return
    now = datetime.now(timezone.utc)
    seen = set()
    for it in items:
        kw = normalize_keyword(it)
        if not kw or kw in seen:
            continue
        seen.add(kw)
        row = KeywordCategoryStat.query.filter_by(
            keyword=kw, category_id=category_id).first()
        if row is None:
            db.session.add(KeywordCategoryStat(
                keyword=kw, category_id=category_id, count=1,
                pinned=False, last_seen_at=now))
        else:
            row.count += 1
            row.last_seen_at = now
```

- [ ] **Step 4: Hook into _approve_one**

在 `app/reconcile/routes.py`：確認頂部有 `logger`（`grep -n "getLogger" app/reconcile/routes.py`；無則加 `import logging` + `logger = logging.getLogger(__name__)`）。於 `_approve_one` 的 `record_reconcile(e, actor_id)` 之後、`return True` 之前加：

```python
    try:
        with db.session.begin_nested():
            from app.learning.service import record_reconciled
            record_reconciled(e)
    except Exception:
        logger.warning("learning capture failed for expense %s", e.id, exc_info=True)
```

- [ ] **Step 5: Add an integration test for the reconcile hook**

在 `tests/test_learning_capture.py` 末尾加（用真核銷路徑驗證 chokepoint）：

```python
def test_reconcile_hook_records(app):
    from app.models import Store, User, Expense
    from datetime import datetime, timezone
    with app.app_context():
        c = Category(name="食品", level=1, sort=0)
        store = Store(name="A", code="A")
        acct = User(name="會計", role="accountant", store_id=None)
        acct.set_password("111111")
        db.session.add_all([c, store, acct]); db.session.commit()
        e = Expense(store_id=store.id, created_by=acct.id,
                    created_at=datetime.now(timezone.utc), status="audited",
                    category_id=c.id, ocr_raw={"items": ["牛肉"]})
        db.session.add(e); db.session.commit()
        eid = e.id
    c2 = app.test_client()
    c2.set_cookie("device_uid", "devA")
    import time
    with c2.session_transaction() as s:
        s["user_id"] = acct.id; s["_last_request_at"] = int(time.time())
    r = c2.post(f"/reconcile/{eid}/approve")
    assert r.status_code == 200
    with app.app_context():
        assert KeywordCategoryStat.query.filter_by(keyword="牛肉").one().count == 1
```

> 註：`accountant` 是跨店角色、reconcile 端點 `role_required("accountant")`。若此測試因裝置/idle gate 需額外 session 欄位而失敗，比照 `tests/test_reconcile*.py` 既有登入 helper 補齊。

- [ ] **Step 6: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_learning_capture.py -q`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add app/learning/service.py app/reconcile/routes.py tests/test_learning_capture.py
git commit -m "feat(learning): 會計核銷時捕捉關鍵詞→分類（掛 _approve_one, savepoint 隔離）"
```

---

### Task 4: OCR 輸出 items — prompt + schema + gemini + mock

**Files:**
- Modify: `app/ocr/prompt.py`
- Modify: `app/ocr/gemini.py`
- Modify: `app/ocr/provider.py`
- Test: `tests/test_ocr_items.py`

**Interfaces:**
- Produces:
  - `build_response_schema()` 含 `items`（array of string，非 required）
  - Gemini/Mock provider 的結果 dict 含 `items`（預設 `[]`）
  - `build_prompt(categories, conventions=None)`（本任務先加 `items` 指示；`conventions` 參數在 Task 6 使用，本任務先加參數且預設 None、無 conventions 時行為不變）

- [ ] **Step 1: Write the failing test**

```python
# tests/test_ocr_items.py
from app.ocr.prompt import build_response_schema, build_prompt
from app.ocr.provider import MockProvider


def test_schema_has_items_not_required():
    sc = build_response_schema()
    assert sc["properties"]["items"] == {"type": "array", "items": {"type": "string"}}
    assert "items" not in sc["required"]


def test_build_prompt_mentions_items():
    p = build_prompt([{"id": 1, "科目": "食", "項目": "肉"}])
    assert "items" in p


def test_mock_provider_returns_items():
    r = MockProvider().recognize(b"x", "image/jpeg")
    assert isinstance(r.get("items"), list)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_ocr_items.py -q`
Expected: FAIL

- [ ] **Step 3: prompt.py — 加 items 指示 + schema + conventions 參數**

`build_prompt` 簽名改為 `def build_prompt(categories, conventions=None):`。在抽欄位指示裡（`3) category_id...` 那段之後、`另外回...` 之前）加一行 `items` 指示；並在回傳字串組裝時，若 `conventions` 有值則插入慣例段（本任務 conventions 一律 None，段落不出現——僅先把接點備好）。

```python
def build_prompt(categories, conventions=None):
    """categories: [{'id','科目','項目'}]；conventions: [(keyword, 分類名)] 或 None。"""
    cat_lines = "\n".join(
        f'  - id={c["id"]}: {c["科目"]} / {c["項目"]}' for c in categories
    )
    conv_block = ""
    if conventions:
        conv_lines = "\n".join(f"  - {kw} → {name}" for kw, name in conventions)
        conv_block = (
            "\n本店會計已確認的分類慣例（優先參考，並可據此類推相似品項）：\n"
            f"{conv_lines}\n"
        )
    return (
        "你是台灣門市雜支單據的辨識助理。以下影像是一張收據/發票/估價單/銷貨單。\n"
        "只辨識畫面中『最主要、最完整』的那一張單據（常有多張單疊放，忽略邊角殘單）。\n"
        "\n"
        "抽以下欄位：\n"
        "1) summary：品名摘要，一句話。多品項請濃縮（例：8 項調味料→『調味料雜貨等 8 項』），不要逐條羅列。\n"
        "2) amount：這張單『最終應付的總金額』。\n"
        "   - 認明『合計 / 總計 / 實付金額 / 銷貨金額 / 應付』這類欄位。\n"
        "   - 【重要】務必排除『現金、付現、找零、找回、收現』等收付款欄位——那不是花費金額。\n"
        "     例：單上有『現金 2000 / 找零 710 / 小計 1290 / 實付金額 1290』時，正解是 1290，絕不是 2000。\n"
        "   - 金額回純數字（去千分位逗號、去貨幣符號）。\n"
        "3) category_id：從下列清單挑最符合的 id；若都不合，回 null。\n"
        f"{cat_lines}\n"
        "4) items：這張單的主要品名關鍵詞陣列（每個 2–6 字的短詞，如『牛肉』『青菜』），"
        "濃縮、最多 5 個、不要逐條羅列整行文字；無法辨識回空陣列 []。\n"
        f"{conv_block}"
        "\n"
        "另外回：confidence（0–1，你對辨識的信心）、is_handwritten（此單金額是否為手寫）。\n"
        "以 JSON 結構化輸出。"
    )
```

`build_response_schema()`：`properties` 加 `"items": {"type": "array", "items": {"type": "string"}}`（不加進 `required`）。

- [ ] **Step 4: gemini.py — 結果加 items**

`recognize` 回傳的 dict 加一欄（`obj.get("items")`，非 list 則 `[]`）：

```python
        _items = obj.get("items")
        return {
            "summary": obj.get("summary"),
            "category_id": obj.get("category_id"),
            "amount": obj.get("amount"),
            "confidence": obj.get("confidence"),
            "is_handwritten": obj.get("is_handwritten"),
            "items": _items if isinstance(_items, list) else [],
            "raw": obj,
        }
```

- [ ] **Step 5: provider.py — MockProvider 加 items**

`MockProvider.recognize` 的預設回傳 dict 加 `"items": []`（若 `self._result` 分支存在則不動，測試可經由 `MockProvider(result=...)` 注入含 items 的結果——比照既有建構）。

```python
        return {
            "summary": "測試單據", "category_id": None, "amount": 100,
            "confidence": 0.9, "is_handwritten": False, "items": [],
            "raw": {"mock": True},
        }
```

- [ ] **Step 6: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_ocr_items.py -q`
Expected: PASS（3 passed）

- [ ] **Step 7: Commit**

```bash
git add app/ocr/prompt.py app/ocr/gemini.py app/ocr/provider.py tests/test_ocr_items.py
git commit -m "feat(learning): OCR 輸出 items 關鍵詞 + build_prompt 備 conventions 接點"
```

---

### Task 5: B 覆蓋層 — override_category + 掛進 _run_ocr

**Files:**
- Modify: `app/learning/service.py`
- Modify: `app/expenses/tasks.py`
- Test: `tests/test_learning_override.py`

**Interfaces:**
- Consumes: `_resolve_from_rows`/`normalize_keyword`（Task 2）、`KeywordCategoryStat`。
- Produces: `override_category(items, gemini_category_id) -> int|None`（回應覆蓋後的 category_id；無權威命中則回原值）。
- 行為：`_run_ocr` 於 `e.category_id = _valid_category_id(...)` 之後，用 `override_category(f.get("items"), e.category_id)` 覆蓋 `e.category_id`（try/except 包住，失敗不影響落地）。

- [ ] **Step 1: Write the failing test**

```python
# tests/test_learning_override.py
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Category
from app.models.keyword_category_stat import KeywordCategoryStat
from app.learning import service


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
    yield app


def _cats(n=3):
    cs = [Category(name=f"C{i}", level=1, sort=i) for i in range(n)]
    db.session.add_all(cs); db.session.commit()
    return [c.id for c in cs]


def test_override_applies_high_confidence(app):
    with app.app_context():
        a, b, _ = _cats()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=a, count=4))
        db.session.commit()
        assert service.override_category(["牛肉"], b) == a   # 蓋過 gemini 的 b


def test_override_keeps_gemini_when_no_hit(app):
    with app.app_context():
        a, b, _ = _cats()
        assert service.override_category(["不明"], b) == b
        assert service.override_category([], b) == b
        assert service.override_category(None, b) == b


def test_override_pin_wins_over_count(app):
    with app.app_context():
        a, b, c = _cats()
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=a, count=9))
        db.session.add(KeywordCategoryStat(keyword="青菜", category_id=b, count=1, pinned=True))
        db.session.commit()
        # 牛肉→a(count9 非釘選)、青菜→b(釘選)；釘選優先
        assert service.override_category(["牛肉", "青菜"], c) == b
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_learning_override.py -q`
Expected: FAIL（`override_category` 不存在）

- [ ] **Step 3: Add override_category to service**

在 `app/learning/service.py` 末尾加：

```python
def override_category(items, gemini_category_id):
    """B 覆蓋：items 有解析出權威分類 → 回它（多命中：釘選優先，否則 count 最高）；
    否則回 gemini_category_id 原值。"""
    if not isinstance(items, list):
        return gemini_category_id
    hits = []  # (is_pinned, count, category_id)
    for it in items:
        kw = normalize_keyword(it)
        if not kw:
            continue
        rows = KeywordCategoryStat.query.filter_by(keyword=kw).all()
        cat = _resolve_from_rows(rows)
        if cat is None:
            continue
        is_pinned = any(r.pinned and r.category_id == cat for r in rows)
        cnt = max((r.count for r in rows if r.category_id == cat), default=0)
        hits.append((is_pinned, cnt, cat))
    if not hits:
        return gemini_category_id
    hits.sort(key=lambda h: (not h[0], -h[1]))
    return hits[0][2]
```

- [ ] **Step 4: Hook into _run_ocr**

在 `app/expenses/tasks.py` 的 `_run_ocr`，`success` 分支內、`e.category_id = _valid_category_id(f.get("category_id"))` 之後、`e.ocr_raw = f.get("raw")` 前後皆可，加：

```python
                try:
                    from app.learning.service import override_category
                    e.category_id = override_category(f.get("items"), e.category_id)
                except Exception:
                    logger.warning("learning override failed for expense_id=%s", expense_id, exc_info=True)
```

- [ ] **Step 5: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_learning_override.py -q`
Expected: PASS（3 passed）

- [ ] **Step 6: Commit**

```bash
git add app/learning/service.py app/expenses/tasks.py tests/test_learning_override.py
git commit -m "feat(learning): B 覆蓋層 override_category（掛 _run_ocr，只改建議）"
```

---

### Task 6: A 提示層 — learned_conventions + 掛進 gemini build_prompt

**Files:**
- Modify: `app/learning/service.py`
- Modify: `app/ocr/gemini.py`
- Test: `tests/test_learning_conventions.py`

**Interfaces:**
- Consumes: `_resolve_from_rows`（Task 2）、`KeywordCategoryStat`、`Category`。
- Produces: `learned_conventions(limit=30) -> list[tuple[str, str]]`（`(keyword, 分類名)`，只含有權威分類者；釘選優先、其餘 count 高+近期）。
- 行為：`GeminiProvider.recognize` 呼叫 `build_prompt(categories, conventions=learned_conventions())`。

- [ ] **Step 1: Write the failing test**

```python
# tests/test_learning_conventions.py
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Category
from app.models.keyword_category_stat import KeywordCategoryStat
from app.learning import service


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
    yield app


def test_conventions_only_authoritative_pin_first(app):
    with app.app_context():
        food = Category(name="食品", level=1, sort=0)
        util = Category(name="水電", level=1, sort=1)
        low = Category(name="雜項", level=1, sort=2)
        db.session.add_all([food, util, low]); db.session.commit()
        # 牛肉：count4 唯一領先 → 收；瓦斯：釘選 → 收（且優先）；電池：count2 → 不收
        db.session.add(KeywordCategoryStat(keyword="牛肉", category_id=food.id, count=4))
        db.session.add(KeywordCategoryStat(keyword="瓦斯", category_id=util.id, count=1, pinned=True))
        db.session.add(KeywordCategoryStat(keyword="電池", category_id=low.id, count=2))
        db.session.commit()
        conv = service.learned_conventions()
        kws = [k for k, _ in conv]
        assert "電池" not in kws
        assert conv[0] == ("瓦斯", "水電")     # 釘選優先
        assert ("牛肉", "食品") in conv


def test_conventions_empty(app):
    with app.app_context():
        assert service.learned_conventions() == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_learning_conventions.py -q`
Expected: FAIL

- [ ] **Step 3: Add learned_conventions to service**

在 `app/learning/service.py` 末尾加（頂部 import 補 `from collections import defaultdict` 與 `from app.models import Category`）：

```python
def _last_ts(dt):
    """last_seen_at → epoch 秒（None→0）；SQLite 讀回可能 naive，補 UTC 再取 timestamp，
    避免 naive/aware datetime 直接比較丟 TypeError。"""
    if dt is None:
        return 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def learned_conventions(limit=30):
    """回 [(keyword, 分類名)]，只含有權威分類者；釘選優先，其餘 count 高 + 近期。"""
    by_kw = defaultdict(list)
    for r in KeywordCategoryStat.query.all():
        by_kw[r.keyword].append(r)
    cat_name = {c.id: c.name for c in Category.query.all()}
    items = []
    for kw, rs in by_kw.items():
        cat = _resolve_from_rows(rs)
        if cat is None or cat not in cat_name:
            continue
        pinned = any(r.pinned for r in rs)
        max_count = max(r.count for r in rs)
        last_ts = max((_last_ts(r.last_seen_at) for r in rs), default=0.0)
        items.append((pinned, max_count, last_ts, kw, cat))
    # 全數值排序：釘選優先(not pinned 升冪) → count 降 → 近期降
    items.sort(key=lambda t: (not t[0], -t[1], -t[2]))
    return [(kw, cat_name[cat]) for _, _, _, kw, cat in items[:limit]]
```

- [ ] **Step 4: Wire into gemini.recognize**

`app/ocr/gemini.py`：`from app.learning.service import learned_conventions`，把 `build_prompt(categories)` 改為 `build_prompt(categories, conventions=learned_conventions())`。

- [ ] **Step 5: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_learning_conventions.py -q`
Expected: PASS（2 passed）

- [ ] **Step 6: Commit**

```bash
git add app/learning/service.py app/ocr/gemini.py tests/test_learning_conventions.py
git commit -m "feat(learning): A 提示層 learned_conventions（釘選優先，餵進 Gemini prompt）"
```

---

### Task 7: 會計管理端點 — learning_bp（CRUD）

**Files:**
- Modify: `app/learning/service.py`
- Create: `app/learning/routes.py`
- Modify: `app/__init__.py`
- Test: `tests/test_learning_endpoints.py`

**Interfaces:**
- Consumes: 服務層 CRUD（本任務新增）+ `current_user`/`role_required`。
- Produces（service）：`list_grouped()`、`pin(keyword, category_id)`、`unpin(keyword, category_id)`、`delete_row(keyword, category_id)`、`delete_keyword(keyword)`；皆回 bool/資料，`pin` 保證每 keyword 至多一釘、列不存在則建立（種子）。
- Produces（routes）：`learning_bp`（url_prefix `/reconcile/learning`），端點見 spec §10。

- [ ] **Step 1: Write the failing test**

```python
# tests/test_learning_endpoints.py
import time
import pytest
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Category, User, Store, Device
from app.models.keyword_category_stat import KeywordCategoryStat
from app.learning import service


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        store = Store(name="A", code="A")
        food = Category(name="食品", level=1, sort=0)
        acct = User(name="會計", role="accountant", store_id=None); acct.set_password("111111")
        emp = User(name="員工", role="employee", store_id=None); emp.set_password("222222")
        db.session.add_all([store, food, acct, emp]); db.session.commit()
        db.session.add(Device(client_uid="devA", is_approved=True, bound_user_id=acct.id))
        db.session.add(Device(client_uid="devE", is_approved=True, bound_user_id=emp.id))
        db.session.commit()
        app._ids = {"acct": acct.id, "emp": emp.id, "food": food.id}
    yield app


def _login(app, uid_name, dev):
    c = app.test_client(); c.set_cookie("device_uid", dev)
    with c.session_transaction() as s:
        s["user_id"] = app._ids[uid_name]; s["_last_request_at"] = int(time.time())
    return c


def test_endpoints_accountant_only(app):
    c = _login(app, "emp", "devE")
    assert c.get("/reconcile/learning").status_code == 403


def test_pin_creates_seed_and_resolves(app):
    c = _login(app, "acct", "devA")
    r = c.post("/reconcile/learning/pin", json={"keyword": "牛肉", "category_id": app._ids["food"]})
    assert r.status_code == 200
    with app.app_context():
        assert service.resolve_category("牛肉") == app._ids["food"]   # 種子立即生效


def test_pin_cancels_old_pin(app):
    c = _login(app, "acct", "devA")
    with app.app_context():
        other = Category(name="其他", level=1, sort=9); db.session.add(other); db.session.commit()
        oid = other.id
    c.post("/reconcile/learning/pin", json={"keyword": "牛肉", "category_id": app._ids["food"]})
    c.post("/reconcile/learning/pin", json={"keyword": "牛肉", "category_id": oid})
    with app.app_context():
        pins = KeywordCategoryStat.query.filter_by(keyword="牛肉", pinned=True).all()
        assert len(pins) == 1 and pins[0].category_id == oid


def test_delete_row_and_keyword(app):
    c = _login(app, "acct", "devA")
    fid = app._ids["food"]
    c.post("/reconcile/learning/pin", json={"keyword": "牛肉", "category_id": fid})
    resp = c.delete("/reconcile/learning/row", json={"keyword": "牛肉", "category_id": fid})
    assert resp.status_code == 200
    with app.app_context():
        assert KeywordCategoryStat.query.filter_by(keyword="牛肉").count() == 0
```

> 若 test client 的 `DELETE + json` 寫法在本專案版本不便，改用 `c.delete("/reconcile/learning/row", json=...)`（Flask/Werkzeug 支援 `client.delete`）。實作者以實際可跑的寫法為準，維持斷言不變。

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_learning_endpoints.py -q`
Expected: FAIL（端點 404/blueprint 未註冊）

- [ ] **Step 3: Add CRUD to service**

在 `app/learning/service.py` 末尾加：

```python
def _valid_category(category_id):
    from app.models import Category
    if isinstance(category_id, bool) or category_id is None:
        return None
    try:
        cid = int(category_id)
    except (TypeError, ValueError):
        return None
    return cid if db.session.get(Category, cid) is not None else None


def list_grouped():
    """回 [{keyword, chosen_category_id, rows:[{category_id, category_name, count, pinned, last_seen_at}]}]。"""
    from collections import defaultdict
    from app.models import Category
    cat_name = {c.id: c.name for c in Category.query.all()}
    by_kw = defaultdict(list)
    for r in KeywordCategoryStat.query.all():
        by_kw[r.keyword].append(r)
    out = []
    for kw, rs in sorted(by_kw.items()):
        out.append({
            "keyword": kw,
            "chosen_category_id": _resolve_from_rows(rs),
            "rows": [{
                "category_id": r.category_id,
                "category_name": cat_name.get(r.category_id),
                "count": r.count, "pinned": r.pinned,
                "last_seen_at": r.last_seen_at.isoformat() if r.last_seen_at else None,
            } for r in sorted(rs, key=lambda x: x.count, reverse=True)],
        })
    return out


def pin(keyword, category_id):
    kw = normalize_keyword(keyword)
    cid = _valid_category(category_id)
    if not kw or cid is None:
        return False
    for r in KeywordCategoryStat.query.filter_by(keyword=kw, pinned=True).all():
        if r.category_id != cid:
            r.pinned = False
    row = KeywordCategoryStat.query.filter_by(keyword=kw, category_id=cid).first()
    if row is None:
        db.session.add(KeywordCategoryStat(
            keyword=kw, category_id=cid, count=0, pinned=True,
            last_seen_at=datetime.now(timezone.utc)))
    else:
        row.pinned = True
    db.session.commit()
    return True


def unpin(keyword, category_id):
    kw = normalize_keyword(keyword)
    cid = _valid_category(category_id)
    if not kw or cid is None:
        return False
    row = KeywordCategoryStat.query.filter_by(keyword=kw, category_id=cid).first()
    if row:
        row.pinned = False
        db.session.commit()
    return True


def delete_row(keyword, category_id):
    kw = normalize_keyword(keyword)
    cid = _valid_category(category_id)
    if not kw or cid is None:
        return False
    KeywordCategoryStat.query.filter_by(keyword=kw, category_id=cid).delete()
    db.session.commit()
    return True


def delete_keyword(keyword):
    kw = normalize_keyword(keyword)
    if not kw:
        return False
    KeywordCategoryStat.query.filter_by(keyword=kw).delete()
    db.session.commit()
    return True
```

- [ ] **Step 4: Create routes.py**

```python
# app/learning/routes.py
from flask import Blueprint, request, jsonify
from app.auth.decorators import role_required
from app.learning import service

learning_bp = Blueprint("learning", __name__, url_prefix="/reconcile/learning")


@learning_bp.get("")
@role_required("accountant")
def list_learning():
    return jsonify(status="ok", groups=service.list_grouped())


@learning_bp.post("/pin")
@role_required("accountant")
def pin_learning():
    d = request.get_json(silent=True) or {}
    ok = service.pin(d.get("keyword"), d.get("category_id"))
    return (jsonify(status="ok"), 200) if ok else (jsonify(status="error", message="bad input"), 400)


@learning_bp.post("/unpin")
@role_required("accountant")
def unpin_learning():
    d = request.get_json(silent=True) or {}
    ok = service.unpin(d.get("keyword"), d.get("category_id"))
    return (jsonify(status="ok"), 200) if ok else (jsonify(status="error", message="bad input"), 400)


@learning_bp.delete("/row")
@role_required("accountant")
def delete_learning_row():
    d = request.get_json(silent=True) or {}
    ok = service.delete_row(d.get("keyword"), d.get("category_id"))
    return (jsonify(status="ok"), 200) if ok else (jsonify(status="error", message="bad input"), 400)


@learning_bp.delete("/keyword")
@role_required("accountant")
def delete_learning_keyword():
    d = request.get_json(silent=True) or {}
    ok = service.delete_keyword(d.get("keyword"))
    return (jsonify(status="ok"), 200) if ok else (jsonify(status="error", message="bad input"), 400)
```

- [ ] **Step 5: Register blueprint**

`app/__init__.py`：在 `reconcile_bp` 註冊附近加：
```python
    from app.learning.routes import learning_bp
    app.register_blueprint(learning_bp)
```
（import 放檔案既有 blueprint import 區或就地 import，比照現有風格。）

- [ ] **Step 6: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_learning_endpoints.py -q`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add app/learning/service.py app/learning/routes.py app/__init__.py tests/test_learning_endpoints.py
git commit -m "feat(learning): 會計管理端點 learning_bp（列表/釘選/取消/刪列/刪關鍵詞）"
```

---

### Task 8: 前端 — 分類學習分頁 + rcApi 方法

**Files:**
- Create: `app/static/js/learning_pane.js`
- Modify: `app/static/js/reconcile_api.js`
- Modify: `app/static/js/reconcile.js`
- Test: `tests/js/learning_pane.test.mjs`

**Interfaces:**
- Consumes: 學習端點（Task 7）。
- Produces:
  - `learning_pane.js`：`badgeFor(group)`（純函式，回徽章文字：釘選/高信心/學習中）+ `renderLearning(container, api)`（掛載取數、DOM 操作）。
  - `rcApi` 新增：`learningList()`、`learningPin(payload)`、`learningUnpin(payload)`、`learningDeleteRow(payload)`、`learningDeleteKeyword(payload)`。

- [ ] **Step 1: Write the failing node test（純邏輯）**

```javascript
// tests/js/learning_pane.test.mjs
import { test } from 'node:test';
import assert from 'node:assert';
import { badgeFor } from '../../app/static/js/learning_pane.js';

test('釘選群組回「釘選」', () => {
  assert.strictEqual(badgeFor({ chosen_category_id: 5, rows: [{ category_id: 5, pinned: true, count: 0 }] }), '釘選');
});

test('高信心（count≥3 唯一領先、非釘選）回「高信心」', () => {
  assert.strictEqual(badgeFor({ chosen_category_id: 5, rows: [{ category_id: 5, pinned: false, count: 4 }, { category_id: 6, pinned: false, count: 1 }] }), '高信心');
});

test('無權威（chosen 為 null）回「學習中」', () => {
  assert.strictEqual(badgeFor({ chosen_category_id: null, rows: [{ category_id: 5, pinned: false, count: 2 }] }), '學習中');
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `node --test tests/js/learning_pane.test.mjs`
Expected: FAIL（模組不存在）

- [ ] **Step 3: Create learning_pane.js**

```javascript
// app/static/js/learning_pane.js
// 會計「分類學習」分頁：檢視/釘選/取消/刪列/刪關鍵詞。
import { escapeHtml } from './admin_util.js';

export function badgeFor(group) {
  const chosen = group.chosen_category_id;
  if (chosen == null) return '學習中';
  const row = (group.rows || []).find((r) => r.category_id === chosen);
  if (row && row.pinned) return '釘選';
  return '高信心';
}

export async function renderLearning(container, api) {
  container.innerHTML = '<div class="wk-empty">載入中…</div>';
  const { status, data } = await api.learningList();
  if (status !== 200 || data.status !== 'ok') {
    container.innerHTML = '<div class="wk-empty">載入失敗</div>';
    return;
  }
  const groups = data.groups || [];
  if (!groups.length) {
    container.innerHTML = '<div class="wk-empty">尚無學習資料（會計核銷後累積，或手動新增釘選）</div>';
    return;
  }
  const rowsHtml = groups.map((g) => `
    <tr>
      <td data-label="關鍵詞">${escapeHtml(g.keyword)}</td>
      <td data-label="採用">${escapeHtml((g.rows.find((r) => r.category_id === g.chosen_category_id) || {}).category_name || '—')}
        <span class="wk-badge">${badgeFor(g)}</span></td>
      <td data-label="分佈">${g.rows.map((r) => `${escapeHtml(r.category_name || '?')}×${r.count}${r.pinned ? '📌' : ''}`).join('、')}</td>
      <td class="wk-rowbtns">
        <button class="wk-btn wk-btn-danger-soft" data-act="delkw" data-kw="${escapeHtml(g.keyword)}" type="button">刪除</button>
      </td>
    </tr>`).join('');
  container.innerHTML = `
    <div class="wk-card">
      <div class="wk-card-head"><span class="wk-card-title">分類學習</span></div>
      <div class="table-wrap"><table class="wk-table">
        <thead><tr><th>關鍵詞</th><th>採用分類</th><th>分佈</th><th>操作</th></tr></thead>
        <tbody>${rowsHtml}</tbody>
      </table></div>
    </div>`;
  container.querySelectorAll('[data-act="delkw"]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!confirm(`確定刪除關鍵詞「${btn.dataset.kw}」的所有學習？`)) return;
      await api.learningDeleteKeyword({ keyword: btn.dataset.kw });
      renderLearning(container, api);
    });
  });
}
```

> 手動新增（種子）與逐列釘選/取消/刪列的 UI 可在本分頁再加表單/按鈕；v1 先落地「檢視 + 刪關鍵詞」與後端全套端點，其餘操作按鈕在真機 QA 後按需補（端點已齊、屬前端疊加）。若實作者有餘裕可一併加「新增釘選」表單（呼叫 `api.learningPin`）。

- [ ] **Step 4: Add rcApi methods**

`app/static/js/reconcile_api.js` 的 `export const rcApi = {` 內加：

```javascript
  learningList: () => j('/reconcile/learning'),
  learningPin: (p) => j('/reconcile/learning/pin', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) }),
  learningUnpin: (p) => j('/reconcile/learning/unpin', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) }),
  learningDeleteRow: (p) => j('/reconcile/learning/row', { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) }),
  learningDeleteKeyword: (p) => j('/reconcile/learning/keyword', { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) }),
```

- [ ] **Step 5: Wire pane into reconcile.js**

在 `app/static/js/reconcile.js` 既有分頁/tab 切換處，加一個「分類學習」分頁，選中時呼叫 `renderLearning(container, rcApi)`。頂部 import 加 `import { renderLearning } from './learning_pane.js';`。實作者先 `grep -n "tab\|pane\|分頁\|switch" app/static/js/reconcile.js` 找既有分頁機制，比照月報表/待核銷分頁的掛法加一個入口。DOM 互動屬手動 QA。

- [ ] **Step 6: Run tests + regression**

Run: `node --test tests/js/learning_pane.test.mjs` → PASS
Run: `node --test tests/js/*.mjs` → 全綠
Run: `.venv/bin/python -m pytest -q` → 全綠（後端未動，確認無回歸）

- [ ] **Step 7: Commit**

```bash
git add app/static/js/learning_pane.js app/static/js/reconcile_api.js app/static/js/reconcile.js tests/js/learning_pane.test.mjs
git commit -m "feat(learning): 會計分類學習分頁 + rcApi 方法"
```

---

## 手動 QA（真機/桌面，本 plan 後）

- 會計登入 → 「分類學習」分頁：核銷幾張含 items 的單後，關鍵詞出現、count 累積、徽章正確。
- 手動新增釘選（種子）→ 立即成為「採用分類」；再核銷相反分類，釘選仍優先。
- 刪關鍵詞/刪列 → 清掉；學壞的規則可即時修掉。
- 真圖 OCR（`OCR_PROVIDER=gemini`）確認 Gemini 有回 items、A 慣例段有進 prompt（可暫時 log prompt 檢視）、B 覆蓋在重複品項上生效。

## Self-Review 對照（spec → task）

- §5 OCR items（prompt/schema/gemini/mock）→ Task 4 ✓
- §6 KeywordCategoryStat + resolve_category（釘選/唯一領先/並列 None）→ Task 1, 2 ✓
- §7 捕捉（核銷 chokepoint _approve_one、跳過條件、savepoint 不中斷）→ Task 3 ✓
- §8 B override（只改建議、釘選優先、多命中）→ Task 5 ✓
- §9 A conventions（釘選優先 top-N、空表不加）→ Task 6 ✓
- §10 管理端點（accountant-only、pin 取消舊釘+種子、unpin/刪列/刪關鍵詞）+ 前端分頁 → Task 7, 8 ✓
- §11 測試（各項）→ 各 task 測試 ✓
