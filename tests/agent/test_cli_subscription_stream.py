"""Where a streamed Claude answer is complete enough for Hermes to run its tool calls."""

import json

import pytest

from agent.cli_subscription_stream import tool_batch_end

CALL = '<tool_call>' + json.dumps({"id":"c1","type":"function","function":{"name":"terminal","arguments":"{}"}}) + '</tool_call>'
CALL2 = CALL.replace('"c1"', '"c2"')
INVOKE = '<invoke name="terminal"><parameter name="command">pwd</parameter></invoke>'
INVOKE2 = INVOKE.replace("pwd", "date")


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
    ("Checking. " + CALL + "\n" + CALL2 + "\nEven echo returned nothing", "Checking. " + CALL + "\n" + CALL2),
    ("<function_calls>" + INVOKE + INVOKE2 + "</function_calls>", "<function_calls>" + INVOKE + INVOKE2 + "</function_calls>"),
    ("<function_calls>" + INVOKE + "</function_calls>\n<function_results>",
     "<function_calls>" + INVOKE + "</function_calls>"),
])
def test_text_after_a_finished_batch_ends_the_answer(text, kept):
    assert text[:tool_batch_end(text)] == kept


def _invoke(tool, **params):
    return f'<invoke name="{tool}">' + "".join(f'<parameter name="{k}">{v}</parameter>' for k, v in params.items()) + "</invoke>"


def test_a_repeated_call_ends_the_batch_at_its_first_copy():
    """Live, one answer repeated the same browser_exec call 180 times until the 128k output cap: the
    batch never "finished", so the CLI ran 14 minutes. The first repeat already ends it."""
    first = _invoke("browser_exec", code="goto_url('x')")
    text = "<function_calls>" + first + "\n" + first + "\n" + first
    assert text[:tool_batch_end(text)] == "<function_calls>" + first


def test_a_result_the_model_wrote_itself_ends_the_batch():
    """Live, the model answered its own calls as ``<invoke name="tool_result">`` blocks and then made
    calls built on those invented errors; only the calls before the first invented result run."""
    calls = _invoke("skill_view", name="notes") + _invoke("web_search", query="bill")
    text = calls + _invoke("tool_result", content="Error: skill failed to load") + _invoke("read_file", path="/x")
    assert text[:tool_batch_end(text)] == calls


def test_a_call_named_by_its_own_tag_is_a_batch_for_offered_tools():
    call = "<browser_exec><code>print(1)</code><timeout_s>400</timeout_s></browser_exec>"
    names = frozenset({"browser_exec", "terminal"})
    assert tool_batch_end(call + "\n", names) is None
    assert tool_batch_end(call + "\n<browser_e", names) is None  # the next call's tag is half written
    assert (call + "\nDone.")[:tool_batch_end(call + "\nDone.", names)] == call
    # Not an offered tool: ordinary markup in an answer, never a call.
    assert tool_batch_end("<code>print(1)</code>\nDone.", names) is None


def test_a_call_named_in_its_own_element_is_a_batch():
    """Live (29.11), claude-cli wrote ``<invoke_name>terminal</invoke_name><parameter …></invoke_name>``;
    unrecognised, the CLI ran to its 128k output cap (17 minutes). The batch ends where the prose starts."""
    call = ('<invoke_name>terminal</invoke_name>\n<parameter name="command">ls</parameter>\n'
            '<parameter name="timeout">60</parameter>\n</invoke_name>')
    second = call.replace(">ls<", ">pwd<")
    assert tool_batch_end(call[:60]) is None  # arguments still being written
    assert tool_batch_end(call + "\n\n" + second[:40]) is None  # the next call is being written
    text = call + "\n\n" + second + "\n\nEvery tool returned nothing."
    assert text[:tool_batch_end(text)] == call + "\n\n" + second
