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
