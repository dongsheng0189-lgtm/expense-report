"""客戶端開機耗時回報端點。

為什麼要這支：2026-08-12 真機驗收「按 icon 到看見計算機」體感 5 秒，但 origin 端每個
請求都只有 20~30ms，access log 又只有「秒」的解析度 ⇒ 推論不出 SW 開機/JS 解析各佔多少。
瀏覽器的 Navigation Timing 才知道，所以讓前端把量到的數字送回來、寫進同一份 log。
"""
import logging


PAYLOAD = {
    "type": "navigate", "sw": 1200, "ttfb": 1700, "html": 1740,
    "fcp": 1950, "dcl": 2600, "load": 3100,
}


def test_accepts_payload_and_logs_one_line(client, caplog):
    with caplog.at_level(logging.INFO, logger="app.timing"):
        r = client.post("/api/v1/boot-timing", json=PAYLOAD)
    assert r.status_code == 204
    lines = [rec.getMessage() for rec in caplog.records if "[client-timing]" in rec.getMessage()]
    assert len(lines) == 1
    assert "sw=1200" in lines[0] and "fcp=1950" in lines[0] and "type=navigate" in lines[0]


def test_no_auth_required(client):
    # 這個回報發生在登入之前（計算機幌子畫面），不能要求登入
    assert client.post("/api/v1/boot-timing", json=PAYLOAD).status_code == 204


def test_garbage_body_never_500(client):
    assert client.post("/api/v1/boot-timing", data="not json").status_code == 204
    assert client.post("/api/v1/boot-timing", json=[1, 2, 3]).status_code == 204
    assert client.post("/api/v1/boot-timing", json={"sw": "x" * 500}).status_code == 204


def test_only_known_numeric_fields_are_logged(client, caplog):
    # 不回聲任意欄位：避免把使用者資料當觀測寫進 log
    with caplog.at_level(logging.INFO, logger="app.timing"):
        client.post("/api/v1/boot-timing", json={**PAYLOAD, "note": "0912345678"})
    line = next(r.getMessage() for r in caplog.records if "[client-timing]" in r.getMessage())
    assert "0912345678" not in line


def test_can_be_turned_off_by_config(app, client, caplog):
    app.config["CLIENT_TIMING_ENABLED"] = False
    with caplog.at_level(logging.INFO, logger="app.timing"):
        r = client.post("/api/v1/boot-timing", json=PAYLOAD)
    assert r.status_code == 204
    assert not [rec for rec in caplog.records if "[client-timing]" in rec.getMessage()]


def test_logged_at_warning_so_it_actually_prints(client, caplog):
    """本專案沒有設定 logging，Python 預設 root level ＝ WARNING ⇒ info 會被整個丟掉。
    2026-08-12 就是這樣：端點正常收到回報，log 裡卻永遠找不到 [client-timing]。"""
    import logging as _logging
    with caplog.at_level(_logging.WARNING, logger="app.timing"):
        client.post("/api/v1/boot-timing", json=PAYLOAD)
    assert any("[client-timing]" in r.getMessage() for r in caplog.records)
