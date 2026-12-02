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
    headers = {"Authorization": f"Bearer {login['access_token']}", "X-Auth-Type": "tenant"}

    st, order = req("POST", "/membership/orders", {"plan_code": "day"}, headers)
    assert st == 200, order
    st, paid = req("POST", f"/membership/orders/{order['out_trade_no']}/demo-pay", {}, headers)
    assert st == 200 and paid.get("status") == "paid", paid

    st, plans = req("GET", "/membership/plans", headers=headers)
    print("after_pay", plans.get("is_member"), plans.get("membership_expires_at"))
    assert plans.get("is_member") is True

    st, reset = req("POST", "/membership/reset", {}, headers)
    print("reset", st, reset.get("message"), reset.get("is_member"))
    assert st == 200 and reset.get("is_member") is False

    st, plans2 = req("GET", "/membership/plans", headers=headers)
    print("after_reset", plans2.get("is_member"), plans2.get("free_limits"))
    assert plans2.get("is_member") is False
    assert plans2.get("free_limits")
    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
