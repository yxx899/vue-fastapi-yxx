"""售后退款：按天折算 + 选择原因后关闭会员。"""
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

    from app.services.membership import calc_prorated_refund, calc_used_days
    from datetime import datetime, timedelta

    # 月卡 3680 分 / 30 天，用 1 天 → 退 29/30
    c = calc_prorated_refund(3680, 30, 1)
    assert c["used_days"] == 1 and c["refund_fen"] == (3680 * 29) // 30, c
    print("calc_ok", c["refund_fen"], c["deduct_fen"])

    # 不足一天按一天
    used = calc_used_days(datetime.utcnow() - timedelta(hours=3))
    assert used == 1, used

    st, login = req("POST", "/auth/login", {"username": "admin", "password": "admin123"})
    assert st == 200, login
    headers = {"Authorization": f"Bearer {login['access_token']}", "X-Auth-Type": "tenant"}

    st, order = req("POST", "/membership/orders", {"plan_code": "month"}, headers)
    assert st == 200, order
    st, paid = req("POST", f"/membership/orders/{order['out_trade_no']}/demo-pay", {}, headers)
    assert st == 200 and paid.get("status") == "paid", paid

    st, preview = req("GET", "/membership/refund/preview", headers=headers)
    assert st == 200 and preview.get("can_refund") is True, preview
    assert preview.get("used_days") == 1, preview
    assert preview.get("refund_fen") == (3680 * 29) // 30, preview
    assert preview.get("reasons"), preview
    print("preview_ok", preview.get("refund_yuan"), "reasons", len(preview["reasons"]))

    st, bad = req("POST", "/membership/refund", {"reason": ""}, headers)
    assert st == 422 or st == 400, bad

    reason = preview["reasons"][0]
    st, refunded = req("POST", "/membership/refund", {"reason": reason}, headers)
    assert st == 200, refunded
    assert refunded.get("is_member") is False, refunded
    assert refunded.get("refund_fen") == preview.get("refund_fen"), refunded
    print("refund_ok", refunded.get("message"))

    st, preview2 = req("GET", "/membership/refund/preview", headers=headers)
    assert st == 400, preview2
    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
