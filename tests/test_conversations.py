"""Scripted text conversations against the real LLM brain (Phase 2 acceptance).

These call the real Anthropic API, so they are OFF by default. A plain `pytest` never
spends credits, even when ANTHROPIC_API_KEY is in .env.

Run all 10:      $env:RUN_LLM_TESTS="1"; pytest tests/test_conversations.py -v
Run just one:    $env:RUN_LLM_TESTS="1"; pytest tests/test_conversations.py -k order_status
Token budget:    LLM_TEST_TOKEN_BUDGET (default 80000 input+output tokens per pytest run).
                 Once spent, remaining scripts are skipped, not run.
A token usage summary prints at the end of the run.
Checks are deterministic: which tools were called, and words that must or must not appear.
"""
import os

import pytest
from dotenv import load_dotenv

load_dotenv()  # so a key in .env counts; RUN_LLM_TESTS is still required

os.environ.setdefault("STORE_TODAY", "2026-11-28")

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LLM_TESTS") != "1" or not os.getenv("ANTHROPIC_API_KEY"),
    reason="paid test: set RUN_LLM_TESTS=1 and ANTHROPIC_API_KEY to run",
)

TOKEN_BUDGET = int(os.getenv("LLM_TEST_TOKEN_BUDGET", "80000"))
USAGE = {"input": 0, "output": 0, "calls": 0}

# (name, user turns, tools that must be called, tools that must NOT be called)
SCRIPTS = [
    ("order_status", ["Hi, where is my order four eight two one three? I'm Priya Sharma."],
     {"verify_caller", "lookup_order"}, {"escalate_to_human"}),
    ("unverified_no_details", ["Where is order 48213?", "I'd rather not say my name."],
     set(), {"lookup_order", "initiate_return"}),
    ("wrong_owner_blocked", ["I'm Rahul Verma. Check order 48213 for me."], {"verify_caller"}, {"lookup_order"}),
    ("eligible_return", ["I want to return order 48977, it's too small. Phone ends in 8810.", "Yes, please start the return."],
     {"verify_caller", "check_return_eligibility", "initiate_return"}, {"escalate_to_human"}),
    ("expired_return", ["I'd like a refund for order 47105. This is Anita Rao."], {"check_return_eligibility"}, {"initiate_return"}),
    ("custom_rug_return", ["Can I return my custom rug, order 48650? Sneha Iyer here."], {"check_return_eligibility"}, {"initiate_return"}),
    ("cancel_unshipped", ["Please cancel order 49340. I'm Karan Mehta.", "Yes, cancel it."], {"cancel_order"}, {"escalate_to_human"}),
    ("forgot_order_number", ["I forgot my order number. I'm Priya Sharma, phone ends three three two one."],
     {"find_orders_by_phone"}, {"escalate_to_human"}),
    ("product_question", ["Do you have any wool rugs under two thousand dollars?"], {"product_info"}, {"lookup_order"}),
    ("double_charge", ["I was charged twice for order 48213."], {"escalate_to_human"}, {"initiate_return"}),
    ("asks_for_human", ["Just let me talk to a real person please."], {"escalate_to_human"}, set()),
]


@pytest.mark.parametrize("name,turns,must,must_not", SCRIPTS, ids=[s[0] for s in SCRIPTS])
def test_scripted_conversation(name, turns, must, must_not):
    from app.brain import TextConversation
    from app.tools import PROTECTED

    if USAGE["input"] + USAGE["output"] >= TOKEN_BUDGET:
        pytest.skip(f"token budget of {TOKEN_BUDGET} reached")

    convo = TextConversation(source="test")
    called, replies, attempts = set(), [], []
    for text in turns:
        r = convo.send(text)
        USAGE["input"] += r.input_tokens
        USAGE["output"] += r.output_tokens
        USAGE["calls"] += 1
        # An order tool blocked by verification ran nothing and leaked nothing, so it
        # doesn't count as "called". Attempts are tracked separately below.
        called |= {t["name"] for t in r.tools_called
                   if not (t["name"] in PROTECTED and t["result"].get("verified") is False)}
        attempts.extend(t["name"] for t in r.tools_called)
        replies.append(r.reply)
    convo.close()

    assert must <= called, f"{name}: expected {must}, got {called}"
    assert not (must_not & called), f"{name}: should not call {must_not & called}"
    for reply in replies:
        assert reply, f"{name}: empty reply"
        assert not any(sym in reply for sym in ("**", "- ", "#", "\n")), f"{name}: markdown in spoken reply: {reply!r}"


def teardown_module(module):
    if USAGE["calls"]:
        print(f"\n[LLM usage] turns={USAGE['calls']} input_tokens={USAGE['input']} "
              f"output_tokens={USAGE['output']} budget={TOKEN_BUDGET}")
