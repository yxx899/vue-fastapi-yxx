"""验证：差评生成管理员待办，并给出补文档建议。"""
from __future__ import annotations

import json
import sys
import urllib.error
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

    st, kbs = req("GET", "/knowledge-bases?page=1&page_size=20", headers=headers)
    kb_ids = [x["id"] for x in (kbs.get("items") or [])]
    if not kb_ids:
        print("NO_KB")
        return 1

    # 找一条已有 assistant 消息；没有就用历史会话
    st, sessions = req("GET", "/chat/sessions", headers=headers)
    sessions = sessions if isinstance(sessions, list) else sessions.get("items") or []
    message_id = None
    for s in sessions:
        st, msgs = req("GET", f"/chat/sessions/{s['id']}/messages", headers=headers)
        items = msgs if isinstance(msgs, list) else msgs.get("items") or msgs.get("messages") or []
        for m in items:
            if m.get("role") == "assistant" and m.get("id"):
                message_id = m["id"]
                break
        if message_id:
            break

    if not message_id:
        print("NO_ASSISTANT_MESSAGE: 请先在问答页问一句再测")
        return 1

    print("USE_MESSAGE", message_id)
    st, fb = req(
        "POST",
        f"/chat/messages/{message_id}/feedback",
        {"feedback": -1, "reason": "知识库缺少相关文档；内容不完整"},
        headers=headers,
    )
    print("FEEDBACK", st, fb)
    if st != 200:
        return 1

    st, summary = req("GET", "/feedback-todos/summary", headers=headers)
    print("SUMMARY", st, summary)
    st, todos = req("GET", "/feedback-todos?status=open&page=1&page_size=20", headers=headers)
    print("TODOS_TOTAL", todos.get("total"))
    items = todos.get("items") or []
    hit = next((x for x in items if x.get("message_id") == message_id), items[0] if items else None)
    if not hit:
        print("FAIL: no todo created")
        return 1
    print("TODO", {
        "id": hit["id"],
        "suggestion": hit.get("suggestion"),
        "reason": hit.get("feedback_reason"),
        "kb_names": hit.get("kb_names"),
    })
    if "建议" not in (hit.get("suggestion") or ""):
        print("FAIL: suggestion missing")
        return 1

    st, upd = req("POST", f"/feedback-todos/{hit['id']}/status", {"status": "done"}, headers=headers)
    print("DONE", st, upd)
    if st != 200:
        return 1

    # 重开差评再测忽略；最后改好评应关闭 open todo
    st, fb2 = req(
        "POST",
        f"/chat/messages/{message_id}/feedback",
        {"feedback": -1, "reason": "过时或与制度不符"},
        headers=headers,
    )
    print("FEEDBACK2", st, fb2)
    st, todos2 = req("GET", "/feedback-todos?status=open&page=1&page_size=50", headers=headers)
    hit2 = next((x for x in (todos2.get("items") or []) if x.get("message_id") == message_id), None)
    if not hit2:
        print("FAIL: reopen todo missing")
        return 1
    if "更新" not in (hit2.get("suggestion") or "") and "现行" not in (hit2.get("suggestion") or ""):
        print("WARN: outdated suggestion wording unexpected:", hit2.get("suggestion"))

    st, fb3 = req("POST", f"/chat/messages/{message_id}/feedback", {"feedback": 1}, headers=headers)
    print("FEEDBACK_GOOD", st, fb3)
    st, todos3 = req("GET", "/feedback-todos?status=open&page=1&page_size=50", headers=headers)
    still = next((x for x in (todos3.get("items") or []) if x.get("message_id") == message_id), None)
    if still:
        print("FAIL: good feedback should dismiss open todo")
        return 1

    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
