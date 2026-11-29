"""The ACP text bridge is what makes Hermes' own tools reachable on an ACP provider.

ACP has no OpenAI ``tools``/``tool_calls`` channel, so ``memory``,
``skill_manage``, ``todo`` and friends only work if the schemas travel into the
prompt as text and the calls are parsed back out of the response text. These
tests pin both halves plus the streaming shape, and check that the in-tree
consumer (``agent/copilot_acp_client.py``) still produces the same prompt it did
when it owned a private copy of this code.
"""

from __future__ import annotations

import json
import os
import sys
from types import SimpleNamespace

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from agent.acp_openai_bridge import (
    StreamChunks,
    completion_to_stream_chunks,
    extract_tool_calls_from_text,
    render_tool_bridge_sections,
    tool_specs_from_openai_tools,
)

_TOOLS = [
    {"type": "function", "function": {"name": "memory", "description": "d1", "parameters": {"a": 1}}},
    {"type": "function", "function": {"name": "read_file", "description": "d2", "parameters": {}}},
]


# ── prompt side ──────────────────────────────────────────────────────────────


def test_specs_are_flattened_and_malformed_entries_skipped():
    specs = tool_specs_from_openai_tools(
        [*_TOOLS, "junk", None, {"function": None}, {"function": {"name": "  "}}]
    )
    assert [s["name"] for s in specs] == ["memory", "read_file"]
    assert specs[0] == {"name": "memory", "description": "d1", "parameters": {"a": 1}}


def test_allowlist_forwards_only_the_named_tools():
    """An agent-as-provider runs its own read/edit tools; re-offering them would
    make Hermes re-run finished work, so those clients forward an allowlist."""
    specs = tool_specs_from_openai_tools(_TOOLS, allowlist=["memory"])
    assert [s["name"] for s in specs] == ["memory"]
    # No allowlist at all means "forward everything" — not "forward nothing".
    assert len(tool_specs_from_openai_tools(_TOOLS)) == 2
    assert tool_specs_from_openai_tools(_TOOLS, allowlist=[]) == []


def test_rendered_sections_carry_the_contract_and_the_schemas():
    sections = render_tool_bridge_sections(_TOOLS, {"type": "function"})
    assert len(sections) == 2
    assert "<tool_call>" in sections[0]
    payload = json.loads(sections[0].split("\n", 1)[1])
    assert [s["name"] for s in payload] == ["memory", "read_file"]
    assert sections[1].startswith("Tool choice hint:")


def test_no_tools_and_no_choice_render_nothing():
    """Callers splice the result unconditionally, so it must be safe to be empty."""
    assert render_tool_bridge_sections(None) == []
    assert render_tool_bridge_sections([]) == []
    assert render_tool_bridge_sections([{"function": {}}]) == []


# ── response side ────────────────────────────────────────────────────────────


def test_tool_call_block_is_parsed_and_stripped_from_the_text():
    calls, cleaned = extract_tool_calls_from_text(
        'Sure.\n<tool_call>{"id": "c1", "type": "function", "function": '
        '{"name": "memory", "arguments": "{\\"action\\": \\"add\\"}"}}</tool_call>\nDone.'
    )
    assert [c.function.name for c in calls] == ["memory"]
    assert calls[0].id == "c1"
    assert json.loads(calls[0].function.arguments) == {"action": "add"}
    # The user must not see the raw JSON.
    assert "<tool_call>" not in cleaned
    assert cleaned == "Sure.\nDone."


def test_multiple_blocks_are_all_parsed():
    text = "".join(
        f'<tool_call>{{"id": "c{i}", "type": "function", '
        f'"function": {{"name": "todo", "arguments": "{{}}"}}}}</tool_call>'
        for i in range(3)
    )
    calls, cleaned = extract_tool_calls_from_text(text)
    assert [c.id for c in calls] == ["c0", "c1", "c2"]
    assert cleaned == ""


def test_non_string_arguments_are_json_encoded_and_missing_ids_synthesised():
    calls, _ = extract_tool_calls_from_text(
        '<tool_call>{"type": "function", "function": '
        '{"name": "todo", "arguments": {"op": "list"}}}</tool_call>'
    )
    assert calls[0].function.arguments == '{"op": "list"}'
    assert calls[0].id == "acp_call_1"


def test_bare_json_is_a_fallback_only_when_no_block_matched():
    bare = '{"id": "c9", "type": "function", "function": {"name": "memory", "arguments": "{}"}}'
    calls, cleaned = extract_tool_calls_from_text(f"before {bare} after")
    assert [c.id for c in calls] == ["c9"]
    assert cleaned == "before\nafter"

    # With a real block present the bare-JSON scan must not double-count.
    both = f'<tool_call>{bare}</tool_call> and {bare}'
    calls, _ = extract_tool_calls_from_text(both)
    assert len(calls) == 1


def test_malformed_and_empty_input_never_raises():
    assert extract_tool_calls_from_text("") == ([], "")
    assert extract_tool_calls_from_text(None) == ([], "")
    calls, cleaned = extract_tool_calls_from_text("<tool_call>{not json}</tool_call>plain")
    assert calls == []
    assert cleaned == "plain"
    # Well-formed JSON that isn't a tool call is ignored, text preserved.
    calls, cleaned = extract_tool_calls_from_text('<tool_call>{"function": 5}</tool_call>hi')
    assert calls == []
    assert cleaned == "hi"


def _invoke(name, **params):
    body = "".join(f'<parameter name="{k}">{v}</parameter>' for k, v in params.items())
    return f'<invoke name="{name}">{body}</invoke>\n'


def test_native_invoke_markup_is_a_fallback_with_typed_arguments():
    """Claude through a subscription CLI sometimes answers in its native call markup instead of
    the <tool_call> contract; unparsed, the turn read as a final answer and a kanban worker exited
    without its terminal call."""
    text = ("Reading it.\n<function_calls>\n"
            + _invoke("write_file", path="/tmp/a.json", content='{"a": 1}')
            + _invoke("search_files", pattern="x", limit=40, regex="true", paths='["a", "b"]')
            + "</function_calls>")
    calls, cleaned = extract_tool_calls_from_text(text)
    assert [c.function.name for c in calls] == ["write_file", "search_files"]
    # Free-text parameters stay strings even when they look like JSON (a written .json file).
    assert json.loads(calls[0].function.arguments) == {"path": "/tmp/a.json", "content": '{"a": 1}'}
    assert json.loads(calls[1].function.arguments) == {"pattern": "x", "limit": 40, "regex": True, "paths": ["a", "b"]}
    # The markup carries no id: each call gets a fresh one, never a per-response ordinal that
    # repeats every turn and binds later results to the first turn's call.
    assert len({c.id for c in calls}) == 2 and all(c.id.startswith("invoke_") for c in calls)
    assert cleaned == "Reading it."


def test_only_the_first_invoke_turn_runs_and_the_invented_rest_is_dropped():
    """Past its first block the model keeps writing as if the calls had returned: an invented
    result, a check that "the tool returned nothing", a verdict built on it. None of that runs."""
    text = ("<function_calls>" + _invoke("terminal", command="ls") + _invoke("read_file", path="a")
            + "</function_calls>\n<function_calls>" + _invoke("terminal", command="echo hi")
            + "</function_calls>\nThe tools return nothing.\n"
            + "<function_calls>" + _invoke("kanban_block", reason="tools broken") + "</function_calls>")
    calls, cleaned = extract_tool_calls_from_text(text)
    assert [c.function.name for c in calls] == ["terminal", "read_file"]
    assert cleaned == ""


def test_a_card_verdict_batched_with_other_calls_waits_for_their_results():
    """A verdict (complete/block/request_review/request_changes) written in the same turn as other
    calls was decided before their results existed: the calls before it run, the verdict waits."""
    batched = (_invoke("terminal", command="./check.sh") + _invoke("kanban_comment", body="done")
               + _invoke("kanban_block", reason="tools return nothing"))
    calls, _ = extract_tool_calls_from_text(batched)
    assert [c.function.name for c in calls] == ["terminal", "kanban_comment"]
    # A verdict alone in its turn is the decision itself and goes through.
    calls, _ = extract_tool_calls_from_text(_invoke("kanban_complete", summary="all AC pass"))
    assert [c.function.name for c in calls] == ["kanban_complete"]
    # The <tool_call> contract follows the same rule.
    blocks = "".join(
        f'<tool_call>{{"id": "c{i}", "type": "function", "function": {{"name": "{n}", "arguments": "{{}}"}}}}</tool_call>'
        for i, n in enumerate(["write_file", "kanban_request_review"]))
    calls, _ = extract_tool_calls_from_text(blocks)
    assert [c.function.name for c in calls] == ["write_file"]


# ── streaming shape ──────────────────────────────────────────────────────────


def _completion(**extras):
    message = SimpleNamespace(
        content="hello",
        tool_calls=[
            SimpleNamespace(
                id="c1", type="function",
                function=SimpleNamespace(name="memory", arguments="{}"),
            )
        ],
        reasoning=None,
        reasoning_content=None,
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason="tool_calls")],
        usage=SimpleNamespace(total_tokens=3),
        model="acp",
        **extras,
    )


def test_stream_chunks_carry_the_delta_then_the_usage():
    chunks = completion_to_stream_chunks(_completion())
    assert len(chunks) == 2
    delta = chunks[0].choices[0].delta
    assert delta.content == "hello"
    assert delta.tool_calls[0].function.name == "memory"
    assert delta.tool_calls[0].index == 0
    assert chunks[0].choices[0].finish_reason == "tool_calls"
    # Usage arrives on its own trailing chunk, as OpenAI does it.
    assert chunks[0].usage is None
    assert chunks[1].usage.total_tokens == 3
    assert chunks[1].choices == []


def test_response_level_extras_survive_the_stream_conversion():
    """Hermes reads provider extras off the returned object; a plain list would
    drop them and silently disable the projection on stream=True."""
    chunks = completion_to_stream_chunks(
        _completion(hermes_projected_messages=[{"role": "tool", "content": "x"}])
    )
    assert isinstance(chunks, StreamChunks)
    assert isinstance(chunks, list)
    assert chunks.hermes_projected_messages == [{"role": "tool", "content": "x"}]


def test_a_text_only_completion_streams_without_tool_call_deltas():
    completion = _completion()
    completion.choices[0].message.tool_calls = []
    completion.choices[0].finish_reason = "stop"
    chunks = completion_to_stream_chunks(completion)
    assert chunks[0].choices[0].delta.tool_calls is None


# ── the in-tree consumer still speaks the same wire ──────────────────────────


def test_copilot_prompt_still_carries_the_contract_and_the_tools():
    """copilot-acp lost its private copy of the bridge; its prompt must not
    change shape."""
    from agent.acp_client import _format_messages_as_prompt

    prompt = _format_messages_as_prompt(
        [{"role": "user", "content": "hi"}], model="gpt-5", tools=_TOOLS,
    )
    assert "<tool_call>{...}</tool_call>" in prompt
    assert '"name": "memory"' in prompt
    assert '"name": "read_file"' in prompt  # copilot forwards everything
    assert "hi" in prompt


def test_a_call_named_by_its_own_tag_runs_for_offered_tools_only():
    """Live, Claude answered ``<browser_exec><code>…</code><timeout_s>400</timeout_s></browser_exec>``;
    unparsed, the raw markup went to Telegram as the final answer and the task stopped there."""
    code = 'print(json.dumps({"a": 1}))'
    text = f"<browser_exec><code>{code}</code><timeout_s>400</timeout_s></browser_exec>\nInvented result"
    calls, cleaned = extract_tool_calls_from_text(text, {"browser_exec", "terminal"})
    assert [c.function.name for c in calls] == ["browser_exec"]
    assert json.loads(calls[0].function.arguments) == {"code": code, "timeout_s": 400}
    assert cleaned == ""
    # Without that tool on offer the same text is an answer, kept whole.
    assert extract_tool_calls_from_text(text, {"terminal"}) == ([], text.strip())


def test_a_call_named_in_its_own_element_runs_with_typed_arguments():
    """Live (29.11), four ``<invoke_name>terminal</invoke_name><parameter …></invoke_name>`` calls went to
    Telegram as the final answer and the task stopped there."""
    text = ('<invoke_name>terminal</invoke_name>\n<parameter name="command">ls -la</parameter>\n'
            '<parameter name="timeout">60</parameter>\n</invoke_name>\n\nInvented: nothing found.')
    calls, cleaned = extract_tool_calls_from_text(text, {"terminal"})
    assert [(c.function.name, json.loads(c.function.arguments)) for c in calls] == [
        ("terminal", {"command": "ls -la", "timeout": 60})]
    assert cleaned == ""


def test_any_wrapper_around_native_arguments_runs_after_an_offered_name():
    text = ('Checking.\n<call tool="terminal">\n<parameter name="command">ls</parameter>\n</call>\n'
            '<call tool="terminal"><parameter name="command">rm -rf x</parameter></call>')
    calls, cleaned = extract_tool_calls_from_text(text, {"terminal", "read_file"})
    assert [(c.function.name, json.loads(c.function.arguments)) for c in calls] == [("terminal", {"command": "ls"})]
    assert cleaned == "Checking."
    # No offered name before the arguments: an answer that quotes markup stays an answer.
    quoted = 'Use <parameter name="command">ls</parameter> in the call.'
    assert extract_tool_calls_from_text(quoted, {"read_file"}) == ([], quoted)
