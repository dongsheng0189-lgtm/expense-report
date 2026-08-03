"""AuditLog 兩層保留的資料層：近 2 個日曆月真刪 + 每日節流。

cutoff = 台灣「本月 1 號的前一個月 1 號」轉 UTC（＝當月 + 前一個日曆月，共 2 個日曆月）。
purge 為機會式清理（在 /audit/logs 載入時觸發），靠 AppSetting 時戳節流成 24h 最多一次。
清理不自 commit，交呼叫端 commit。
"""
from datetime import datetime, timezone, timedelta
from app.extensions import db
from app.models import AppSetting, AuditLog

_TW = timezone(timedelta(hours=8))
_LAST_PURGE_KEY = "audit_log_last_purge"
_THROTTLE = timedelta(hours=24)


def retention_cutoff(now_utc):
    """保留邊界：台灣本月 1 號的前一個月 1 號（00:00 台灣）轉 UTC。
    ts < cutoff 者為超過 2 個日曆月，真刪 / 不給查詢。"""
    tw = now_utc.astimezone(_TW)
    y, m = tw.year, tw.month
    if m == 1:
        y, m = y - 1, 12
    else:
        m -= 1
    return datetime(y, m, 1, tzinfo=_TW).astimezone(timezone.utc)


def _get_last_purge():
    row = db.session.get(AppSetting, _LAST_PURGE_KEY)
    if row is None:
        return None
    try:
        dt = datetime.fromisoformat(row.value)
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _set_last_purge(now_utc):
    row = db.session.get(AppSetting, _LAST_PURGE_KEY)
    val = now_utc.astimezone(timezone.utc).isoformat()
    if row is not None:
        row.value = val
    else:
        db.session.add(AppSetting(key=_LAST_PURGE_KEY, value=val))


def maybe_purge_audit_logs(now_utc):
    """節流 + 真刪。距上次清理 < 24h 則跳過（回 None）；否則 DELETE ts < cutoff、
    更新時戳、回被刪筆數。不自 commit（交呼叫端）。清理是全域維護、不分店。"""
    last = _get_last_purge()
    if last is not None and now_utc - last < _THROTTLE:
        return None
    cutoff = retention_cutoff(now_utc)
    deleted = (db.session.query(AuditLog)
               .filter(AuditLog.ts < cutoff)
               .delete(synchronize_session=False))
    _set_last_purge(now_utc)
    return deleted
