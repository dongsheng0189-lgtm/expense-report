"""請求耗時觀測的測試。

這段程式碼跑在**每一個**請求的 before/after_request 上，所以三件事必須鎖住：
①首次請求會印出 uptime（判斷冷啟動的關鍵證據）②沒超過門檻的請求不吵
③不論如何都不能改變回應本身（觀測用的東西弄壞正常回應就本末倒置了）。
"""
import logging

import app.timing as timing
from app import create_app


def _fresh_app(monkeypatch, slow_ms):
    """每個測試都要重設 module 層級的「首次請求」旗標，否則測試互相污染。"""
    monkeypatch.setenv("SLOW_REQUEST_MS", str(slow_ms))
    monkeypatch.setattr(timing, "_first_request_done", False, raising=False)
    return create_app()


def test_first_request_logs_uptime(monkeypatch, caplog):
    """首次請求要印 uptime——這一行就是分辨「容器在開機」與「端點很慢」的依據。"""
    a = _fresh_app(monkeypatch, 999999)          # 門檻設超高，確保印的不是 slow 那條
    with caplog.at_level(logging.WARNING, logger="app.timing"):
        assert a.test_client().get("/health").status_code == 200
    msgs = [r.getMessage() for r in caplog.records]
    assert any("first-request-after-boot" in m for m in msgs)
    assert any("uptime=" in m for m in msgs)


def test_fast_request_after_first_is_silent(monkeypatch, caplog):
    """沒超過門檻就不該吵——否則正常流量會把 log 洗掉、真的慢請求反而找不到。"""
    a = _fresh_app(monkeypatch, 999999)
    c = a.test_client()
    c.get("/health")                              # 第一次會印（首次請求那條）
    caplog.clear()                                # caplog 蒐集整個測試期間，要先清掉上面那筆
    with caplog.at_level(logging.WARNING, logger="app.timing"):
        c.get("/health")
    assert [r.getMessage() for r in caplog.records] == []


def test_slow_request_is_logged_with_path_and_uptime(monkeypatch, caplog):
    """超過門檻要印出方法/路徑/狀態/耗時，並帶 worker uptime（分辨開機後多久才慢）。"""
    a = _fresh_app(monkeypatch, 0)                # 門檻 0ms＝一律視為慢
    c = a.test_client()
    c.get("/health")                              # 吃掉首次請求那條
    with caplog.at_level(logging.WARNING, logger="app.timing"):
        c.get("/health")
    msgs = [r.getMessage() for r in caplog.records]
    assert any("slow GET /health -> 200" in m for m in msgs)
    assert any("worker uptime=" in m for m in msgs)


def test_timing_does_not_alter_response(monkeypatch):
    """觀測不能改變回應本身。"""
    a = _fresh_app(monkeypatch, 0)
    r = a.test_client().get("/health")
    assert r.status_code == 200 and r.get_json() == {"status": "ok"}
