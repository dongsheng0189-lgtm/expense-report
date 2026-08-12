"""前端資源模式偵測 — 打包產物在不在，決定 index.html 載哪個。

線上（Docker）一定有產物（見 Dockerfile 的 jsbuild stage）；本機開發沒有產物，
就退回原本 45 支 ES module，所以開發完全不用裝 node、改 JS 存檔即生效。

比照 app/version.py：**只在 create_app() 算一次**存進 app.config，不是每個
request 讀檔。
"""
import os

# 打包產物相對 static 目錄的路徑，直接餵給 url_for('static', filename=...)
BUNDLE_REL = "js/calc.js"


def detect_js_bundle(static_folder):
    """產物存在回 BUNDLE_REL，不存在（或沒有 static 目錄）回 None。"""
    if not static_folder:
        return None
    if os.path.isfile(os.path.join(static_folder, *BUNDLE_REL.split("/"))):
        return BUNDLE_REL
    return None


# 報帳層產物與其原始入口。與 BUNDLE_REL 不同：報帳層一律要有一個可 import 的 URL，
# 沒有產物時就用原始模組入口（本機開發免裝 node、改 JS 存檔即生效）。
REPORT_REL = "js/report.js"
REPORT_SOURCE_REL = "js/report_entry.js"


def detect_js_report(static_folder):
    """報帳層 URL：有打包產物用產物，否則用原始入口。"""
    if static_folder and os.path.isfile(os.path.join(static_folder, *REPORT_REL.split("/"))):
        return REPORT_REL
    return REPORT_SOURCE_REL
