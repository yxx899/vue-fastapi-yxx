"""测试签到领会员 + 到期锁定/续费解锁（数据不删除）。"""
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
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode() or "{}"
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"detail": raw}


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    st, login = req("POST", "/auth/login", {"username": "admin", "password": "admin123"})
    assert st == 200, login
    headers = {"Authorization": f"Bearer {login['access_token']}", "X-Auth-Type": "tenant"}

    # 重置为非会员，并清掉签到计数（直接再签到）
    st, reset = req("POST", "/membership/reset", {}, headers)
    assert st == 200 and reset.get("is_member") is False, reset
    print("reset_ok", reset.get("message"))

    st, plans = req("GET", "/membership/plans", headers=headers)
    print(
        "plans",
        "can_checkin=",
        plans.get("can_checkin"),
        "count=",
        plans.get("checkin_count"),
        "max=",
        plans.get("checkin_max_days"),
    )

    # 若今日已签到，仍应能读到状态；首次签到应成功
    if plans.get("can_checkin"):
        st, cin = req("POST", "/membership/checkin", {}, headers)
        assert st == 200, cin
        assert cin.get("is_member") is True, cin
        print("checkin_ok", cin.get("message"), cin.get("checkin_count"))
        # 当天再次签到应失败
        st2, again = req("POST", "/membership/checkin", {}, headers)
        assert st2 == 400, again
        print("double_checkin_blocked", again.get("detail"))
    else:
        print("skip_checkin_today_already_done_or_maxed")
        # 用演示支付保证后续有会员态来造超额数据
        st, order = req("POST", "/membership/orders", {"plan_code": "day"}, headers)
        assert st == 200, order
        st, paid = req("POST", f"/membership/orders/{order['out_trade_no']}/demo-pay", {}, headers)
        assert st == 200 and paid.get("status") == "paid", paid
        print("demo_pay_fallback_ok")

    # 确保会员期间有 >3 个知识库（造超额）
    st, kbs = req("GET", "/knowledge-bases", headers=headers)
    assert st == 200, kbs
    existing = len(kbs.get("items") or [])
    need = max(0, 4 - existing)
    for i in range(need):
        st, created = req(
            "POST",
            "/knowledge-bases",
            {"name": f"锁定测试库-{existing + i + 1}", "description": "checkin-lock-test"},
            headers,
        )
        assert st == 200, created
        print("created_kb", created.get("id"), created.get("name"))

    st, kbs2 = req("GET", "/knowledge-bases", headers=headers)
    total_kbs = kbs2.get("total") or len(kbs2.get("items") or [])
    assert total_kbs >= 4, kbs2
    print("kb_total", total_kbs)

    # 重置非会员 -> 超额锁定，但列表仍能看到（数据保留）
    st, reset2 = req("POST", "/membership/reset", {}, headers)
    assert st == 200 and reset2.get("is_member") is False, reset2

    st, plans3 = req("GET", "/membership/plans", headers=headers)
    locked_kbs = plans3.get("locked_kbs") or 0
    print("after_expire_locked_kbs", locked_kbs, "locked_docs", plans3.get("locked_docs"))
    assert locked_kbs >= 1, plans3

    st, kbs3 = req("GET", "/knowledge-bases", headers=headers)
    assert st == 200, kbs3
    items = kbs3.get("items") or []
    locked_items = [x for x in items if x.get("membership_locked")]
    unlocked_items = [x for x in items if not x.get("membership_locked")]
    print("kb_list_locked", len(locked_items), "unlocked", len(unlocked_items), "total_visible", len(items))
    assert len(items) >= 4, "数据被清掉了，不应删除"
    assert len(locked_items) >= 1
    assert len(unlocked_items) <= 3

    # 续费（演示支付）后应全部解锁
    st, order = req("POST", "/membership/orders", {"plan_code": "day"}, headers)
    assert st == 200, order
    st, paid = req("POST", f"/membership/orders/{order['out_trade_no']}/demo-pay", {}, headers)
    assert st == 200 and paid.get("status") == "paid", paid

    st, plans4 = req("GET", "/membership/plans", headers=headers)
    assert plans4.get("is_member") is True, plans4
    assert (plans4.get("locked_kbs") or 0) == 0, plans4
    print("after_renew_unlocked", plans4.get("locked_kbs"), plans4.get("membership_expires_at"))

    st, kbs4 = req("GET", "/knowledge-bases", headers=headers)
    still_locked = [x for x in (kbs4.get("items") or []) if x.get("membership_locked")]
    assert not still_locked, still_locked
    print("PASS checkin+lock/unlock")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
