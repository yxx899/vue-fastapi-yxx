"""微信支付 Native（扫码）V2：统一下单 + 验签回调。"""
from __future__ import annotations

import hashlib
import time
import uuid
from xml.etree import ElementTree as ET

import httpx

from app.config import settings


class WeChatPayError(RuntimeError):
    pass


def wechat_pay_configured() -> bool:
    return bool(
        settings.wechat_app_id
        and settings.wechat_mch_id
        and settings.wechat_api_key
        and settings.wechat_notify_url
    )


def _sign(params: dict[str, str], api_key: str) -> str:
    items = sorted((k, v) for k, v in params.items() if v not in (None, "") and k != "sign")
    raw = "&".join(f"{k}={v}" for k, v in items) + f"&key={api_key}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest().upper()


def _dict_to_xml(data: dict[str, str]) -> str:
    parts = ["<xml>"]
    for k, v in data.items():
        parts.append(f"<{k}><![CDATA[{v}]]></{k}>")
    parts.append("</xml>")
    return "".join(parts)


def _xml_to_dict(xml_text: str) -> dict[str, str]:
    root = ET.fromstring(xml_text)
    out: dict[str, str] = {}
    for child in root:
        out[child.tag] = (child.text or "").strip()
    return out


def create_native_order(
    *,
    out_trade_no: str,
    body: str,
    total_fee_fen: int,
    client_ip: str = "127.0.0.1",
) -> str:
    """统一下单，返回 code_url（微信扫码链接）。"""
    if not wechat_pay_configured():
        raise WeChatPayError(
            "未配置微信支付：请在 backend/.env 填写 WECHAT_APP_ID / WECHAT_MCH_ID / "
            "WECHAT_API_KEY / WECHAT_NOTIFY_URL（公网可访问的回调地址）"
        )

    nonce = uuid.uuid4().hex
    params = {
        "appid": settings.wechat_app_id,
        "mch_id": settings.wechat_mch_id,
        "nonce_str": nonce,
        "body": body[:120],
        "out_trade_no": out_trade_no,
        "total_fee": str(int(total_fee_fen)),
        "spbill_create_ip": client_ip or "127.0.0.1",
        "notify_url": settings.wechat_notify_url,
        "trade_type": "NATIVE",
    }
    params["sign"] = _sign(params, settings.wechat_api_key)
    xml = _dict_to_xml(params)

    with httpx.Client(timeout=20.0) as client:
        resp = client.post("https://api.mch.weixin.qq.com/pay/unifiedorder", content=xml.encode("utf-8"))
        resp.raise_for_status()
        data = _xml_to_dict(resp.text)

    if data.get("return_code") != "SUCCESS":
        raise WeChatPayError(data.get("return_msg") or "微信支付通信失败")
    if data.get("result_code") != "SUCCESS":
        raise WeChatPayError(data.get("err_code_des") or data.get("err_code") or "统一下单失败")
    code_url = data.get("code_url") or ""
    if not code_url:
        raise WeChatPayError("未返回支付二维码链接")
    return code_url


def verify_and_parse_notify(xml_text: str) -> dict[str, str]:
    data = _xml_to_dict(xml_text)
    if data.get("return_code") != "SUCCESS":
        raise WeChatPayError(data.get("return_msg") or "回调通信失败")
    sign = data.get("sign") or ""
    calc = _sign(data, settings.wechat_api_key)
    if not sign or sign.upper() != calc.upper():
        raise WeChatPayError("回调签名校验失败")
    if data.get("result_code") != "SUCCESS":
        raise WeChatPayError(data.get("err_code_des") or "支付未成功")
    return data


def notify_success_xml() -> str:
    return "<xml><return_code><![CDATA[SUCCESS]]></return_code><return_msg><![CDATA[OK]]></return_msg></xml>"


def notify_fail_xml(msg: str = "FAIL") -> str:
    return f"<xml><return_code><![CDATA[FAIL]]></return_code><return_msg><![CDATA[{msg}]]></return_msg></xml>"


def new_out_trade_no(prefix: str = "MB") -> str:
    return f"{prefix}{int(time.time())}{uuid.uuid4().hex[:10]}".upper()
