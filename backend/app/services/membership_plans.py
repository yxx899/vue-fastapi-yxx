"""会员套餐定义（展示用 + 下单用）。"""

from __future__ import annotations

PLANS: list[dict] = [
    {
        "code": "month",
        "name": "知识库 Pro 月卡",
        "badge": "知识库会员 无限续期",
        "price_yuan": 36.8,
        "amount_fen": 3680,
        "days": 30,
        "stock_label": "库存充足",
        "cover": "/membership/hero.jpg",
    },
    {
        "code": "week",
        "name": "知识库 Pro 周卡",
        "badge": "知识库会员 无限续期",
        "price_yuan": 15.8,
        "amount_fen": 1580,
        "days": 7,
        "stock_label": "库存充足",
        "cover": "/membership/hero.jpg",
    },
    {
        "code": "day",
        "name": "知识库 Pro 天卡",
        "badge": "知识库会员 无限续期",
        "price_yuan": 2.6,
        "amount_fen": 260,
        "days": 1,
        "stock_label": "库存充足",
        "cover": "/membership/hero.jpg",
    },
]


def get_plan(code: str) -> dict | None:
    for p in PLANS:
        if p["code"] == code:
            return p
    return None
