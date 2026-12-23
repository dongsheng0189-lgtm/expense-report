"""自架視覺模型（OpenAI 相容的 /v1/chat/completions：llama.cpp、vLLM、Ollama 皆可）。

OCR_PROVIDER=openai_compat 時啟用。分類清單與回傳欄位和 GeminiProvider 相同，
所以上層（重試、燈號、學習慣例）不需要知道換了模型。

與 Gemini 不同的兩點（都是為了小模型讀不準又過度自信而加的）：
- 提示詞尾端多一段「先照抄品項與合計欄，再回答金額」，schema 也多了對應的抄寫欄位
- 回傳的 confidence 不直接用模型自報的值：抄寫內容與金額對不起來時壓到黃燈以下
"""
import base64
import http.client
import json
import re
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


# 小型自架模型直接被問「總金額多少」時，常把相鄰的數字看錯或抓到「現金/找零」那一格，
# 卻照樣回 0.95 的信心。先叫它把品項列與合計欄「照抄」出來、再下結論，實測準很多
# （2026-12-23 三張真收據：直接問 1/3 對，先抄寫 3/3 對）。
# JSON 欄位的順序就是模型產生的順序，所以抄寫欄位一定要排在 amount 前面。
_MAX_LINES = 12
_TRANSCRIBE_FIRST = (
    "\n\n輸出前請先照實抄寫，再下結論（JSON 欄位依序填寫）：\n"
    f"- lines：逐列抄寫品項（品名、數量、單價、小計），看到什麼字就寫什麼，不要自己計算或修正；最多 {_MAX_LINES} 列。\n"
    "- total_text：把寫著『合計/總計/應付/實付/總價』那一格的原文照抄（含數字）。\n"
    "- amount_in_words：若單據下方有國字大寫金額（如『壹仟壹佰元』，或填在『萬 千 百 拾 元』格線上的國字），照抄；沒有就 null。\n"
    "然後才填 amount：以 total_text 為準；若有國字大寫金額，用它核對阿拉伯數字（兩者不一致時以國字為準）。\n"
    "收銀機發票下方的廣告、宣導文字（例如繳稅期限、活動訊息）不是品項，不要拿來當 summary。"
)
# 抄寫內容與結論對不起來時給的信心值：低於 GREEN_THRESHOLD，燈號會落在黃燈（請人看一眼）。
_UNVERIFIED_CONFIDENCE = 0.5

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers_in(text):
    out = []
    for m in _NUM.findall(str(text or "")):
        try:
            out.append(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


def _build_schema():
    base = _to_json_schema(build_response_schema())
    line = {"type": "object",
            "properties": {k: {"type": "string"} for k in ("name", "qty", "unit_price", "subtotal")},
            "required": ["name", "qty", "unit_price", "subtotal"]}
    props = {
        "lines": {"type": "array", "items": line, "maxItems": _MAX_LINES},
        "total_text": {"type": "string"},
        "amount_in_words": {"type": ["string", "null"]},
    }
    props.update(base["properties"])
    return {"type": "object", "properties": props,
            "required": ["lines", "total_text", "amount_in_words"] + list(base["required"])}


def _cross_checked(obj):
    """模型抄下來的內容，跟它最後給的 amount 對不對得起來。

    模型自報的 confidence 不能信（讀錯也回 0.95），所以改用「自己抄的跟自己答的一不一致」
    當依據：合計欄抄到的數字要包含 amount；品項小計加總要等於 amount。
    能驗的都要過才算數；一項都沒得驗（例如合計只有國字、品項又沒抄到）就不算。
    寧可多亮黃燈讓人看一眼，也不要讓讀錯的金額亮綠燈。"""
    try:
        amount = float(obj.get("amount"))
    except (TypeError, ValueError):
        return False
    checks = []
    total_numbers = _numbers_in(obj.get("total_text"))
    if total_numbers:
        checks.append(amount in total_numbers)
    lines = obj.get("lines")
    # 抄滿上限代表後面可能還有沒抄到的列，加總沒有意義
    if isinstance(lines, list) and 0 < len(lines) < _MAX_LINES:
        subtotals = [_numbers_in(l.get("subtotal") if isinstance(l, dict) else None) for l in lines]
        if all(subtotals):
            checks.append(abs(sum(n[0] for n in subtotals) - amount) < 0.5)
    return bool(checks) and all(checks)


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
            # 多了逐列抄寫，輸出變長；被截斷的話 JSON 不完整，整筆會變成辨識失敗
            "max_tokens": 1500,
            "messages": [{"role": "user", "content": [
                {"type": "text",
                 "text": build_prompt(categories, conventions=learned_conventions()) + _TRANSCRIBE_FIRST},
                {"type": "image_url", "image_url": {"url": data_url}},
            ]}],
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "receipt", "strict": True,
                "schema": _build_schema(),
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
        confidence = obj.get("confidence")
        obj["_cross_checked"] = _cross_checked(obj)      # 留在 ocr_raw 裡，事後查為什麼亮黃燈
        if not obj["_cross_checked"] and isinstance(confidence, (int, float)):
            confidence = min(confidence, _UNVERIFIED_CONFIDENCE)
        return {
            "summary": obj.get("summary"),
            "category_id": obj.get("category_id"),
            "amount": obj.get("amount"),
            "confidence": confidence,
            "is_handwritten": obj.get("is_handwritten"),
            "items": _items if isinstance(_items, list) else [],
            "raw": obj,
        }
