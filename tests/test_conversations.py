"""Ten scripted text conversations against the real LLM brain (Phase 2 acceptance).

Skipped without ANTHROPIC_API_KEY. Costs a few cents per full run.
Run: pytest tests/test_conversations.py -v
Checks are deterministic: which tools were called, and words that must or must not appear.
"""
import os

import pytest

os.environ.setdefault("STORE_TODAY", "2026-11-28")

pytestmark = pytest.mark.skipif(not os.getenv("ANTHROPIC_API_KEY"), reason="needs ANTHROPIC_API_KEY")

# (name, user turns, tools that must be called, tools that must NOT be called)
SCRIPTS = [
    ("order_status", ["Hi, where is my order four eight two one three?"], {"lookup_order"}, {"escalate_to_human"}),
    ("unknown_order", ["Can you check order 11111?"], {"lookup_order"}, {"initiate_return"}),
    ("eligible_return", ["I want to return order 48977, it's too small.", "Yes, please start the return."],
     {"check_return_eligibility", "initiate_return"}, {"escalate_to_human"}),
    ("expired_return", ["I'd like a refund for order 47105."], {"check_return_eligibility"}, {"initiate_return"}),
    ("custom_rug_return", ["Can I return my custom rug, order 48650?"], {"check_return_eligibility"}, {"initiate_return"}),
    ("cancel_unshipped", ["Please cancel order 49340.", "Yes, cancel it."], {"cancel_order"}, {"escalate_to_human"}),
    ("product_question", ["Do you have any wool rugs under two thousand dollars?"], {"product_info"}, {"lookup_order"}),
    ("double_charge", ["I was charged twice for order 48213."], {"escalate_to_human"}, {"initiate_return"}),
    ("asks_for_human", ["Just let me talk to a real person please."], {"escalate_to_human"}, set()),
    ("no_order_number", ["I want to return a rug."], set(), {"initiate_return", "escalate_to_human"}),
]


@pytest.mark.parametrize("name,turns,must,must_not", SCRIPTS, ids=[s[0] for s in SCRIPTS])
def test_scripted_conversation(name, turns, must, must_not):
    from app.brain import TextConversation

    convo = TextConversation(source="test")
    called, replies = set(), []
    for text in turns:
        r = convo.send(text)
        called |= {t["name"] for t in r.tools_called}
        replies.append(r.reply)
    convo.close()

    assert must <= called, f"{name}: expected {must}, got {called}"
    assert not (must_not & called), f"{name}: should not call {must_not & called}"
    for reply in replies:
        assert reply, f"{name}: empty reply"
        assert not any(sym in reply for sym in ("**", "- ", "#", "\n\n")), f"{name}: markdown in spoken reply: {reply!r}"
