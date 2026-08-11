from app.assets import detect_js_bundle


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
