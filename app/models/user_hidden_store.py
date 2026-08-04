from app.extensions import db


class UserHiddenStore(db.Model):
    """每帳號的「隱藏店」偏好：有一列 = 該使用者把該店從自己的選店選單/月報藏起來。
    沒列 = 顯示（預設全顯示）。取代舊的全域 Store.viewable，讓每位經理各藏各的、互不影響。
    純檢視偏好，不影響營運（營運 kill-switch 是 Store.active、與此無關）。"""
    __tablename__ = "user_hidden_stores"

    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id"), primary_key=True)


def hidden_store_ids(user):
    """回傳該使用者隱藏的 store_id 集合；user 為 None 回空集合。"""
    if user is None:
        return set()
    rows = UserHiddenStore.query.filter_by(user_id=user.id).all()
    return {r.store_id for r in rows}
