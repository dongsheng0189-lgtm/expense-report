import json
import urllib.error

import pytest

from app.extensions import db
from app.models import Category
from app.ocr.errors import OcrFatalError, OcrRetryableError
from app.ocr.gemini import GeminiProvider


def _seed_categories(app):
    with app.app_context():
        db.create_all()
        parent = Category(name="廚房支出", level=1, sort=1)
        db.session.add(parent); db.session.commit()
        child = Category(name="食材", level=2, parent_id=parent.id, sort=1)
        db.session.add(child); db.session.commit()
        return child.id


def _fake_api_response(obj):
    # 模擬 Gemini generateContent 回傳結構
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}}]}


def test_gemini_maps_response_to_ocrresult(app, monkeypatch):
    cid = _seed_categories(app)
    with app.app_context():
        p = GeminiProvider(app.config)
        monkeypatch.setattr(p, "_call_api", lambda payload: _fake_api_response({
            "summary": "牛肉角等2項", "category_id": cid, "amount": "1,290",
            "confidence": 0.92, "is_handwritten": False,
        }))
        r = p.recognize(b"imgbytes", "image/jpeg")
        assert r["summary"] == "牛肉角等2項"
        assert r["category_id"] == cid
        assert r["amount"] in (1290, 1290.0, "1,290")  # 原值傳回，coerce 在 tasks 做
        assert r["confidence"] == 0.92
        assert r["is_handwritten"] is False
        assert r["raw"] is not None


def test_gemini_payload_enables_thinking(app, monkeypatch):
    # lite 需在 payload 明確開思考(thinkingBudget)，否則手寫金額會讀錯
    _seed_categories(app)
    with app.app_context():
        app.config["GEMINI_THINKING_BUDGET"] = -1
        p = GeminiProvider(app.config)
        captured = {}
        monkeypatch.setattr(p, "_call_api", lambda payload: captured.update(payload)
                            or _fake_api_response({"summary": "x", "amount": 1, "confidence": 1,
                                                   "is_handwritten": False, "category_id": None}))
        p.recognize(b"img", "image/jpeg")
        tc = captured["generationConfig"]["thinkingConfig"]
        assert tc["thinkingBudget"] == -1


def test_gemini_bad_json_raises_fatal(app, monkeypatch):
    _seed_categories(app)
    with app.app_context():
        p = GeminiProvider(app.config)
        monkeypatch.setattr(p, "_call_api", lambda payload: {"candidates": [{"content": {"parts": [{"text": "非JSON"}]}}]})
        with pytest.raises(OcrFatalError) as exc_info:
            p.recognize(b"img", "image/jpeg")
        assert exc_info.value.error_type == "parse"


def test_gemini_non_dict_raises_fatal(app, monkeypatch):
    _seed_categories(app)
    with app.app_context():
        p = GeminiProvider(app.config)
        monkeypatch.setattr(p, "_call_api", lambda payload: {"candidates": [{"content": {"parts": [{"text": "null"}]}}]})
        with pytest.raises(OcrFatalError) as exc_info:
            p.recognize(b"img", "image/jpeg")  # valid JSON but not a dict → must raise
        assert exc_info.value.error_type == "schema"


def test_gemini_http_429_raises_retryable(app, monkeypatch):
    _seed_categories(app)
    with app.app_context():
        p = GeminiProvider(app.config)

        def boom(payload):
            raise urllib.error.HTTPError("u", 429, "rate", {}, None)

        monkeypatch.setattr(p, "_call_api", boom)
        with pytest.raises(OcrRetryableError):
            p.recognize(b"img", "image/jpeg")


def test_gemini_connection_reset_raises_retryable(app, monkeypatch):
    _seed_categories(app)
    with app.app_context():
        p = GeminiProvider(app.config)

        def boom(payload):
            raise ConnectionResetError()

        monkeypatch.setattr(p, "_call_api", boom)
        with pytest.raises(OcrRetryableError):
            p.recognize(b"img", "image/jpeg")


def test_gemini_non_json_envelope_raises_fatal(app, monkeypatch):
    # 模擬 200 回應但 body 不是合法 JSON（_call_api 內 json.loads 直接爆炸）
    _seed_categories(app)
    with app.app_context():
        p = GeminiProvider(app.config)

        def boom(payload):
            raise json.JSONDecodeError("x", "y", 0)

        monkeypatch.setattr(p, "_call_api", boom)
        with pytest.raises(OcrFatalError):
            p.recognize(b"img", "image/jpeg")


def test_gemini_only_gets_employee_visible_categories(app):
    """Gemini 只該拿到員工看得到的分類。餵了選不到的分類，AI 一分過去，
    該單的分類欄就是個選不到的值，一存檔就被靜默改掉（既有 bug，本次一併修）。"""
    from app.ocr.gemini import _load_categories
    from app.seeds.seed_categories import seed_categories
    with app.app_context():
        db.create_all()
        seed_categories()
        names = {c["項目"] for c in _load_categories()}
    for n in ("中廚修繕費", "擋退招/補客", "年終獎金", "激勵獎金"):   # 本次隱藏的 4 項
        assert n not in names
    for n in ("神秘彩金", "公關費"):                                  # 會計專用
        assert n not in names
    assert "雜項支出" in names                                        # 沒有被過度過濾
    assert "員工薪資" in names
