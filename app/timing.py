"""請求耗時觀測 — 為了診斷「PWA 冷啟動卡住超過 5 秒」而加。

**為什麼原本查不到**：gunicorn 的預設 access log 格式**不含耗時欄位**，而「慢」不會
產生 error log。所以使用者在 service / db log 裡翻不到任何線索——不是沒發生，是沒被記錄。

**要分清楚的兩件事（解法完全不同）**：
1. **容器還在開機**：閒置被回收後，第一個請求要等整個 boot 跑完——`entrypoint.sh` 的
   `flask db upgrade` + `flask seed`，再加上 `app/face/engine.py` 在 import 時就載入
   dlib / face_recognition 模型（每個 worker 各一份）。這段時間使用者只看到 icon 卡住。
2. **開機完成後某個請求慢**：DB 連線、外部 API、N+1 查詢之類。

所以除了記錄慢請求，還**記一次「本 worker 行程啟動 → 服完第一個請求」的間隔**：
那個數字大 ＝ 情況 1（要改的是部署 / 保溫策略）；
那個數字小但之後仍出現慢請求 ＝ 情況 2（要查的是那支端點）。
每筆慢請求也一併記 uptime，才分得出「開機後 2 秒的慢」與「跑了一小時後才慢」。

只記 method / path / status / 耗時，**不記 query string 與 body**（避免把資料寫進 log）。
"""
import logging
import os
import time

from flask import g, request

logger = logging.getLogger("app.timing")

# 在 import 時取一次：gunicorn 的 sync worker 是 fork 後才 import 應用程式碼，
# 所以這個時間點很接近「本 worker 開始活著」。用 monotonic 不受系統時鐘調整影響。
_PROCESS_START = time.monotonic()

# 每個 worker 行程各自記一次首次請求（module 層級旗標，不需跨行程共享）
_first_request_done = False


def process_uptime_s():
    """本 worker 行程從 import 到現在經過幾秒。"""
    return time.monotonic() - _PROCESS_START


def init_request_timing(app):
    """掛上 before/after_request 計時。慢請求門檻由 SLOW_REQUEST_MS 控制（毫秒）。"""
    threshold_ms = int(os.environ.get("SLOW_REQUEST_MS", "1000"))

    @app.before_request
    def _start_timer():
        g._timing_t0 = time.perf_counter()

    @app.after_request
    def _log_slow(response):
        global _first_request_done
        t0 = g.pop("_timing_t0", None)
        if t0 is None:          # before_request 沒跑到（極少數情況）就不猜
            return response
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        uptime_s = process_uptime_s()

        # 首次請求：這一行就是判斷「是不是冷啟動」的關鍵證據
        if not _first_request_done:
            _first_request_done = True
            logger.warning(
                "[timing] first-request-after-boot uptime=%.1fs %s %s -> %s in %.0fms",
                uptime_s, request.method, request.path,
                response.status_code, elapsed_ms,
            )
        elif elapsed_ms >= threshold_ms:
            logger.warning(
                "[timing] slow %s %s -> %s in %.0fms (worker uptime=%.1fs)",
                request.method, request.path, response.status_code,
                elapsed_ms, uptime_s,
            )
        return response
