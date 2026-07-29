import json


def build_prompt(categories, conventions=None):
    """categories: [{'id', '科目', '項目'}]；conventions: [(keyword, 分類名)] 或 None。"""
    cat_lines = "\n".join(
        f'  - id={c["id"]}: {c["科目"]} / {c["項目"]}' for c in categories
    )
    conv_block = ""
    if conventions:
        conv_lines = "\n".join(f"  - {kw} → {name}" for kw, name in conventions)
        conv_block = (
            "\n本店會計已確認的分類慣例（優先參考，並可據此類推相似品項）：\n"
            f"{conv_lines}\n"
        )
    return (
        "你是台灣門市雜支單據的辨識助理。以下影像是一張收據/發票/估價單/銷貨單。\n"
        "只辨識畫面中『最主要、最完整』的那一張單據（常有多張單疊放，忽略邊角殘單）。\n"
        "\n"
        "抽以下欄位：\n"
        "1) summary：品名摘要，一句話。多品項請濃縮（例：8 項調味料→『調味料雜貨等 8 項』），不要逐條羅列。\n"
        "2) amount：這張單『最終應付的總金額』。\n"
        "   - 認明『合計 / 總計 / 實付金額 / 銷貨金額 / 應付』這類欄位。\n"
        "   - 【重要】務必排除『現金、付現、找零、找回、收現』等收付款欄位——那不是花費金額。\n"
        "     例：單上有『現金 2000 / 找零 710 / 小計 1290 / 實付金額 1290』時，正解是 1290，絕不是 2000。\n"
        "   - 金額回純數字（去千分位逗號、去貨幣符號）。\n"
        "   - 若金額以國字書寫（如『壹仟貳佰元整』『一千二百』『兩萬』『參佰伍拾』），"
        "務必換算成阿拉伯數字回傳（分別為 1200、1200、20000、350）。\n"
        "3) category_id：從下列清單挑最符合的 id；若都不合，回 null。\n"
        f"{cat_lines}\n"
        "4) items：這張單的主要品名關鍵詞陣列（每個 2–6 字的短詞，如『牛肉』『青菜』），"
        "濃縮、最多 5 個、不要逐條羅列整行文字；無法辨識回空陣列 []。\n"
        f"{conv_block}"
        "\n"
        "另外回：confidence（0–1，你對辨識的信心）、is_handwritten（此單金額是否為手寫）。\n"
        "以 JSON 結構化輸出。"
    )


def build_response_schema():
    return {
        "type": "object",
        "properties": {
            # Gemini responseSchema 只吃單一 type + nullable，不支援 type 陣列/union
            "summary": {"type": "string"},
            "category_id": {"type": "integer", "nullable": True},
            "amount": {"type": "number", "nullable": True},
            "confidence": {"type": "number"},
            "is_handwritten": {"type": "boolean"},
            "items": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["summary", "amount", "confidence", "is_handwritten"],
    }
