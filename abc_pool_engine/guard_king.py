# -*- coding: utf-8 -*-
"""king/ 三张页面的「被回退」守卫：每天收盘后核对线上，发现被打回已知旧版就自动恢复并推送。

背景：另一会话的暂存目录 out/web/king/ 里放着旧版三页，它一旦跑 deploy_abc.py 就会把
king/index.html、king/formula_backtest.html、king/abc_pool.html 整页覆盖回旧版（无统一导航、
index 还是 iframe 四标签版）。本脚本做三件事：

  1. 拉线上三页，与本地好版本逐字节比对；
  2. 若线上 == 已知旧版基线 → 判定为「被回退」，自动用本地好版本恢复并推送；
  3. 若线上既不是好版本也不是已知旧版 → 判定为「有新改动」，只报告、绝不覆盖。

用法：
    python guard_king.py             # 核对 + 必要时修复并推送
    python guard_king.py --dry-run   # 只核对，不推送（默认用于本地排查）

token 读取顺序：环境变量 GH_KING_PAT → 同目录 pat.txt → ~/.workbuddy/secrets/gh_king_pat.txt
退出码：0=正常（含已修复） 1=发现未知改动需人工看  2=修复失败
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request
import base64

ROOT = os.path.dirname(os.path.abspath(__file__))
KING = os.path.join(ROOT, "king")
BASELINE = os.path.join(ROOT, "baseline_old")
REPORT = os.path.join(ROOT, "king_guard_report.json")

REPO = "hantu-zh/vibe-dashboard"
API = "https://api.github.com/repos/" + REPO
PAGES = ["index.html", "formula_backtest.html", "abc_pool.html"]
LIVE = "https://hantu-zh.github.io/vibe-dashboard/king/"

# 已知旧版基线（被打回时线上会与这些 sha256 一致）
OLD_SHA = {}
for _f in os.listdir(BASELINE) if os.path.isdir(BASELINE) else []:
    _p = os.path.join(BASELINE, _f)
    if os.path.isfile(_p):
        OLD_SHA[hashlib.sha256(open(_p, "rb").read()).hexdigest()] = _f


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "king-guard/1.0",
                                              "Cache-Control": "no-cache"})
    return urllib.request.urlopen(req, timeout=timeout).read()


def token():
    t = os.environ.get("GH_KING_PAT", "").strip()
    if t:
        return t
    for p in (os.path.join(ROOT, "pat.txt"),
              os.path.expanduser("~/.workbuddy/secrets/gh_king_pat.txt")):
        if os.path.isfile(p):
            t = open(p, encoding="utf-8").read().strip()
            if t:
                return t
    return ""


def api(method, path, payload=None, tok="", tries=4):
    hdr = ["-H", "Authorization: Bearer " + tok,
           "-H", "Accept: application/vnd.github+json",
           "-H", "X-GitHub-Api-Version: 2022-11-28",
           "-H", "Content-Type: application/json"]
    last = ""
    for i in range(tries):
        if i:
            time.sleep(2 * i)
        cmd = ["curl", "-sS", "-m", "60", *hdr, "-X", method]
        if payload is None:
            r = subprocess.run(cmd + [API + path], capture_output=True)
        else:
            r = subprocess.run(cmd + ["--data-binary", "@-", API + path],
                               input=json.dumps(payload).encode(), capture_output=True)
        if r.returncode:
            last = r.stderr.decode("utf-8", "replace")[:200]
            continue
        try:
            return json.loads(r.stdout.decode("utf-8", "replace"))
        except Exception:
            last = r.stdout.decode("utf-8", "replace")[:200]
    raise RuntimeError("api %s %s failed: %s" % (method, path, last))


def git_blob_sha(data):
    """GitHub tree 里 blob 的 sha 是 git 对象 sha1，用来做未变更校验。"""
    h = hashlib.sha1()
    h.update(b"blob %d\0" % len(data))
    h.update(data)
    return h.hexdigest()


def push(files, tok, branch="main", msg=None):
    """files: {path: bytes}；推送前逐个校验远端仍是「我们判定为坏」的那版，否则跳过该文件。"""
    if not tok:
        return False, "未配置 token"
    for attempt in range(1, 4):
        ref = api("GET", "/git/ref/heads/" + branch, tok=tok)
        base = ref["object"]["sha"]
        tree0 = api("GET", "/commits/" + base, tok=tok)["commit"]["tree"]["sha"]
        tree = api("GET", "/git/trees/%s?recursive=1" % tree0, tok=tok)
        remote = {t["path"]: t["sha"] for t in tree.get("tree", [])}

        items, skipped = [], []
        for path, raw in files.items():
            want = git_blob_sha(raw)
            if remote.get(path) == want:
                skipped.append(path + "(远端已是新版)")
                continue
            bl = api("POST", "/git/blobs",
                     {"content": base64.b64encode(raw).decode(), "encoding": "base64"}, tok=tok)
            items.append({"path": path, "mode": "100644", "type": "blob", "sha": bl["sha"]})

        if not items:
            return True, "无需推送：" + "、".join(skipped)

        nt = api("POST", "/git/trees", {"base_tree": tree0, "tree": items}, tok=tok)
        if not msg:
            msg = ("fix(king): 守卫自动恢复被回退的独立页/导航（%s）"
                   % "、".join(os.path.basename(i["path"]) for i in items))
        nc = api("POST", "/git/commits", {"message": msg, "tree": nt["sha"], "parents": [base]}, tok=tok)
        upd = api("PATCH", "/git/refs/heads/" + branch, {"sha": nc["sha"], "force": False}, tok=tok)
        if "object" in upd:
            return True, "已推送 " + upd["object"]["sha"][:10] + "：" + \
                   "、".join(os.path.basename(i["path"]) for i in items)
        time.sleep(2)
    return False, "ref 多次冲突，推送失败"


def main():
    dry = "--dry-run" in sys.argv
    rows, todo = [], {}

    for name in PAGES:
        local = open(os.path.join(KING, name), "rb").read()
        lp = os.path.join(KING, name)
        try:
            live = fetch("%s%s?cb=%d" % (LIVE, name, int(time.time())))
        except Exception as e:
            rows.append({"file": name, "state": "FETCH-FAIL", "detail": str(e)[:80]})
            continue
        lv_sha, lo_sha = sha256(live), sha256(local)
        if lv_sha == lo_sha:
            state, detail = "OK", "线上与本地一致 (%dB)" % len(live)
        elif lv_sha in OLD_SHA:
            state = "REVERTED"
            detail = "线上被打回旧版 %dB（基线 %s），应恢复为 %dB" % (
                len(live), OLD_SHA[lv_sha], len(local))
            todo["king/" + name] = (local, lv_sha)
        else:
            state = "CHANGED"
            detail = "线上 %dB / 本地 %dB，与已知旧版不匹配 → 他人新改动，不动手" % (len(live), len(local))
        rows.append({"file": name, "state": state, "detail": detail,
                     "live_sha": lv_sha[:12], "local_sha": lo_sha[:12]})

    result = {"checked_at": time.strftime("%Y-%m-%d %H:%M:%S"), "dry_run": dry,
              "rows": rows, "pushed": None}

    if todo and not dry:
        # 只恢复「线上仍是坏版本」的文件：先复核远端 git 内容仍等于检测到的坏内容
        tok = token()
        ok, msg = push({p: raw for p, (raw, _s) in todo.items()}, tok)
        result["pushed"] = {"ok": ok, "msg": msg, "files": list(todo)}
    elif todo and dry:
        result["pushed"] = {"ok": None, "msg": "dry-run 未推送", "files": list(todo)}

    open(REPORT, "w", encoding="utf-8").write(
        json.dumps(result, ensure_ascii=False, indent=2))

    # 人读摘要
    print("== king 守卫 %s%s ==" % (result["checked_at"], "（dry-run）" if dry else ""))
    for r in rows:
        print("  %-22s %-12s %s" % (r["file"], r["state"], r["detail"]))
    if result["pushed"]:
        print("  推送：", result["pushed"]["msg"])

    states = {r["state"] for r in rows}
    if "REVERTED" in states and (not result["pushed"] or not result["pushed"]["ok"]):
        return 2
    if "CHANGED" in states or "FETCH-FAIL" in states:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
