"""Support tools for the rug store, backed by mock data.

These are plain Python functions with no audio or LLM dependency, so the same
logic is used by the LiveKit voice worker, the text brain and the simulator.
Every function returns a dict the LLM can read; errors are returned as data
(``{"found": False, ...}``) instead of raised, so the agent can explain them.
"""
from __future__ import annotations

import difflib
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


def today() -> date:
    """Store's "today". The LLM has no clock, so dates are always computed here.

    STORE_TODAY pins "today" so scripted tests and simulator runs are reproducible.
    """
    pinned = os.getenv("STORE_TODAY")
    return date.fromisoformat(pinned) if pinned else date.today()


_DIGIT_WORDS = {"zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2",
                "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
                "eight": "8", "nine": "9"}
# Hindi digits: Devanagari words and numerals are always on (no clash with English).
_DIGIT_WORDS.update({"शून्य": "0", "जीरो": "0", "ज़ीरो": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4",
                     "पांच": "5", "पाँच": "5", "छह": "6", "छः": "6", "छै": "6", "सात": "7", "आठ": "8", "नौ": "9"})
_DIGIT_WORDS.update({d: str(i) for i, d in enumerate("०१२३४५६७८९")})
# Romanized Hindi only in Hindi mode: "do", "ek" would clash with English words otherwise.
_ROMAN_HINDI = {"shunya": "0", "ek": "1", "do": "2", "teen": "3", "tin": "3", "char": "4", "chaar": "4",
                "paanch": "5", "panch": "5", "chhah": "6", "chhe": "6", "che": "6", "saat": "7", "aath": "8", "nau": "9"}
if os.getenv("AGENT_LANGUAGE", "english").strip().lower() == "hindi":
    _DIGIT_WORDS.update(_ROMAN_HINDI)
_REPEAT_WORDS = {"double": 2, "triple": 3, "डबल": 2, "ट्रिपल": 3}
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def spoken_to_digits(text: str) -> str:
    """Turn what the caller said into digits, deterministically.

    The LLM passes the caller's words through unchanged; we convert here, because
    small models often duplicate or drop digits when converting words themselves
    ("four eight two one three" came back as 482113 in a real call).
    Handles: "four eight two one three", "48 213", "#48213", "double seven", "oh".
    """
    # Devanagari numerals (४८२१३) -> ASCII first; \d would otherwise keep them as-is.
    text = str(text or "").translate(_DEVANAGARI_DIGITS)
    out: list[str] = []
    repeat = 1
    for tok in _split_glued(re.findall(r"[a-z]+|[\u0900-\u0963\u0970-\u097f]+|[\u0966-\u096f]|\d+", str(text or "").lower())):
        if tok in _REPEAT_WORDS:
            repeat = _REPEAT_WORDS[tok]
            continue
        digit = tok if tok.isdigit() else _DIGIT_WORDS.get(tok)
        if digit is None:
            repeat = 1  # filler words like "it's", "um" are ignored
            continue
        out.append(digit[0] * repeat + digit[1:] if repeat > 1 else digit)
        repeat = 1
    return "".join(out)


_GLUE_WORDS = sorted(list(_DIGIT_WORDS) + list(_REPEAT_WORDS), key=len, reverse=True)


def _split_glued(tokens: list[str]) -> list[str]:
    """Split number words that STT joined without a space ("sevenone" -> seven, one).

    Seen in a real call: "four sevenone zero five" was searched as 405.
    Only splits when the whole token is made of number words, so ordinary
    words ("someone", "often") are left alone.
    """
    out: list[str] = []
    for tok in tokens:
        if tok.isdigit() or tok in _DIGIT_WORDS or tok in _REPEAT_WORDS:
            out.append(tok)
            continue
        parts, rest = [], tok
        while rest:
            # skip "o" as a glue piece; it would split too eagerly
            match = next((w for w in _GLUE_WORDS if w != "o" and rest.startswith(w)), None)
            if not match:
                parts = None
                break
            parts.append(match)
            rest = rest[len(match):]
        out.extend(parts if parts else [tok])
    return out


def _clean_order_id(order_id: str) -> str:
    return spoken_to_digits(order_id)


def lookup_order(order_id: str) -> dict[str, Any]:
    """Return status, items and dates for an order."""
    oid = _clean_order_id(order_id)
    order = _STORE["orders"].get(oid)
    if not order:
        # Return what we searched for so the agent can read it back to the caller.
        return {"found": False, "searched_for": oid, "digit_count": len(oid),
                "message": "No order with that number. Order numbers have 5 digits."}
    now = today()
    eta_facts = {}
    if order["eta"] and not order["delivered_on"]:
        days = (date.fromisoformat(order["eta"]) - now).days
        # Pre-computed so the model never does date arithmetic.
        eta_facts = {"days_until_eta": days, "overdue": days < 0}
    return {
        "found": True,
        "order_id": oid,
        "today": now.isoformat(),
        **eta_facts,
        "status": order["status"],
        "items": [i["name"] for i in order["items"]],
        "total": order["total"],
        "ordered_on": order["ordered_on"],
        "shipped_on": order["shipped_on"],
        "delivered_on": order["delivered_on"],
        "eta": order["eta"],
        "carrier": order["carrier"],
    }


def find_orders_by_phone(phone_last4: str, name: str) -> dict[str, Any]:
    """Find a caller's orders when they don't know the order number.

    Requires both the last four phone digits and a name match, so one guessed
    detail cannot reveal someone else's order.
    """
    last4 = spoken_to_digits(phone_last4)
    matches = []
    for oid, order in _STORE["orders"].items():
        if order["phone_last4"] != last4:
            continue
        if _name_matches(name, order["customer"]):
            matches.append({"order_id": oid, "status": order["status"],
                            "items": [i["name"] for i in order["items"]], "ordered_on": order["ordered_on"]})
    if not matches:
        return {"found": False, "message": "No orders match that phone number and name."}
    return {"found": True, "orders": matches}


def check_return_eligibility(order_id: str, as_of: date | None = None) -> dict[str, Any]:
    """Apply the return policy to an order. Does not start the return."""
    as_of = as_of or today()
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
    if as_of > deadline:
        return {"found": True, "order_id": oid, "eligible": False,
                "reason": f"The {policy['return_window_days']} day return window ended on {deadline.isoformat()}.",
                "window_ended_on": deadline.isoformat()}

    return {"found": True, "order_id": oid, "eligible": True,
            "return_by": deadline.isoformat(), "condition": policy["condition"],
            "refund_method": policy["refund_method"], "return_shipping": policy["return_shipping"],
            "refund_amount": order["total"]}


def initiate_return(order_id: str, reason: str, as_of: date | None = None) -> dict[str, Any]:
    """Start a return only if policy allows it."""
    check = check_return_eligibility(order_id, as_of=as_of)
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


def _name_matches(said: str | None, customer: str) -> bool:
    """Loose on purpose: STT mangles names. Real examples from calls:
    "Priyas Emma" for Priya Sharma, "Neha Ayer" for Sneha Iyer.
    Accept if a word shares its first 4 letters with the real name, or if the
    whole name is a close fuzzy match. Phone digits are the stricter check."""
    said_clean = " ".join(re.findall(r"[a-z]+", (said or "").lower()))
    if not said_clean:
        return False
    cust = customer.lower()
    said_words = [w for w in said_clean.split() if len(w) > 2]
    if any(w[:4] == c[:4] for w in said_words for c in cust.split()):
        return True
    return difflib.SequenceMatcher(None, said_clean, cust).ratio() >= 0.75


def verify_caller(order_id: str, name: str | None = None, phone_last4: str | None = None) -> dict[str, Any]:
    """Check the caller owns an order: name on the order OR last 4 phone digits."""
    oid = _clean_order_id(order_id)
    order = _STORE["orders"].get(oid)
    if not order:
        return {"verified": False, "found": False, "searched_for": oid, "digit_count": len(oid),
                "message": "No order with that number. Order numbers have 5 digits."}
    ok = (bool(phone_last4) and spoken_to_digits(phone_last4) == order["phone_last4"]) or \
         (bool(name) and _name_matches(name, order["customer"]))
    if not ok:
        return {"verified": False, "found": True, "order_id": oid,
                "message": "Details don't match this order. Do not share any order details."}
    return {"verified": True, "order_id": oid}


# Tools that reveal or change an order. They only run for orders verified in this call.
PROTECTED = {"lookup_order", "check_return_eligibility", "initiate_return", "cancel_order"}


class SupportSession:
    """Per-call state. Enforces verification in code, not just in the prompt,
    because a prompt rule can be talked around and a code check cannot."""

    def __init__(self) -> None:
        self.verified_orders: set[str] = set()

    def run(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name in PROTECTED:
            oid = _clean_order_id(args.get("order_id", ""))
            if oid not in self.verified_orders:
                return {"verified": False, "order_id": oid,
                        "message": "Caller not verified for this order. Ask for the name on the order "
                                   "or the last four digits of their phone number, then call verify_caller."}
        result = run_tool(name, args)
        if name == "verify_caller" and result.get("verified"):
            self.verified_orders.add(result["order_id"])
        if name == "find_orders_by_phone" and result.get("found"):
            # Phone + name together is stronger than verify_caller, so these count as verified.
            self.verified_orders.update(o["order_id"] for o in result["orders"])
        return result


# Registry used by the text brain. Kept here so tool schemas live next to the code.
TOOL_FUNCTIONS = {
    "verify_caller": verify_caller,
    "lookup_order": lookup_order,
    "check_return_eligibility": check_return_eligibility,
    "initiate_return": initiate_return,
    "cancel_order": cancel_order,
    "find_orders_by_phone": find_orders_by_phone,
    "product_info": product_info,
    "get_policy": get_policy,
    "escalate_to_human": escalate_to_human,
}

TOOL_SCHEMAS = [
    {"name": "verify_caller", "description": "Confirm the caller owns an order before sharing or changing anything about it. Needs the order number plus the name on the order or the last four phone digits. Each order is verified separately.",
     "input_schema": {"type": "object", "properties": {"order_id": {"type": "string", "description": "As the caller said it"}, "name": {"type": "string"}, "phone_last4": {"type": "string", "description": "As the caller said it"}}, "required": ["order_id"]}},
    {"name": "lookup_order", "description": "Look up an order's status, items, ship and delivery dates.",
     "input_schema": {"type": "object", "properties": {"order_id": {"type": "string", "description": "Order number exactly as the caller said it, words or digits. Do not convert it yourself."}}, "required": ["order_id"]}},
    {"name": "check_return_eligibility", "description": "Check if an order can be returned under policy. Call before promising any return or refund.",
     "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}},
    {"name": "initiate_return", "description": "Start a return after the customer confirms they want it.",
     "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}, "reason": {"type": "string"}}, "required": ["order_id", "reason"]}},
    {"name": "cancel_order", "description": "Cancel an order that has not shipped, after the customer confirms.",
     "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}},
    {"name": "find_orders_by_phone", "description": "Find orders when the caller doesn't know the order number. Needs the last four digits of their phone number and their name.",
     "input_schema": {"type": "object", "properties": {"phone_last4": {"type": "string", "description": "As the caller said it"}, "name": {"type": "string"}}, "required": ["phone_last4", "name"]}},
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
