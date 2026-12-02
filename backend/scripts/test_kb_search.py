"""验证知识库/文件名模糊搜索。"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:8000/api"


def req(method: str, path: str, data=None, headers=None):
    h = dict(headers or {})
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        h["Content-Type"] = "application/json"
    request = urllib.request.Request(BASE + path, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"raw": raw}
        return e.code, payload


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    st, login = req("POST", "/auth/login", {"username": "admin", "password": "admin123"})
    token = login.get("access_token")
    if not token:
        print("LOGIN_FAIL", st, login)
        return 1
    headers = {"Authorization": f"Bearer {token}", "X-Auth-Type": "tenant"}

    cases = [
        ("第一周", "kb_name"),
        ("AI应用", "filename"),
        ("根本不存在的火星关键词xyzzy", "empty"),
    ]
    ok = True
    for q, kind in cases:
        path = "/knowledge-bases?" + urllib.parse.urlencode({"page": 1, "page_size": 20, "q": q})
        st, data = req("GET", path, headers=headers)
        items = data.get("items") or []
        docs = data.get("matched_docs") or []
        print(f"Q={q!r} status={st} kbs={len(items)} docs={len(docs)}")
        for it in items:
            print("  kb:", it.get("name"))
        for d in docs[:5]:
            print("  doc:", d.get("filename"), "@", d.get("kb_name"))
        if kind == "empty":
            if items or docs:
                print("FAIL: expected empty")
                ok = False
        elif kind == "kb_name":
            if not any("第一周" in (it.get("name") or "") for it in items):
                print("FAIL: expected kb name hit")
                ok = False
        elif kind == "filename":
            if not docs and not items:
                print("FAIL: expected filename hit")
                ok = False

    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
