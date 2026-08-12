# ── 前端打包 ───────────────────────────────────────────────────────────────
# 打成兩個產物：幌子層 calc.js（開 App 只需要它，約 10KB）與報帳層 report.js（暗號正確
# 才下載，約 166KB）。原本 45 支 ES module / 4 層 import 瀑布約 3.7 秒。
# 排在最前面且只 COPY 需要的東西 ⇒ 只有 package 檔或前端 JS 改動才會重跑；
# buildx 也會讓這段與下面的 pip 平行跑。
FROM node:22-alpine AS jsbuild
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci
COPY app/static/js/ ./app/static/js/
RUN npm run build

# ── 應用程式 ───────────────────────────────────────────────────────────────
FROM python:3.12-slim

LABEL "language"="python"
LABEL "framework"="flask"

# dlib runtime 相依
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    libopenblas0 \
    liblapack3 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN pip install --no-cache-dir --upgrade pip setuptools wheel

# 預編 wheel — 零編譯、排在 app code 之前吃 layer cache
COPY wheels/ /tmp/wheels/
RUN pip install --no-cache-dir --no-deps /tmp/wheels/*.whl && rm -rf /tmp/wheels

# face_recognition wrapper（純 python）用 --no-deps 裝：比照 webapp/Weather，避免把 dlib +
# face_recognition_models 從 PyPI 重拉/重編（那兩個已由上面的 vendored wheels 提供）。
# 其執行期依賴（numpy / Pillow / Click）由下方 hash-locked requirements.txt 提供。
RUN pip install --no-cache-dir --no-deps face_recognition==1.3.0

# hash-locked（pip-compile --generate-hashes 產；有 hash 時 pip 自動 --require-hashes）
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# 打包產物（.gitignore 排除，所以只能從 jsbuild stage 拿）。
# ⚠️ 順序重要：必須在 COPY . . 之後，否則會被整包 COPY 蓋掉。
# ⚠️ **兩個產物都要 COPY**：calc.js 是計算機幌子層、report.js 是報帳層（暗號正確才載入）。
#    只 COPY 一個的話，線上就只剩計算機、打暗號會顯示「無法連線」。
COPY --from=jsbuild /build/app/static/js/calc.js app/static/js/calc.js
COPY --from=jsbuild /build/app/static/js/report.js app/static/js/report.js

# 驗證 dlib 已裝好（零編譯）
RUN python -c "import dlib; print('dlib OK')"

RUN chmod +x entrypoint.sh && \
    useradd -m -u 1000 appuser && chown -R appuser:appuser /app && \
    chown -R appuser:appuser /usr/local/lib/python3.12/site-packages
USER appuser

EXPOSE 8080
ENV PYTHONUNBUFFERED=1
ENV SESSION_COOKIE_SECURE=true
# flask db upgrade（entrypoint 用）需要 FLASK_APP
ENV FLASK_APP=wsgi.py

# 啟動：先 migrate 再 gunicorn（見 entrypoint.sh）
CMD ["./entrypoint.sh"]
