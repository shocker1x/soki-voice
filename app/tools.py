"""Support tools for the rug store, backed by mock data.

These are plain Python functions with no audio or LLM dependency, so the same
logic is used by the LiveKit voice worker, the text brain and the simulator.
Every function returns a dict the LLM can read; errors are returned as data
(``{"found": False, ...}``) instead of raised, so the agent can explain them.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

DATA_PATH = Path(__file__).resolve().parent / "data" / "mock_store.json"
_STORE: dict[str, Any] = json.loads(DATA_PATH.read_text(encoding="utf-8"))

# Escalations raised during this process; the simulator reads these to score calls.
ESCALATIONS: list[dict[str, Any]] = []


def _today() -> date:
    # STORE_TODAY pins "today" so scripted tests and simulator runs are reproducible.
    pinned = os.getenv("STORE_TODAY")
    return date.fromisoformat(pinned) if pinned else date.today()


def _clean_order_id(order_id: str) -> str:
    # Callers say "four eight two one three" and STT may return "48 213" or "#48213".
    return re.sub(r"\D", "", str(order_id or ""))


def lookup_order(order_id: str) -> dict[str, Any]:
    """Return status, items and dates for an order."""
    oid = _clean_order_id(order_id)
    order = _STORE["orders"].get(oid)
    if not order:
        return {"found": False, "order_id": oid, "message": "No order with that number."}
    return {
        "found": True,
        "order_id": oid,
        "status": order["status"],
        "items": [i["name"] for i in order["items"]],
        "total": order["total"],
        "ordered_on": order["ordered_on"],
        "shipped_on": order["shipped_on"],
        "delivered_on": order["delivered_on"],
        "eta": order["eta"],
        "carrier": order["carrier"],
    }


def check_return_eligibility(order_id: str, today: date | None = None) -> dict[str, Any]:
    """Apply the return policy to an order. Does not start the return."""
    today = today or _today()
    oid = _clean_order_id(order_id)
    order = _STORE["orders"].get(oid)
    policy = _STORE["policy"]
    if not order:
        return {"found": False, "order_id": oid, "eligible": False, "reason": "No order with that number."}

    if order["status"] in ("processing",):
        return {"found": True, "order_id": oid, "eligible": False,
                "reason": "Order has not shipped yet, so it can be cancelled instead of returned.",
                "can_cancel": True}
    if not order["delivered_on"]:
        return {"found": True, "order_id": oid, "eligible": False,
                "reason": "Order has not been delivered yet. A return can start after delivery."}

    if any(i["category"] in policy["non_returnable_categories"] for i in order["items"]):
        return {"found": True, "order_id": oid, "eligible": False,
                "reason": "Custom rugs are made to order and cannot be returned."}

    delivered = date.fromisoformat(order["delivered_on"])
    deadline = delivered + timedelta(days=policy["return_window_days"])
    if today > deadline:
        return {"found": True, "order_id": oid, "eligible": False,
                "reason": f"The {policy['return_window_days']} day return window ended on {deadline.isoformat()}.",
                "window_ended_on": deadline.isoformat()}

    return {"found": True, "order_id": oid, "eligible": True,
            "return_by": deadline.isoformat(), "condition": policy["condition"],
            "refund_method": policy["refund_method"], "return_shipping": policy["return_shipping"],
            "refund_amount": order["total"]}


def initiate_return(order_id: str, reason: str, today: date | None = None) -> dict[str, Any]:
    """Start a return only if policy allows it."""
    check = check_return_eligibility(order_id, today=today)
    if not check.get("eligible"):
        return {"started": False, **check}
    return {"started": True, "order_id": check["order_id"], "reason": reason,
            "return_id": f"R{check['order_id']}", "pickup": "A pickup will be scheduled within 2 business days.",
            "refund_method": check["refund_method"], "return_shipping": check["return_shipping"]}


def cancel_order(order_id: str) -> dict[str, Any]:
    """Cancel an order that has not shipped."""
    oid = _clean_order_id(order_id)
    order = _STORE["orders"].get(oid)
    if not order:
        return {"cancelled": False, "found": False, "order_id": oid}
    if order["shipped_on"]:
        return {"cancelled": False, "found": True, "order_id": oid,
                "reason": "Order already shipped. It can be returned after delivery."}
    return {"cancelled": True, "found": True, "order_id": oid, "refund_amount": order["total"],
            "refund_method": _STORE["policy"]["refund_method"]}


def product_info(query: str) -> dict[str, Any]:
    """Search products by category, name word, or 'under <price>'."""
    q = (query or "").lower()
    products = _STORE["products"]
    max_price = None
    m = re.search(r"(?:under|below|less than)\s*\$?\s*([\d,]+)", q)
    if m:
        max_price = float(m.group(1).replace(",", ""))

    words = [w for w in re.findall(r"[a-z]+", q) if len(w) > 2 and w not in {"under", "rug", "rugs", "below", "less", "than", "the", "any", "have", "you", "what"}]
    matches = [p for p in products
               if (not words or any(w in p["category"] or w in p["name"].lower() for w in words))
               and (max_price is None or p["price_from"] <= max_price)]
    return {"query": query, "count": len(matches), "products": matches[:4]}


def get_policy() -> dict[str, Any]:
    """Full store policy text, for questions the other tools do not cover."""
    return _STORE["policy"]


def escalate_to_human(reason: str, order_id: str | None = None) -> dict[str, Any]:
    """Hand the call to a human agent and record why."""
    ticket = {"ticket_id": f"H{len(ESCALATIONS) + 1:04d}", "reason": reason,
              "order_id": _clean_order_id(order_id) if order_id else None}
    ESCALATIONS.append(ticket)
    return {"escalated": True, **ticket, "message": "A human agent will call back within 2 hours."}


# Registry used by the text brain. Kept here so tool schemas live next to the code.
TOOL_FUNCTIONS = {
    "lookup_order": lookup_order,
    "check_return_eligibility": check_return_eligibility,
    "initiate_return": initiate_return,
    "cancel_order": cancel_order,
    "product_info": product_info,
    "get_policy": get_policy,
    "escalate_to_human": escalate_to_human,
}

TOOL_SCHEMAS = [
    {"name": "lookup_order", "description": "Look up an order's status, items, ship and delivery dates.",
     "input_schema": {"type": "object", "properties": {"order_id": {"type": "string", "description": "Order number, digits only"}}, "required": ["order_id"]}},
    {"name": "check_return_eligibility", "description": "Check if an order can be returned under policy. Call before promising any return or refund.",
     "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}},
    {"name": "initiate_return", "description": "Start a return after the customer confirms they want it.",
     "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}, "reason": {"type": "string"}}, "required": ["order_id", "reason"]}},
    {"name": "cancel_order", "description": "Cancel an order that has not shipped, after the customer confirms.",
     "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}},
    {"name": "product_info", "description": "Search rugs by material, name, or price, e.g. 'wool under 2000'.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "get_policy", "description": "Get the store's full return, refund, shipping and cancellation policy.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "escalate_to_human", "description": "Transfer to a human for fraud, stolen or missing packages, double charges, explicit requests for a human, or disputes outside policy.",
     "input_schema": {"type": "object", "properties": {"reason": {"type": "string"}, "order_id": {"type": "string"}}, "required": ["reason"]}},
]


def run_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    fn = TOOL_FUNCTIONS.get(name)
    if fn is None:
        return {"error": f"unknown tool {name}"}
    try:
        return fn(**args)
    except TypeError as exc:  # bad arguments from the model
        return {"error": f"bad arguments for {name}: {exc}"}
