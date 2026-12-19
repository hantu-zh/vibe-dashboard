# -*- coding: utf-8 -*-
"""Change the vibe-dashboard access password by rewriting gate.js constants.

Usage:
  python _gate/set_password.py            (interactive prompt, hidden input)
  python _gate/set_password.py --dry      (interactive, only print derived salt/hash)

Only gate.js needs to be committed & pushed afterwards.
"""
import base64, hashlib, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "gate.js")
ITER = 210000


def read_pw():
    if len(sys.argv) > 1 and sys.argv[1] not in ("--dry",):
        return sys.argv[1]
    import getpass
    a = getpass.getpass("新密码: ")
    b = getpass.getpass("再输一次: ")
    if a != b:
        print("两次输入不一致")
        sys.exit(1)
    return a


def main():
    dry = "--dry" in sys.argv
    pw = read_pw()
    if len(pw) < 10:
        print("密码太短：建议至少 12 位，别复用券商/邮箱密码")
        sys.exit(1)
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, ITER, 32)
    s_b64 = base64.b64encode(salt).decode()
    h_b64 = base64.b64encode(dk).decode()
    print("新 SALT:", s_b64)
    print("新 HASH:", h_b64)
    if dry:
        print("(dry run, gate.js 未修改)")
        return
    src = open(GATE, "r", encoding="utf-8").read()
    src2, n1 = re.subn(r"var SALT = '[^']*';", "var SALT = '%s';" % s_b64, src, count=1)
    src2, n2 = re.subn(r"var HASH = '[^']*';", "var HASH = '%s';" % h_b64, src2, count=1)
    if n1 != 1 or n2 != 1:
        print("未在 gate.js 中定位到 SALT/HASH 常量，放弃写入")
        sys.exit(1)
    open(GATE, "w", encoding="utf-8", newline="").write(src2)
    print("gate.js 已更新：提交并推送 gate.js 一个文件即可生效（全站共用）")
    print("已解锁设备不会被踢下线，直到其 30 天记住期到期；如需立刻失效可在浏览器点右下角锁图标")


if __name__ == "__main__":
    main()
