import base64
import http.client
import json
import socket
import urllib.error
import urllib.request

from app.models import Category
from app.learning.service import learned_conventions
from app.ocr.provider import OCRProvider
from app.ocr.prompt import build_prompt, build_response_schema
from app.ocr.errors import classify_exception

_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"


def _load_categories():
    """只回員工看得到的細項——Gemini 只需要對這些做分類，其餘（會計專用、已隱藏的）
    由人自己選。若餵了員工選單上沒有的分類，AI 一分到那裡，該單的分類欄就會是一個
    選不到的值，一存檔就被靜默改掉。與 categories() 共用同一組常數，不另建第二份清單。
    「特支」是無子類的 level-1、本來就不在這裡——它是 catch-all，維持由人自己選。"""
    from app.seeds.categories_data import ACCOUNTANT_ONLY_CATEGORIES, HIDDEN_CATEGORIES
    excluded = HIDDEN_CATEGORIES | ACCOUNTANT_ONLY_CATEGORIES
    rows = (Category.query
            .filter_by(active=True)
            .order_by(Category.sort).all())
    by_id = {r.id: r for r in rows}
    out = []
    for r in rows:
        if r.level == 2 and r.name not in excluded:
            parent = by_id.get(r.parent_id)
            out.append({"id": r.id, "科目": parent.name if parent else "", "項目": r.name})
    return out


class GeminiProvider(OCRProvider):
    def __init__(self, cfg):
        self.model = cfg.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
        self.key = cfg.get("GEMINI_API_KEY", "")
        self.timeout = cfg.get("GEMINI_TIMEOUT", 30)
        # -1=動態思考、0=關閉。lite 底模需明確開思考才讀得穩手寫金額
        self.thinking_budget = cfg.get("GEMINI_THINKING_BUDGET", -1)

    def _call_api(self, payload):
        url = _ENDPOINT.format(model=self.model, key=self.key)
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def recognize(self, image_bytes, content_type):
        categories = _load_categories()
        payload = {
            "contents": [{"parts": [
                {"text": build_prompt(categories, conventions=learned_conventions())},
                {"inline_data": {"mime_type": content_type,
                                 "data": base64.b64encode(image_bytes).decode("ascii")}},
            ]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": build_response_schema(),
                "thinkingConfig": {"thinkingBudget": self.thinking_budget},
            },
        }
        try:
            resp = self._call_api(payload)
        except (urllib.error.URLError, socket.timeout, TimeoutError,
                OSError, http.client.IncompleteRead, json.JSONDecodeError) as e:
            raise classify_exception(e) from e
        try:
            text = resp["candidates"][0]["content"]["parts"][0]["text"]
            obj = json.loads(text)
            if not isinstance(obj, dict):
                raise ValueError("non-dict response")
        except (KeyError, IndexError, TypeError, json.JSONDecodeError, ValueError) as e:
            raise classify_exception(e) from e
        _items = obj.get("items")
        return {
            "summary": obj.get("summary"),
            "category_id": obj.get("category_id"),
            "amount": obj.get("amount"),
            "confidence": obj.get("confidence"),
            "is_handwritten": obj.get("is_handwritten"),
            "items": _items if isinstance(_items, list) else [],
            "raw": obj,
        }
