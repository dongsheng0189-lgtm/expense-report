"""sw.js 的來源守衛。

sw.js 不是 ES module（用 self/registration），沒辦法像其他前端檔一樣用 node 測，
但它決定「開 App 要等多久」，所以至少把關鍵的兩行鎖住，避免日後改寫時被靜默拿掉。
"""
from pathlib import Path

_SW = (Path(__file__).resolve().parent.parent / "app/static/sw.js").read_text(encoding="utf-8")


def test_navigation_preload_enabled_on_activate():
    # App 被滑掉後 SW 會被系統終止；沒有這行，下次開 App 的導覽要「先等 SW 開機才發出請求」
    assert "navigationPreload.enable()" in _SW


def test_navigation_uses_preloaded_response():
    # 開了 preload 卻不用 event.preloadResponse＝白白多發一個請求，比不開還糟
    assert "event.preloadResponse" in _SW
    assert "mode === 'navigate'" in _SW


def test_cache_name_is_versioned():
    assert "const CACHE_NAME = 'calc-v" in _SW


# ---- Task 6：幌子層 cache-first、報帳層 network-only ------------------------

def test_report_bundle_is_never_precached():
    """報帳層一律最新：不得出現在預快取清單。"""
    static_urls = _SW.split("const STATIC_URLS")[1].split("]")[0]
    assert "report" not in static_urls


def test_report_bundle_has_dedicated_network_only_branch():
    # 沒有這個分支，report.js 會掉進 /static/ 的快取分支 → 報帳程式碼被快取住
    assert "isReportBundle" in _SW
    assert "report_entry.js" in _SW


def test_shell_is_cache_first():
    # 開 App 不等網路的前提：HTML/CSS/shell JS 命中快取就直接回，背景才更新
    assert "staleWhileRevalidate" in _SW
    assert "staticNetworkFirst" not in _SW      # 舊策略要移除，不留死程式碼


def test_navigation_serves_from_cache_first():
    assert "cachedNavigation" in _SW
