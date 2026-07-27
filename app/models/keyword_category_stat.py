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
