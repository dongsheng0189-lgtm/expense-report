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
