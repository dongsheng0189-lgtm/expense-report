import re
from collections import defaultdict
from datetime import datetime, timezone
from app.extensions import db
from app.models import Category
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


def override_category(items, gemini_category_id):
    """B 覆蓋：items 有解析出權威分類 → 回它（多命中：釘選優先，否則 count 最高）；
    否則回 gemini_category_id 原值。"""
    if not isinstance(items, list):
        return gemini_category_id
    # 只認員工選單上選得到的分類：舊釘選/統計仍可能指向「已隱藏」或「會計專用」的分類，
    # 覆蓋進新單會讓分類欄出現一個選不到的值，主管一打勾就被靜默清成 null。
    # 與 categories()／gemini.py 共用同一組常數，不另建第二份清單。
    from app.seeds.categories_data import (
        ACCOUNTANT_ONLY_CATEGORIES, HIDDEN_CATEGORIES)
    excluded = ACCOUNTANT_ONLY_CATEGORIES | HIDDEN_CATEGORIES
    active_ids = {c.id for c in Category.query.filter_by(active=True).all()
                  if c.name not in excluded}
    hits = []  # (is_pinned, count, category_id)
    for it in items:
        kw = normalize_keyword(it)
        if not kw:
            continue
        rows = KeywordCategoryStat.query.filter_by(keyword=kw).all()
        cat = _resolve_from_rows(rows)
        if cat is None or cat not in active_ids:
            continue
        is_pinned = any(r.pinned and r.category_id == cat for r in rows)
        cnt = max((r.count for r in rows if r.category_id == cat), default=0)
        hits.append((is_pinned, cnt, cat))
    if not hits:
        return gemini_category_id
    hits.sort(key=lambda h: (not h[0], -h[1]))
    return hits[0][2]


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
    cat_name = {c.id: c.name for c in Category.query.filter_by(active=True).all()}
    items = []
    for kw, rs in by_kw.items():
        cat = _resolve_from_rows(rs)
        if cat is None or cat not in cat_name:
            continue
        cat_rows = [r for r in rs if r.category_id == cat]
        pinned = any(r.pinned for r in cat_rows)
        max_count = max((r.count for r in cat_rows), default=0)
        last_ts = max((_last_ts(r.last_seen_at) for r in cat_rows), default=0.0)
        items.append((pinned, max_count, last_ts, kw, cat))
    # 全數值排序：釘選優先(not pinned 升冪) → count 降 → 近期降
    items.sort(key=lambda t: (not t[0], -t[1], -t[2]))
    return [(kw, cat_name[cat]) for _, _, _, kw, cat in items[:limit]]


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
