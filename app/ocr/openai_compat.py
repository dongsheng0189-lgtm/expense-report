"""自架視覺模型（OpenAI 相容的 /v1/chat/completions：llama.cpp、vLLM、Ollama 皆可）。

OCR_PROVIDER=openai_compat 時啟用。提示詞、分類清單、回傳欄位與 GeminiProvider 完全相同，
差別只有「送去哪裡」與「請求/回應的外殼」，所以上層（重試、燈號、學習慣例）不需要知道換了模型。
"""
import base64
import http.client
import json
import socket
import urllib.error
import urllib.request

from app.learning.service import learned_conventions
from app.ocr.errors import classify_exception
from app.ocr.gemini import _load_categories
from app.ocr.prompt import build_prompt, build_response_schema
from app.ocr.provider import OCRProvider


def _to_json_schema(schema):
    """build_response_schema() 是 Gemini 方言（`nullable: true`）；
    標準 JSON Schema 沒有這個關鍵字，要改寫成 type 聯集，否則模型永遠不會回 null。"""
    out = dict(schema)
    if out.pop("nullable", False):
        out["type"] = [out["type"], "null"]
    if "properties" in out:
        out["properties"] = {k: _to_json_schema(v) for k, v in out["properties"].items()}
    if "items" in out:
        out["items"] = _to_json_schema(out["items"])
    return out


class OpenAICompatProvider(OCRProvider):
    def __init__(self, cfg):
        self.base_url = (cfg.get("OCR_OPENAI_BASE_URL") or "").rstrip("/")
        self.model = cfg.get("OCR_OPENAI_MODEL", "")
        self.key = cfg.get("OCR_OPENAI_API_KEY", "")
        self.timeout = cfg.get("OCR_OPENAI_TIMEOUT", 35)

    def _call_api(self, payload):
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def recognize(self, image_bytes, content_type):
        categories = _load_categories()
        data_url = f"data:{content_type};base64," + base64.b64encode(image_bytes).decode("ascii")
        payload = {
            "model": self.model,
            # 單據辨識要的是穩定而不是創意：同一張圖每次都該讀出同一個金額
            "temperature": 0,
            "max_tokens": 800,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": build_prompt(categories, conventions=learned_conventions())},
                {"type": "image_url", "image_url": {"url": data_url}},
            ]}],
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "receipt", "strict": True,
                "schema": _to_json_schema(build_response_schema()),
            }},
        }
        try:
            resp = self._call_api(payload)
        except (urllib.error.URLError, socket.timeout, TimeoutError,
                OSError, http.client.IncompleteRead, json.JSONDecodeError) as e:
            raise classify_exception(e) from e
        try:
            obj = json.loads(resp["choices"][0]["message"]["content"])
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
