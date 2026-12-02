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
    token = login.get("access_token")
    if not token:
        print("LOGIN_FAIL", st, login)
        return 1
    headers = {"Authorization": f"Bearer {token}", "X-Auth-Type": "tenant"}
    st, plans = req("GET", "/membership/plans", headers=headers)
    print("demo_pay", plans.get("demo_pay"))
    st, order = req("POST", "/membership/orders", {"plan_code": "day"}, headers)
    print("order", st, order.get("out_trade_no"), order.get("demo"), order.get("status"))
    if st != 200:
        print(order)
        return 1
    st2, paid = req("POST", f"/membership/orders/{order['out_trade_no']}/demo-pay", {}, headers)
    print("paid", st2, paid.get("status"), paid.get("paid_at"))
    st3, plans2 = req("GET", "/membership/plans", headers=headers)
    print("expires", plans2.get("membership_expires_at"))
    ok = st2 == 200 and paid.get("status") == "paid" and plans2.get("membership_expires_at")
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
