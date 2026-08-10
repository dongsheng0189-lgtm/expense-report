import time
from app.extensions import db
from app.models import Store, User, Device, Category


def _seed(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A店", code="A"); db.session.add(s); db.session.commit()
        u = User(name="員工A", role="employee", store_id=s.id); u.set_password("0000")
        dev = Device(client_uid="devEmp", store_id=s.id, is_approved=True)
        p = Category(name="廚房支出", level=1, sort=1)
        db.session.add_all([u, dev, p]); db.session.commit()
        c1 = Category(name="食材", level=2, parent_id=p.id, sort=1)
        c2 = Category(name="中廚物料", level=2, parent_id=p.id, sort=2)
        inactive = Category(name="停用項", level=2, parent_id=p.id, sort=3, active=False)
        db.session.add_all([c1, c2, inactive]); db.session.commit()
        return s.id, u.id


def _client(app, user_id):
    c = app.test_client(); c.set_cookie("device_uid", "devEmp")
    with c.session_transaction() as sess:
        sess["user_id"] = user_id; sess["_last_request_at"] = int(time.time())
    return c


def test_categories_flat_list(app):
    # 2026-08-07 起選單改扁平（原本是 [{name, items:[…]}] 的樹）：只回可選的細項，
    # 有子項的大類「廚房支出」不出現在選單裡（它不能被選）。
    sid, uid = _seed(app)
    c = _client(app, uid)
    body = c.get("/expenses/categories").get_json()
    assert body["status"] == "ok"
    assert all("items" not in x for x in body["categories"])
    names = [x["name"] for x in body["categories"]]
    assert names == ["食材", "中廚物料"]        # 依 sort、排除停用
    assert "廚房支出" not in names


def test_categories_requires_login(app):
    _seed(app)
    c = app.test_client(); c.set_cookie("device_uid", "devEmp")
    assert c.get("/expenses/categories").status_code == 401


# ---------- ③ 「神秘彩金」「公關費」會計專用（spec 2026-07-31-accountant-
# reconcile-adjustments-design.md 問題③）：非會計角色的分類選單濾掉這兩項。----------

def _seed_accountant_only(app):
    with app.app_context():
        db.create_all()
        s = Store(name="A店", code="A"); db.session.add(s); db.session.commit()
        emp = User(name="員工A", role="employee", store_id=s.id); emp.set_password("0000")
        mgr = User(name="主管A", role="manager", store_id=s.id); mgr.set_password("0000")
        acct = User(name="會計", role="accountant")  # 跨店角色，不吃 store_id
        acct.set_password("0000")
        dev = Device(client_uid="devEmp", store_id=s.id, is_approved=True)
        p = Category(name="其他費用", level=1, sort=1)
        db.session.add_all([emp, mgr, acct, dev, p]); db.session.commit()
        secret = Category(name="神秘彩金", level=2, parent_id=p.id, sort=1)
        pr = Category(name="公關費", level=2, parent_id=p.id, sort=2)
        misc = Category(name="誤差", level=2, parent_id=p.id, sort=3)
        db.session.add_all([secret, pr, misc]); db.session.commit()
        return {"employee_id": emp.id, "manager_id": mgr.id, "accountant_id": acct.id}


def _client_for(app, user_id, with_device=True):
    c = app.test_client()
    if with_device:
        c.set_cookie("device_uid", "devEmp")
    with c.session_transaction() as sess:
        sess["user_id"] = user_id; sess["_last_request_at"] = int(time.time())
    return c


def _other_expense_items(body):
    # 選單已改扁平（無大類分組），直接看整份清單的項目名稱
    return [x["name"] for x in body["categories"]]


def test_categories_hides_accountant_only_for_employee(app):
    ids = _seed_accountant_only(app)
    c = _client_for(app, ids["employee_id"])
    body = c.get("/expenses/categories").get_json()
    names = _other_expense_items(body)
    assert "神秘彩金" not in names
    assert "公關費" not in names
    assert "誤差" in names        # 一般項目不受影響


def test_categories_hides_accountant_only_for_manager(app):
    ids = _seed_accountant_only(app)
    c = _client_for(app, ids["manager_id"])
    body = c.get("/expenses/categories").get_json()
    names = _other_expense_items(body)
    assert "神秘彩金" not in names
    assert "公關費" not in names


def test_categories_shows_accountant_only_for_accountant(app):
    ids = _seed_accountant_only(app)
    c = _client_for(app, ids["accountant_id"], with_device=False)
    body = c.get("/expenses/categories").get_json()
    names = _other_expense_items(body)
    assert "神秘彩金" in names
    assert "公關費" in names
    assert "誤差" in names


# ---------- ④ 選單扁平化 + 常用排前面 + 隱藏 4 項（spec 2026-08-07-audit-and-
# category-adjustments-design.md 第 4 項）。排序與隱藏全在讀取時用程式碼處理，
# 不寫資料庫任何欄位（不動 sort/active/seed）。----------

def _seed_full(app):
    """用正式 CATEGORY_DATA 建全套分類——常用排序與隱藏 4 項要有真資料才驗得出來。"""
    from app.seeds.seed_categories import seed_categories
    with app.app_context():
        db.create_all()
        s = Store(name="A店", code="A"); db.session.add(s); db.session.commit()
        emp = User(name="員工A", role="employee", store_id=s.id); emp.set_password("0000")
        acct = User(name="會計", role="accountant"); acct.set_password("0000")
        dev = Device(client_uid="devEmp", store_id=s.id, is_approved=True)
        db.session.add_all([emp, acct, dev]); db.session.commit()
        seed_categories()
        return {"employee_id": emp.id, "accountant_id": acct.id}


def _names(app, user_id, with_device=True):
    c = _client_for(app, user_id, with_device=with_device)
    body = c.get("/expenses/categories").get_json()
    assert body["status"] == "ok"
    return [x["name"] for x in body["categories"]]


def test_categories_is_flat_and_ordered(app):
    ids = _seed_full(app)
    c = _client_for(app, ids["employee_id"])
    cats = c.get("/expenses/categories").get_json()["categories"]
    assert all("items" not in x for x in cats)          # 不再是樹
    names = [x["name"] for x in cats]
    assert names[:3] == ["特支", "雜項支出", "誤差"]     # 無子類的 level-1「特支」要能選、排第一
    assert "薪資費用" not in names                       # 有子項的大類不出現在選單
    assert "廚房支出" not in names


def test_categories_hidden_are_filtered(app):
    ids = _seed_full(app)
    names = _names(app, ids["employee_id"])
    for n in ("中廚修繕費", "擋退招/補客", "年終獎金", "激勵獎金"):
        assert n not in names


def test_categories_hidden_visible_for_accountant(app):
    """2026-08-10 使用者裁決「會計要全部看到帳務跟分類」：隱藏只對員工/主管生效。
    會計要能用這 4 項補登舊帳、也要能在核銷頁把舊單改回這 4 項。"""
    ids = _seed_full(app)
    names = _names(app, ids["accountant_id"], with_device=False)
    for n in ("中廚修繕費", "擋退招/補客", "年終獎金", "激勵獎金"):
        assert n in names


def test_categories_order_follows_constant(app):
    """CATEGORY_ORDER 裡有的（且沒被隱藏的）依指定順序排最前面。"""
    from app.seeds.categories_data import CATEGORY_ORDER, HIDDEN_CATEGORIES
    ids = _seed_full(app)
    names = _names(app, ids["employee_id"])
    want = [n for n in CATEGORY_ORDER if n not in HIDDEN_CATEGORIES]
    assert names[:len(want)] == want


# spec 2026-08-07-audit-and-category-adjustments-design.md:109 逐字列舉的「其餘 36 項」。
# 它等於 CATEGORY_DATA 的宣告順序（大類序 × 大類內序）＝「分類群組內聚」的原順序。
SPEC_TAIL = [
    "薪資提存", "津貼", "留停員工薪資",
    "房租", "停車場租金", "車位租金", "管理費",
    "視訊費", "房屋租賃稅",
    "勞退金", "公共安全申報", "消防安檢申報", "公共意外險", "產物險", "其他保險費",
    "現場獎", "會員禮品", "會員活動",
    "其他機台維修費", "掛畫維修",
    "食材", "中廚食材", "中廚物料", "中廚禮品", "中廚茶葉", "中廚雜項支出",
    "廣告費", "簡訊費", "美工製作費",
    "神秘彩金", "代書帳務費", "律師顧問費", "裝修工程費", "團康費用", "公益活動", "公關費",
]


def _declaration_order():
    """CATEGORY_DATA 的宣告順序攤平（無子項的大類就是它自己，如「特支」）。"""
    from app.seeds.categories_data import CATEGORY_DATA
    out = []
    for top, items in CATEGORY_DATA.items():
        if not items:
            out.append(top)
        out.extend(items)
    return out


def test_spec_tail_equals_declaration_order():
    """先釘住前提：spec 列舉的 36 項就是 CATEGORY_DATA 的宣告順序（扣掉常用 34 與隱藏 4）。
    這條在 CATEGORY_DATA 被改動時會先響，避免下面兩條的預期值悄悄失去依據。"""
    from app.seeds.categories_data import CATEGORY_ORDER, HIDDEN_CATEGORIES
    skip = set(CATEGORY_ORDER) | HIDDEN_CATEGORIES
    assert SPEC_TAIL == [n for n in _declaration_order() if n not in skip]


def test_unlisted_categories_keep_declaration_order(app):
    """不在 CATEGORY_ORDER 裡的，照 CATEGORY_DATA 的宣告順序（大類內聚）接在後面。
    不能只靠 order_by(Category.sort)：sort 是「在自己大類底下的第幾個」，扁平化後直接
    拿來排會變成跨大類交錯（所有大類的第 0 個、再所有第 1 個…）。整段比對才抓得到。"""
    from app.seeds.categories_data import (
        ACCOUNTANT_ONLY_CATEGORIES, CATEGORY_ORDER, HIDDEN_CATEGORIES)
    ids = _seed_full(app)
    names = _names(app, ids["employee_id"])
    tail = names[len([n for n in CATEGORY_ORDER if n not in HIDDEN_CATEGORIES]):]
    assert tail == [n for n in SPEC_TAIL if n not in ACCOUNTANT_ONLY_CATEGORIES]


def test_unlisted_categories_keep_declaration_order_for_accountant(app):
    """會計看得到全部，隱藏 4 項也要落在宣告順序的原位（不是被推到最後）。"""
    from app.seeds.categories_data import CATEGORY_ORDER
    ids = _seed_full(app)
    names = _names(app, ids["accountant_id"], with_device=False)
    tail = names[len(CATEGORY_ORDER):]
    assert tail == [n for n in _declaration_order() if n not in set(CATEGORY_ORDER)]


def test_menu_sort_key_is_unique_without_id_tiebreak(app):
    """排序鍵在補上 id 之前就必須唯一：相等鍵在 Postgres（prod）沒有任何順序保證，
    SQLite 照 rowid 回來會給出假的安全感，線上尾段順序可能與本機不同。"""
    from app.expenses.routes import _menu_order_key
    _seed_full(app)
    with app.app_context():
        rows = Category.query.filter_by(active=True).all()
        key = _menu_order_key(rows)
        keys = [key(r)[:-1] for r in rows]      # 去掉最後的 id tiebreaker
        assert len(set(keys)) == len(keys)


def test_accountant_only_still_filtered_after_flatten(app):
    """扁平化不該改變會計專用的角色過濾行為。"""
    ids = _seed_full(app)
    emp_names = _names(app, ids["employee_id"])
    assert "神秘彩金" not in emp_names and "公關費" not in emp_names
    acct_names = _names(app, ids["accountant_id"], with_device=False)
    assert "神秘彩金" in acct_names and "公關費" in acct_names


def test_categories_endpoint_writes_nothing_to_db(app):
    """這一項完全不動資料庫：呼叫前後 sort/active 一個都沒變。"""
    ids = _seed_full(app)
    with app.app_context():
        before = {(c.id, c.sort, c.active, c.parent_id) for c in Category.query.all()}
    _names(app, ids["employee_id"])
    with app.app_context():
        assert {(c.id, c.sort, c.active, c.parent_id) for c in Category.query.all()} == before


def test_categories_count_matches_spec(app):
    """spec 明列：可選共 74 項。會計不濾任何分類 → 74；員工/主管濾掉隱藏 4 項與
    「神秘彩金/公關費」→ 74 − 4 − 2 = 68。鎖住總數才抓得到「濾太多」或「濾太少」。"""
    ids = _seed_full(app)
    assert len(_names(app, ids["accountant_id"], with_device=False)) == 74
    assert len(_names(app, ids["employee_id"])) == 68


def test_order_and_hidden_constants_match_real_data(app):
    """兩個常數裡的名稱都必須真的存在於 CATEGORY_DATA——打錯字會靜默失效（排序沒生效、
    該隱藏的沒隱藏），這裡直接擋下來。"""
    from app.seeds.categories_data import (
        CATEGORY_DATA, CATEGORY_ORDER, HIDDEN_CATEGORIES)
    known = set(CATEGORY_DATA) | {i for v in CATEGORY_DATA.values() for i in v}
    assert [n for n in CATEGORY_ORDER if n not in known] == []
    assert [n for n in HIDDEN_CATEGORIES if n not in known] == []
    assert len(CATEGORY_ORDER) == len(set(CATEGORY_ORDER))   # 無重複
