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
