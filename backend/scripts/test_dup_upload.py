"""验证：租户内跨知识库同名文件上传应被拒绝。"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000/api"


def req(method: str, path: str, data=None, headers=None, multipart_file=None):
    h = dict(headers or {})
    body = None
    if multipart_file is not None:
        filename, content, ctype = multipart_file
        boundary = "----BoundaryDupUploadTest"
        chunks = [
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                f"Content-Type: {ctype}\r\n\r\n"
            ).encode("utf-8"),
            content,
            f"\r\n--{boundary}--\r\n".encode("utf-8"),
        ]
        body = b"".join(chunks)
        h["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif data is not None:
        body = json.dumps(data).encode("utf-8")
        h["Content-Type"] = "application/json"
    request = urllib.request.Request(BASE + path, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as resp:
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
    st, login = req("POST", "/auth/login", {"username": "admin", "password": "admin123"})
    token = login.get("access_token")
    if not token:
        print("LOGIN_FAIL", st, login)
        return 1
    headers = {"Authorization": f"Bearer {token}", "X-Auth-Type": "tenant"}

    st, kbs = req("GET", "/knowledge-bases?page=1&page_size=100", headers=headers)
    kb_items = kbs.get("items") or []
    kb_name = {x["id"]: x["name"] for x in kb_items}
    print("KBS:", list(kb_name.items()))

    docs = []
    for kb in kb_items:
        st, d = req("GET", f"/documents?kb_id={kb['id']}&page=1&page_size=50", headers=headers)
        for it in d.get("items") or []:
            docs.append(
                {
                    "kb_id": kb["id"],
                    "kb_name": kb["name"],
                    "filename": it["filename"],
                    "doc_id": it["id"],
                }
            )
    print("DOCS_COUNT:", len(docs))

    if len(kb_items) < 2 or not docs:
        print("NEED_DATA: at least 2 kbs and 1 doc")
        return 1

    # 找一份只在某个库存在的文件，优先；否则用任意文件
    by_name: dict[str, list] = {}
    for d in docs:
        by_name.setdefault(d["filename"], []).append(d)

    source = None
    target = None
    for filename, rows in by_name.items():
        occupied = {r["kb_id"] for r in rows}
        free = [k for k in kb_items if k["id"] not in occupied]
        if free:
            source = min(rows, key=lambda r: r["doc_id"])
            target = free[0]
            break
    if source is None:
        source = min(docs, key=lambda r: r["doc_id"])
        target = next(k for k in kb_items if k["id"] != source["kb_id"])

    filename = source["filename"]
    expected_kb_names = {r["kb_name"] for r in by_name[filename]}
    print(
        "CASE:",
        {
            "filename": filename,
            "source_kb": source["kb_name"],
            "target_kb": target["name"],
            "already_in": sorted(expected_kb_names),
        },
    )

    fake = b"%PDF-1.4\n%dup-upload-test\ntrailer\n%%EOF\n"
    st, payload = req(
        "POST",
        f"/documents/upload?kb_id={target['id']}&chunk_size=500&chunk_overlap=50",
        headers=headers,
        multipart_file=(filename, fake, "application/pdf"),
    )
    print("STATUS:", st)
    print("BODY:", payload)

    detail = payload.get("detail") if isinstance(payload, dict) else None
    named_ok = isinstance(detail, str) and any(name in detail for name in expected_kb_names)
    ok = (
        st == 400
        and isinstance(detail, str)
        and filename in detail
        and "无法重复上传" in detail
        and named_ok
    )
    if not ok:
        print("FAIL: cross-kb duplicate not blocked correctly")
        return 1

    # 同库再次上传也应拒绝
    st2, payload2 = req(
        "POST",
        f"/documents/upload?kb_id={source['kb_id']}&chunk_size=500&chunk_overlap=50",
        headers=headers,
        multipart_file=(filename, fake, "application/pdf"),
    )
    print("SAME_KB_STATUS:", st2)
    print("SAME_KB_BODY:", payload2)
    if st2 != 400:
        print("FAIL: same-kb duplicate not blocked")
        return 1

    # 新文件名应可上传到目标库，再删掉，避免污染数据
    unique_name = "__dup_upload_probe_unique__.txt"
    st3, payload3 = req(
        "POST",
        f"/documents/upload?kb_id={target['id']}&chunk_size=200&chunk_overlap=20",
        headers=headers,
        multipart_file=(unique_name, b"hello probe\n", "text/plain"),
    )
    print("UNIQUE_STATUS:", st3, payload3)
    if st3 != 200:
        print("FAIL: unique filename should upload")
        return 1
    new_id = payload3.get("id")
    if new_id:
        st4, payload4 = req("DELETE", f"/documents/{new_id}", headers=headers)
        print("CLEANUP:", st4, payload4)

    print("PASS")
    return 0


if __name__ == "__main__":
    # Windows 控制台尽量输出 UTF-8
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
