# -*- coding: utf-8 -*-
"""Ensure every standalone HTML page carries the access gate + noindex.

Usage: python _gate/ensure_gate.py [--check]
Idempotent. Exit code 0 always unless --check and files are missing gate.
"""
import os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXCLUDE_PREFIX = ("modules/", "backups/", "repos/", ".git/", "node_modules/", "_gate/")
EXCLUDE_EXACT = {"k/index.html", "king/dragon.html"}
HEAD_RE = re.compile(r"<head\b[^>]*>", re.I)
CHARSET_RE = re.compile(r"<meta[^>]*charset[^>]*>", re.I)
NOINDEX = '<meta name="robots" content="noindex,nofollow">'


def pages():
    out = []
    for dp, dn, fn in os.walk(ROOT):
        dn[:] = [d for d in dn if d not in (".git", "node_modules")]
        for f in fn:
            if not f.lower().endswith((".html", ".htm")):
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, ROOT).replace("\\", "/")
            if rel.startswith(EXCLUDE_PREFIX) or rel in EXCLUDE_EXACT:
                continue
            out.append((rel, p))
    return sorted(out)


def patch(rel, path, dry=False):
    with open(path, "r", encoding="utf-8", errors="surrogateescape", newline="") as fh:
        s = fh.read()
    changed = False
    depth = rel.count("/")
    prefix = "../" * depth
    tag = '<script src="%sgate.js"></script>' % prefix
    def insert_point(src):
        m = HEAD_RE.search(src)
        if not m:
            return None
        cm = CHARSET_RE.search(src, m.end(), m.end() + 600)
        return cm.end() if cm else m.end()

    if "gate.js" not in s:
        pos = insert_point(s)
        if pos is None:
            return False, "no-head", s
        s = s[:pos] + "\n" + tag + s[pos:]
        changed = True
    if "noindex" not in s.lower():
        m = HEAD_RE.search(s)
        if m:
            s = s[: m.end()] + "\n" + NOINDEX + s[m.end():]
            changed = True
    if changed:
        with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
            fh.write(s)
    return changed, "ok", s


def main():
    check = "--check" in sys.argv
    missing = []
    done = 0
    for rel, path in pages():
        changed, status, s = patch(rel, path, dry=check)
        if status != "ok":
            missing.append((rel, status))
            continue
        if changed:
            done += 1
        if check and "gate.js" not in s:
            missing.append((rel, "missing"))
    print("pages_scanned=%d patched=%d problems=%d" % (len(pages()), done, len(missing)))
    for rel, st in missing:
        print("PROBLEM %s %s" % (st, rel))
    return 1 if (check and missing) else 0


if __name__ == "__main__":
    sys.exit(main())
