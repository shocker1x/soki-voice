"""Deterministic tool tests. No API keys needed."""
from datetime import date

from app import tools

TODAY = date(2026, 11, 28)


def test_lookup_known_and_unknown_order():
    r = tools.lookup_order("48213")
    assert r["found"] and r["status"] == "in_transit" and r["eta"] == "2026-12-02"
    assert tools.lookup_order("99999")["found"] is False


def test_lookup_accepts_spoken_formats():
    assert tools.lookup_order("#48 213")["order_id"] == "48213"


def test_return_inside_window_is_eligible():
    r = tools.check_return_eligibility("48977", as_of=TODAY)  # delivered Nov 8
    assert r["eligible"] and r["return_by"] == "2026-12-08"


def test_return_outside_window_is_refused():
    r = tools.check_return_eligibility("47105", as_of=TODAY)  # delivered Sep 10
    assert r["eligible"] is False and "window" in r["reason"]


def test_custom_rug_not_returnable():
    assert tools.check_return_eligibility("48650", as_of=TODAY)["eligible"] is False


def test_undelivered_and_processing_orders():
    assert tools.check_return_eligibility("48213", as_of=TODAY)["eligible"] is False
    r = tools.check_return_eligibility("49340", as_of=TODAY)
    assert r["eligible"] is False and r["can_cancel"] is True


def test_initiate_return_respects_policy():
    assert tools.initiate_return("48977", "too small", as_of=TODAY)["started"] is True
    assert tools.initiate_return("47105", "changed mind", as_of=TODAY)["started"] is False


def test_cancel_only_before_shipping():
    assert tools.cancel_order("49340")["cancelled"] is True
    assert tools.cancel_order("48213")["cancelled"] is False


def test_product_search_by_material_and_price():
    r = tools.product_info("wool under 2000")
    assert r["count"] == 1 and r["products"][0]["sku"] == "WL-210"
    assert tools.product_info("jute")["count"] == 1


def test_escalation_records_ticket():
    before = len(tools.ESCALATIONS)
    r = tools.escalate_to_human("charged twice", "48213")
    assert r["escalated"] and len(tools.ESCALATIONS) == before + 1


def test_run_tool_handles_bad_input():
    assert "error" in tools.run_tool("nope", {})
    assert "error" in tools.run_tool("lookup_order", {"wrong": 1})


def test_spoken_numbers_convert_exactly():
    # Real failures from a call: the LLM sent 482113 and 489777 for these.
    assert tools.spoken_to_digits("four eight two one three") == "48213"
    assert tools.spoken_to_digits("It's four eight nine seven seven") == "48977"
    assert tools.spoken_to_digits("four eight nine double seven") == "48977"
    assert tools.spoken_to_digits("four nine three four oh") == "49340"
    assert tools.spoken_to_digits("48 213") == "48213"
    assert tools.lookup_order("four eight two one three")["found"] is True


def test_not_found_reports_what_was_searched():
    r = tools.lookup_order("four eight two one one three")
    assert r["found"] is False and r["searched_for"] == "482113" and r["digit_count"] == 6


def test_find_orders_by_phone_needs_phone_and_name():
    # STT heard "Priyas Emma" for Priya Sharma in a real call.
    r = tools.find_orders_by_phone("three three two one", "Priyas Emma")
    assert r["found"] and r["orders"][0]["order_id"] == "48213"
    assert tools.find_orders_by_phone("3321", "Rahul")["found"] is False   # wrong name
    assert tools.find_orders_by_phone("0000", "Priya")["found"] is False   # wrong phone


def test_session_blocks_order_details_until_verified():
    s = tools.SupportSession()
    assert s.run("lookup_order", {"order_id": "48213"})["verified"] is False
    assert s.run("verify_caller", {"order_id": "48213", "name": "Rahul"})["verified"] is False
    assert s.run("verify_caller", {"order_id": "48213", "phone_last4": "three three two one"})["verified"]
    assert s.run("lookup_order", {"order_id": "four eight two one three"})["found"] is True


def test_verification_is_per_order():
    # Real call: caller got details for 48977 (Rahul) and 48213 (Priya) with no checks.
    s = tools.SupportSession()
    s.run("verify_caller", {"order_id": "48213", "name": "Priya"})
    assert s.run("lookup_order", {"order_id": "48977"})["verified"] is False


def test_phone_lookup_verifies_found_orders():
    s = tools.SupportSession()
    s.run("find_orders_by_phone", {"phone_last4": "3321", "name": "Priya Sharma"})
    assert s.run("lookup_order", {"order_id": "48213"})["found"] is True


def test_lookup_gives_precomputed_date_facts(monkeypatch):
    monkeypatch.setenv("STORE_TODAY", "2026-11-28")
    r = tools.lookup_order("48213")  # eta Dec 2
    assert r["today"] == "2026-11-28" and r["days_until_eta"] == 4 and r["overdue"] is False


def test_return_tools_work_without_explicit_date(monkeypatch):
    # Regression: a parameter named `today` shadowed today() and crashed these
    # tools on every real call, while tests passing a date stayed green.
    monkeypatch.setenv("STORE_TODAY", "2026-11-28")
    assert tools.check_return_eligibility("48977")["eligible"] is True
    assert tools.initiate_return("48977", "too small")["started"] is True


def test_glued_number_words_from_stt():
    # Real call: STT joined "seven" and "one"; we searched 405 instead of 47105.
    assert tools.spoken_to_digits("four sevenone zero five") == "47105"
    assert tools.spoken_to_digits("fourseven onezero five") == "47105"
    assert tools.spoken_to_digits("doubleseven") == "77"
    assert tools.spoken_to_digits("someone said four eight two one three") == "48213"


def test_hindi_spoken_numbers():
    # Devanagari words, Devanagari numerals and mixed forms that Hindi STT can return.
    assert tools.spoken_to_digits("चार आठ दो एक तीन") == "48213"
    assert tools.spoken_to_digits("४८२१३") == "48213"
    assert tools.spoken_to_digits("चार सात एक ज़ीरो पाँच") == "47105"
    assert tools.spoken_to_digits("चार आठ नौ डबल सात") == "48977"
    assert tools.spoken_to_digits("मेरा order 48213 है") == "48213"
