# Postgres 備份 + 還原演練 Runbook（prod）

對象：`expense-report` prod 的 Zeabur PostgreSQL。
目的：①把 `DATABASE_URL` 由對外 IP 改成內部參照（快/穩/免踩啟動雷）；
②開自動備份；③**實際演練還原一次**（備份能還原才算數）。

> 前提：程式端已支援 —
> - `postgres://` 會自動正規化成 `postgresql://`（`app/config.py:normalize_db_url`），
>   所以內部參照給哪種 scheme 都不會再啟動失敗。
> - postgres 連線已開 `pool_pre_ping` + `pool_recycle=280`（`engine_options`），
>   冷啟/閒置後第一發不再拿到死連線卡逾時。

---

## 1. DATABASE_URL 改內部參照（Zeabur）

現況：`DATABASE_URL` 用對外 IP（如 `...:30336`）→ 繞公網、慢、易斷。

步驟：
1. Zeabur → **PostgreSQL 服務** → Variables/Connection 頁，找到內部連線字串的變數名
   （常見 `DATABASE_URL`；有些方案分成 `POSTGRES_*` 欄位）。
2. Zeabur → **App 服務**（expense-report）→ Variables → 把 `DATABASE_URL` 的值改成
   **變數參照**：`${postgresql.DATABASE_URL}`
   （`postgresql` 換成你 Postgres 服務在 Zeabur 的實際服務名；名稱以服務頁顯示為準）。
3. 存檔 → 服務會重啟。看部署 log：
   - `[entrypoint] running database migrations …` → `flask db upgrade`
   - `[entrypoint] seeding defaults …`
   - `[entrypoint] starting gunicorn …` → `Booting worker`
   出現以上且**無 crash** 即成功。
4. 若啟動失敗看 log：
   - `production 環境設定不完整…DATABASE_URL…` → 參照名打錯（值取不到、退回 SQLite 被 preflight 擋）。
   - 連線逾時 → 內部服務名不對或 Postgres 沒起。

驗證：資安頁能開、能登入操作即可。內部參照後「第一次開 app 卡很久」應明顯改善。

---

## 2. 開自動備份（Zeabur）

1. Zeabur → PostgreSQL 服務 → Backups（或 Settings 內的備份選項）→ **開啟自動備份**。
2. 設定 / 確認：
   - 頻率（每日建議）
   - 保留天數（依需求，至少 7 天）
3. 記下「首個備份完成時間」——沒有一份實際備份，第 3 步沒得演練。

---

## 3. 還原演練（**必做一次**）

備份「開了」不等於「能還原」。演練一次，確認流程與資料完整。

### 方式 A：Zeabur 原生還原（優先）
1. Postgres 服務 → Backups → 選一個備份 → Restore。
2. **勿直接覆蓋 prod**：若 Zeabur 支援「還原到新服務/新資料庫」，還原到暫時的 scratch DB。
3. 連進 scratch DB 抽驗（見下方「抽驗清單」）。
4. 驗完刪掉 scratch DB。

### 方式 B：手動 pg_dump / pg_restore（可攜安全網，建議也留一份）
在本機或 Zeabur 服務 terminal（需 `postgresql-client`，版本 ≥ prod PG 主版本）：

```sh
# 1) 匯出 prod（用內部或對外連線字串；含密碼，勿貼進 git/log）
pg_dump "postgresql://user:pw@host:port/dbname" -Fc -f expense_prod.dump

# 2) 建一個 scratch DB 還原（不要還進 prod）
createdb "postgresql://user:pw@host:port/postgres" expense_restore_test
pg_restore -d "postgresql://user:pw@host:port/expense_restore_test" --clean --if-exists expense_prod.dump

# 3) 抽驗（見下）後刪除
dropdb "postgresql://user:pw@host:port/postgres" expense_restore_test
rm expense_prod.dump   # dump 檔含全量資料，驗完刪除
```

> 也可把定期 `pg_dump` 的 `.dump` 丟上 R2 當異地備份（Zeabur 掛了也還在）。非必需，看需求。

### 抽驗清單（還原後確認資料在）
```sql
SELECT count(*) FROM users;          -- 帳號在（含 super_admin）
SELECT count(*) FROM stores;         -- 門市在
SELECT count(*) FROM expenses;       -- 單據在
SELECT count(*) FROM categories;     -- 分類 seed 在
SELECT max(created_at) FROM expenses;-- 最新一筆時間符合預期
SELECT version_num FROM alembic_version;  -- migration head 一致
```
- 用還原出來的 DB 起一份 app（或 `flask db current`）確認 `alembic_version` = 本機 `flask db heads`，代表 schema 版本吻合。

---

## 4. 完成後回填清單
- `docs/ops/prod-go-live-checklist.md`「備份」段三個框打勾。
- 記下：演練日期、用方式 A 或 B、抽驗結果（各表筆數）。

## 常見雷
- **scheme**：Zeabur 內部給 `postgres://` → 程式已自動正規化，不用手改（見檔頭）。
- **pg client 版本**：`pg_dump`/`pg_restore` 版本要 ≥ 伺服器主版本，否則報 unsupported。
- **別還進 prod**：演練一律用 scratch DB，避免手滑覆蓋線上資料。
- **dump 檔含全量機敏資料**：驗完即刪，勿進 git、勿留在共用機。
