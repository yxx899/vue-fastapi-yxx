"""非会员不可用历史问答/问答审计；会员可用。"""
import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000/api"


def req(method, path, data=None, headers=None):
    h = dict(headers or {})
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE + path, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    st, login = req("POST", "/auth/login", {"username": "admin", "password": "admin123"})
    assert st == 200, login
    headers = {"Authorization": f"Bearer {login['access_token']}", "X-Auth-Type": "tenant"}

    st, reset = req("POST", "/membership/reset", {}, headers)
    assert st == 200, reset

    st, me = req("GET", "/auth/me", headers=headers)
    assert st == 200 and me.get("is_member") is False, me
    print("me_non_member", me.get("is_member"))

    st, hist = req("GET", "/chat/history", headers=headers)
    print("history", st, hist.get("detail"))
    assert st == 403 and "历史问答" in str(hist.get("detail"))

    st, audit = req("GET", "/audit/logs", headers=headers)
    print("audit", st, audit.get("detail"))
    assert st == 403 and "问答审计" in str(audit.get("detail"))

    st, order = req("POST", "/membership/orders", {"plan_code": "day"}, headers)
    assert st == 200, order
    st, paid = req("POST", f"/membership/orders/{order['out_trade_no']}/demo-pay", {}, headers)
    assert st == 200 and paid.get("status") == "paid", paid

    st, me2 = req("GET", "/auth/me", headers=headers)
    assert me2.get("is_member") is True, me2
    print("me_member", me2.get("is_member"))

    st, hist2 = req("GET", "/chat/history", headers=headers)
    print("history_ok", st, hist2.get("total"))
    assert st == 200

    st, audit2 = req("GET", "/audit/logs", headers=headers)
    print("audit_ok", st, audit2.get("total"))
    assert st == 200

    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
