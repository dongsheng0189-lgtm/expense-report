import json
import urllib.error

import pytest

from app.extensions import db
from app.models import Category
from app.ocr.errors import OcrFatalError, OcrRetryableError
from app.ocr.openai_compat import (OpenAICompatProvider, _build_schema, _cross_checked,
                                   _to_json_schema)
from app.ocr.prompt import build_response_schema
from app.ocr.provider import get_provider


def _seed_categories(app):
    with app.app_context():
        db.create_all()
        parent = Category(name="廚房支出", level=1, sort=1)
        db.session.add(parent); db.session.commit()
        child = Category(name="食材", level=2, parent_id=parent.id, sort=1)
        db.session.add(child); db.session.commit()
        return child.id


def _fake_api_response(content):
    # 模擬 OpenAI 相容的 chat/completions 回傳結構
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


def _ok(obj):
    return _fake_api_response(json.dumps(obj))


def test_get_provider_selects_openai_compat(app):
    with app.app_context():
        app.config["OCR_PROVIDER"] = "openai_compat"
        assert isinstance(get_provider(), OpenAICompatProvider)


def test_maps_response_to_ocrresult(app, monkeypatch):
    cid = _seed_categories(app)
    with app.app_context():
        p = OpenAICompatProvider(app.config)
        monkeypatch.setattr(p, "_call_api", lambda payload: _ok({
            "lines": [{"name": "牛肉角", "qty": "2", "unit_price": "645", "subtotal": "1,290"}],
            "total_text": "實付金額 1,290", "amount_in_words": None,
            "summary": "牛肉角等2項", "category_id": cid, "amount": 1290,
            "confidence": 0.92, "is_handwritten": False, "items": ["牛肉"],
        }))
        r = p.recognize(b"imgbytes", "image/jpeg")
        assert r["summary"] == "牛肉角等2項"
        assert r["category_id"] == cid
        assert r["amount"] == 1290
        assert r["confidence"] == 0.92
        assert r["is_handwritten"] is False
        assert r["items"] == ["牛肉"]
        assert r["raw"] is not None


def test_payload_carries_image_prompt_and_schema(app, monkeypatch):
    cid = _seed_categories(app)
    with app.app_context():
        app.config["OCR_OPENAI_MODEL"] = "some-vl"
        p = OpenAICompatProvider(app.config)
        captured = {}
        monkeypatch.setattr(p, "_call_api", lambda payload: captured.update(payload)
                            or _ok({"summary": "x", "amount": 1, "confidence": 1,
                                    "is_handwritten": False}))
        p.recognize(b"img", "image/jpeg")
    assert captured["model"] == "some-vl"
    text, image = captured["messages"][0]["content"]
    assert f"id={cid}: 廚房支出 / 食材" in text["text"]          # 分類清單有進提示詞
    assert image["image_url"]["url"] == "data:image/jpeg;base64,aW1n"   # b64("img")
    assert "先照實抄寫" in text["text"]                          # 抄寫指示接在共用提示詞後面
    schema = captured["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["amount"]["type"] == ["number", "null"]


def test_schema_conversion_drops_gemini_nullable():
    s = _to_json_schema(build_response_schema())
    assert "nullable" not in json.dumps(s)
    assert s["properties"]["category_id"]["type"] == ["integer", "null"]
    assert s["properties"]["summary"]["type"] == "string"
    assert s["properties"]["items"] == {"type": "array", "items": {"type": "string"}}
    # 原本的 schema 物件不能被改到（Gemini 還要用）
    assert build_response_schema()["properties"]["amount"]["nullable"] is True


def test_missing_optional_fields_default_safely(app, monkeypatch):
    _seed_categories(app)
    with app.app_context():
        p = OpenAICompatProvider(app.config)
        monkeypatch.setattr(p, "_call_api", lambda payload: _ok({
            "summary": "x", "amount": None, "confidence": 0.3, "is_handwritten": True}))
        r = p.recognize(b"img", "image/jpeg")
        assert r["category_id"] is None
        assert r["amount"] is None
        assert r["items"] == []


def test_bad_json_raises_fatal(app, monkeypatch):
    _seed_categories(app)
    with app.app_context():
        p = OpenAICompatProvider(app.config)
        monkeypatch.setattr(p, "_call_api", lambda payload: _fake_api_response("非JSON"))
        with pytest.raises(OcrFatalError) as exc_info:
            p.recognize(b"img", "image/jpeg")
        assert exc_info.value.error_type == "parse"


def test_non_dict_raises_fatal(app, monkeypatch):
    _seed_categories(app)
    with app.app_context():
        p = OpenAICompatProvider(app.config)
        monkeypatch.setattr(p, "_call_api", lambda payload: _fake_api_response("null"))
        with pytest.raises(OcrFatalError) as exc_info:
            p.recognize(b"img", "image/jpeg")
        assert exc_info.value.error_type == "schema"


def test_unexpected_envelope_raises_fatal(app, monkeypatch):
    # 200 但不是 chat/completions 的形狀（例如打到別的服務）
    _seed_categories(app)
    with app.app_context():
        p = OpenAICompatProvider(app.config)
        monkeypatch.setattr(p, "_call_api", lambda payload: {"error": "nope"})
        with pytest.raises(OcrFatalError):
            p.recognize(b"img", "image/jpeg")


def test_http_503_raises_retryable(app, monkeypatch):
    # 模型還在載入時 llama.cpp 回 503 → 要重試，不能直接判死
    _seed_categories(app)
    with app.app_context():
        p = OpenAICompatProvider(app.config)

        def boom(payload):
            raise urllib.error.HTTPError("u", 503, "loading", {}, None)

        monkeypatch.setattr(p, "_call_api", boom)
        with pytest.raises(OcrRetryableError):
            p.recognize(b"img", "image/jpeg")


def test_connection_refused_raises_retryable(app, monkeypatch):
    # 自架機器關機/斷線
    _seed_categories(app)
    with app.app_context():
        p = OpenAICompatProvider(app.config)

        def boom(payload):
            raise urllib.error.URLError(ConnectionRefusedError())

        monkeypatch.setattr(p, "_call_api", boom)
        with pytest.raises(OcrRetryableError):
            p.recognize(b"img", "image/jpeg")


def test_call_api_sends_bearer_only_when_key_set(app, monkeypatch):
    seen = {}

    class _Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"choices": []}'

    def fake_urlopen(req, timeout):
        seen["url"] = req.full_url
        seen["auth"] = req.get_header("Authorization")
        seen["timeout"] = timeout
        return _Resp()

    monkeypatch.setattr("app.ocr.openai_compat.urllib.request.urlopen", fake_urlopen)
    with app.app_context():
        app.config.update(OCR_OPENAI_BASE_URL="http://vl.example:8091/v1/",
                          OCR_OPENAI_API_KEY="", OCR_OPENAI_TIMEOUT=12)
        OpenAICompatProvider(app.config)._call_api({})
        assert seen == {"url": "http://vl.example:8091/v1/chat/completions",
                        "auth": None, "timeout": 12}
        app.config["OCR_OPENAI_API_KEY"] = "k"
        OpenAICompatProvider(app.config)._call_api({})
        assert seen["auth"] == "Bearer k"


def test_schema_puts_transcription_before_amount():
    # 欄位順序 = 模型產生順序：抄寫欄位排在 amount 後面的話，等於先答再抄，沒有幫助
    s = _build_schema()
    order = list(s["properties"])
    for field in ("lines", "total_text", "amount_in_words"):
        assert order.index(field) < order.index("amount")
        assert field in s["required"]
    assert {"summary", "amount", "confidence", "is_handwritten"} <= set(s["required"])


def _obj(amount, total_text="", subtotals=()):
    return {"amount": amount, "total_text": total_text,
            "lines": [{"name": "x", "qty": "1", "unit_price": s, "subtotal": s} for s in subtotals]}


@pytest.mark.parametrize("obj,expected", [
    (_obj(170, "應付: 170"), True),                                   # 合計欄對得上
    (_obj(3500, "合計新台幣 3,500", ["2100", "1200", "100", "100"]), True),   # 兩項都對得上
    (_obj(1100, "台幣 萬 壹 千 壹 百 拾 元", ["1100.-"]), True),        # 合計只有國字 → 靠品項加總
    (_obj(178, "應付: 170"), False),                                  # 答的跟自己抄的不一樣
    (_obj(777, "應付: 170 現金: 777", ["110", "60"]), False),         # 抓到「現金」那格：加總對不上
    (_obj(3600, "合計 3,600", ["2100", "1200", "100", "100"]), False),  # 加總 3500 ≠ 3600
    (_obj(500, "合計 伍佰元"), False),                                 # 一項都沒得驗
    (_obj(None, "合計 100", ["100"]), False),                         # 沒讀到金額
    (_obj(1200, "合計 1200", ["100"] * 12), True),                    # 抄滿上限：加總不算，只看合計欄
    (_obj(100, "合計 100", ["100", "看不清楚"]), True),                 # 有小計抄不出數字：加總不算
])
def test_cross_checked(obj, expected):
    assert _cross_checked(obj) is expected


def test_unverified_reading_is_capped_below_green(app, monkeypatch):
    # 2026-12-23 真實案例：發票應付 170，模型讀成 178 卻自報 0.95 → 印刷單會直接亮綠燈
    _seed_categories(app)
    with app.app_context():
        p = OpenAICompatProvider(app.config)
        monkeypatch.setattr(p, "_call_api", lambda payload: _ok({
            "lines": [], "total_text": "應付: 170", "amount_in_words": None,
            "summary": "x", "amount": 178, "confidence": 0.95, "is_handwritten": False}))
        r = p.recognize(b"img", "image/jpeg")
        assert r["amount"] == 178                    # 金額照實回傳，不替模型改答案
        assert r["confidence"] == 0.5
        assert r["confidence"] < app.config["GREEN_THRESHOLD"]
        assert r["raw"]["_cross_checked"] is False


def test_verified_reading_keeps_model_confidence(app, monkeypatch):
    _seed_categories(app)
    with app.app_context():
        p = OpenAICompatProvider(app.config)
        monkeypatch.setattr(p, "_call_api", lambda payload: _ok({
            "lines": [{"name": "a", "qty": "2", "unit_price": "55", "subtotal": "110"},
                      {"name": "b", "qty": "2", "unit_price": "30", "subtotal": "60"}],
            "total_text": "應付: 170", "amount_in_words": None,
            "summary": "x", "amount": 170, "confidence": 0.95, "is_handwritten": False}))
        r = p.recognize(b"img", "image/jpeg")
        assert r["confidence"] == 0.95
        assert r["raw"]["_cross_checked"] is True


def test_low_model_confidence_is_not_raised(app, monkeypatch):
    _seed_categories(app)
    with app.app_context():
        p = OpenAICompatProvider(app.config)
        monkeypatch.setattr(p, "_call_api", lambda payload: _ok({
            "lines": [], "total_text": "", "amount_in_words": None,
            "summary": "x", "amount": 50, "confidence": 0.3, "is_handwritten": True}))
        assert p.recognize(b"img", "image/jpeg")["confidence"] == 0.3
