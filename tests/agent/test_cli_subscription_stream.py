"""Where a streamed Claude answer is complete enough for Hermes to run its tool calls."""

import json

import pytest

from agent.cli_subscription_stream import tool_batch_end

CALL = '<tool_call>' + json.dumps({"id":"c1","type":"function","function":{"name":"terminal","arguments":"{}"}}) + '</tool_call>'
INVOKE = '<invoke name="terminal"><parameter name="command">pwd</parameter></invoke>'


@pytest.mark.parametrize("text", [
    "Plain answer with no calls",
    "Let me check. " + CALL[:-5],  # the call itself is still being written
    "Let me check. " + CALL,  # a parallel call may follow
    CALL + "\n\n",
    CALL + "\n<tool_c",  # the next call's tag is half written
    CALL + "\n" + CALL[:30],
    "<function_calls>" + INVOKE + "\n",
])
def test_an_open_batch_keeps_streaming(text):
    assert tool_batch_end(text) is None


@pytest.mark.parametrize(("text", "kept"), [
    (CALL + "\n<tool_result>(empty)</tool_result>", CALL),
    ("Checking. " + CALL + "\n" + CALL + "\nEven echo returned nothing", "Checking. " + CALL + "\n" + CALL),
    ("<function_calls>" + INVOKE + INVOKE + "</function_calls>", "<function_calls>" + INVOKE + INVOKE + "</function_calls>"),
    ("<function_calls>" + INVOKE + "</function_calls>\n<function_results>",
     "<function_calls>" + INVOKE + "</function_calls>"),
])
def test_text_after_a_finished_batch_ends_the_answer(text, kept):
    assert text[:tool_batch_end(text)] == kept
