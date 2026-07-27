from app.ocr.prompt import build_response_schema, build_prompt
from app.ocr.provider import MockProvider


def test_schema_has_items_not_required():
    sc = build_response_schema()
    assert sc["properties"]["items"] == {"type": "array", "items": {"type": "string"}}
    assert "items" not in sc["required"]


def test_build_prompt_mentions_items():
    p = build_prompt([{"id": 1, "科目": "食", "項目": "肉"}])
    assert "items" in p


def test_mock_provider_returns_items():
    r = MockProvider().recognize(b"x", "image/jpeg")
    assert isinstance(r.get("items"), list)
