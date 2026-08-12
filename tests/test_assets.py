import re
from pathlib import Path

from app.assets import detect_js_bundle, detect_js_report


def test_detect_returns_relative_path_when_bundle_exists(tmp_path):
    js = tmp_path / "js"
    js.mkdir()
    (js / "calc.js").write_text("// bundle", encoding="utf-8")
    assert detect_js_bundle(str(tmp_path)) == "js/calc.js"


def test_detect_returns_none_when_bundle_missing(tmp_path):
    (tmp_path / "js").mkdir()
    assert detect_js_bundle(str(tmp_path)) is None


def test_detect_returns_none_when_static_folder_is_none():
    # Flask 的 static_folder 理論上可為 None，不該炸
    assert detect_js_bundle(None) is None


_ROOT = Path(__file__).resolve().parent.parent


def _index_fallback_modules():
    """index.html「未打包」分支載入的模組檔名，依出現順序。"""
    html = (_ROOT / "app/templates/index.html").read_text(encoding="utf-8")
    block = html.split("{% else %}")[1].split("{% endif %}")[0]
    return re.findall(r"filename='js/([a-z_]+\.js)'", block)


def _entry_imports():
    """entry.js 匯入的模組檔名，依出現順序。"""
    src = (_ROOT / "app/static/js/entry.js").read_text(encoding="utf-8")
    return re.findall(r"^import '\./([a-z_]+\.js)';", src, re.M)


def test_entry_imports_match_index_fallback_modules():
    # bundle 打包什麼由 entry.js 決定、未打包路徑載什麼由 index.html 決定。兩邊一旦
    # 不一致，線上會載到少了功能的 bundle，而測試/esbuild/docker build/啟動 log
    # 沒有任何一個會響——這是整條鏈唯一能「安靜」壞掉的地方。
    entry = _entry_imports()
    assert entry, "entry.js 解析不到任何 import：不是檔案被改壞，就是這裡的解析方式失效"
    assert entry == _index_fallback_modules()


# ---- 報帳層（Task 5：拆成兩個產物）----------------------------------------

def test_detect_report_returns_bundle_when_exists(tmp_path):
    js = tmp_path / "js"
    js.mkdir()
    (js / "report.js").write_text("// bundle", encoding="utf-8")
    assert detect_js_report(str(tmp_path)) == "js/report.js"


def test_detect_report_falls_back_to_source_entry(tmp_path):
    """本機沒有產物時指向原始入口——維持「改 JS 存檔即生效、免裝 node」。
    注意這裡與 detect_js_bundle 不同：它回 None（讓 index.html 走另一個分支），
    報帳層則一律要有 URL 可 import，所以回 fallback 而不是 None。"""
    (tmp_path / "js").mkdir()
    assert detect_js_report(str(tmp_path)) == "js/report_entry.js"


def test_detect_report_handles_missing_static_folder():
    assert detect_js_report(None) == "js/report_entry.js"


def test_report_entry_source_exists():
    # 未打包模式唯一的 fallback 就是這支原始檔，不在就整個報帳層載不起來
    assert (_ROOT / "app/static/js/report_entry.js").is_file()
