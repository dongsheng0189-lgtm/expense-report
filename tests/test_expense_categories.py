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


def test_categories_hidden_also_filtered_for_accountant(app):
    """隱藏 4 項是「不再使用」，會計端也不該再選到（只有歷史單據看得到名稱）。"""
    ids = _seed_full(app)
    names = _names(app, ids["accountant_id"], with_device=False)
    for n in ("中廚修繕費", "擋退招/補客", "年終獎金", "激勵獎金"):
        assert n not in names


def test_categories_order_follows_constant(app):
    """CATEGORY_ORDER 裡有的（且沒被隱藏的）依指定順序排最前面。"""
    from app.seeds.categories_data import CATEGORY_ORDER, HIDDEN_CATEGORIES
    ids = _seed_full(app)
    names = _names(app, ids["employee_id"])
    want = [n for n in CATEGORY_ORDER if n not in HIDDEN_CATEGORIES]
    assert names[:len(want)] == want


def test_unlisted_categories_keep_original_order(app):
    """不在 CATEGORY_ORDER 裡的維持資料庫原本順序接在後面——日後新增分類不必改清單。"""
    from app.seeds.categories_data import CATEGORY_ORDER, HIDDEN_CATEGORIES
    ids = _seed_full(app)
    names = _names(app, ids["employee_id"])
    tail = names[len([n for n in CATEGORY_ORDER if n not in HIDDEN_CATEGORIES]):]
    assert tail.index("薪資提存") < tail.index("津貼")   # 原始相對順序不變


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
    """spec 明列：可選 74 項 − 隱藏 4 = 會計 70 項，員工再少「神秘彩金/公關費」= 68 項。
    鎖住總數才抓得到「濾太多」或「濾太少」。"""
    ids = _seed_full(app)
    assert len(_names(app, ids["accountant_id"], with_device=False)) == 70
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
