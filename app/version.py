"""應用程式版本號取得。

版本號只在啟動時算一次（存進 app.config），供已認證的 super_admin 資安頁顯示。
純 Python 讀 .git，不依賴 git binary；任何情況取不到都回 "----"。
"""
import os


def _repo_root():
    # 此檔在 app/ 下，往上兩層即 repo 根
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read_sha_from_git(git_dir):
    """純 Python 從 .git 讀出目前 HEAD 的 SHA，取不到回 None。"""
    head_path = os.path.join(git_dir, "HEAD")
    with open(head_path, "r", encoding="utf-8") as f:
        head = f.read().strip()

    if head.startswith("ref:"):
        ref = head[4:].strip()  # 例：refs/heads/master
        # 先試 loose ref 檔
        ref_path = os.path.join(git_dir, *ref.split("/"))
        if os.path.exists(ref_path):
            with open(ref_path, "r", encoding="utf-8") as f:
                return f.read().strip()
        # 不存在則從 packed-refs 找對應 ref 的 SHA
        packed = os.path.join(git_dir, "packed-refs")
        if os.path.exists(packed):
            with open(packed, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or line.startswith("^"):
                        continue
                    sha, _, name = line.partition(" ")
                    if name == ref:
                        return sha
        return None

    # detached HEAD：HEAD 內容本身就是 SHA
    return head


def get_app_version():
    """回傳 4 碼版本標記。

    優先讀環境變數 APP_VERSION（prod 手動覆寫後路），有值直接回傳原字串。
    否則純 Python 讀 .git 取得 HEAD SHA 的前 4 碼。任何例外或取不到回 "----"。
    """
    env = os.environ.get("APP_VERSION")
    if env:
        return env
    try:
        git_dir = os.path.join(_repo_root(), ".git")
        sha = _read_sha_from_git(git_dir)
        if sha:
            return sha[:4]
    except Exception:
        pass
    return "----"
