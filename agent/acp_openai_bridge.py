"""OpenAI-shape bridge shared by Hermes' ACP clients.

ACP has no OpenAI-style ``tools``/``tool_calls`` channel, so Hermes' tool schemas travel INTO the
prompt as text (:func:`render_tool_bridge_sections`) and calls are parsed back OUT of the response
text (:func:`extract_tool_calls_from_text`). Clients differ only in WHICH tools they forward
(``allowlist``): a CLI with no tools of its own forwards everything; an autonomous agent with its own
read/edit/execute tools forwards only Hermes' agent-level tools, since re-offering overlapping ones
makes Hermes redo finished work.
"""

from __future__ import annotations

import functools
import json
import re
import uuid
from types import SimpleNamespace
from typing import Any, Iterable

from openai.types.chat.chat_completion_message_tool_call import ChatCompletionMessageToolCall, Function

TOOL_CALL_BLOCK_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)
TOOL_CALL_JSON_RE = re.compile(
    r"\{\s*\"id\"\s*:\s*\"[^\"]+\"\s*,\s*\"type\"\s*:\s*\"function\"\s*,\s*\"function\"\s*:\s*\{.*?\}\s*\}", re.DOTALL
)
# Claude through the subscription CLI sometimes answers in its native call markup instead of the
# <tool_call> contract (long sessions, fallback models): unparsed, the turn read as a final answer
# and the kanban worker exited without its terminal call.
INVOKE_BLOCK_RE = re.compile(r'<(?:\w+:)?invoke name="([^"]+)">(.*?)</(?:\w+:)?invoke>', re.DOTALL)
INVOKE_PARAM_RE = re.compile(r'<(?:\w+:)?parameter name="([^"]+)">(.*?)</(?:\w+:)?parameter>', re.DOTALL)
# Only whitespace between calls of one turn: a closing </function_calls> ends the turn, and any block
# after it was written while the model waited for results it could not get (it then "saw" them empty).
INVOKE_GAP_RE = re.compile(r"\s*")
# A third shape seen live (Claude via claude-cli, after a context compaction): the tool's own name as the
# tag, one child tag per argument — ``<browser_exec><code>…</code></browser_exec>``. Unparsed, the raw
# markup went to Telegram as the final answer and the task stopped there. Only the names of the tools
# actually offered count, so ordinary XML in an answer is never taken for a call.
NAMED_TAG_PARAM_RE = re.compile(r"<(\w+)>(.*?)</\1>", re.DOTALL)
# A fourth shape seen live (29.11, claude-cli): the name in its own element, the arguments after it and
# a closing tag for the whole call — ``<invoke_name>terminal</invoke_name><parameter name="command">…
# </parameter></invoke_name>``. Neither the parser nor the early stop knew it: the CLI wrote on to its
# 128k output cap (17 minutes) and four raw calls went to Telegram as the answer.
INVOKE_NAME_BLOCK_RE = re.compile(
    r'<(?:\w+:)?invoke_name>\s*([\w.-]+)\s*</(?:\w+:)?invoke_name>'
    r'((?:\s*<(?:\w+:)?parameter name="[^"]+">.*?</(?:\w+:)?parameter>)*)\s*</(?:\w+:)?invoke(?:_name)?>',
    re.DOTALL,
)
# Last resort for any other wrapper around native ``<parameter name=…>`` arguments: a run of them shortly
# after an offered tool's name. Four such variants reached the user as the final answer in one week.
PARAM_RUN_RE = re.compile(r'(?:\s*<(?:\w+:)?parameter name="[^"]+">.*?</(?:\w+:)?parameter>)+', re.DOTALL)
_PARAM_RUN_NAME_WINDOW = 200
# Free-text parameters stay strings even when they look like JSON (a written .json file's content).
INVOKE_TEXT_PARAMS = frozenset({"content", "old_string", "new_string", "text", "body", "command", "patch", "code", "query"})

TOOL_CALL_CONTRACT = (
    "Available tools (OpenAI function schema). "
    "When using a tool, emit ONLY <tool_call>{...}</tool_call> with one JSON object "
    "containing id/type/function{name,arguments}. arguments must be a JSON string."
)

__all__ = [
    "TOOL_CALL_BLOCK_RE",
    "TOOL_CALL_CONTRACT",
    "TOOL_CALL_JSON_RE",
    "StreamChunks",
    "build_openai_tool_call",
    "completion_to_stream_chunks",
    "extract_tool_calls_from_text",
    "named_tag_block_re",
    "render_tool_bridge_sections",
    "tool_specs_from_openai_tools",
]


class StreamChunks(list):
    """Chunk list that also carries response-level attributes (e.g. ``hermes_projected_messages``)
    Hermes reads off the ``create`` result; a plain list would drop them on the stream path."""


def completion_to_stream_chunks(completion: SimpleNamespace) -> StreamChunks:
    """Re-shape a one-shot ACP response as OpenAI stream chunks (data chunk + usage chunk); response-level
    attributes other than choices/usage/model are copied onto the result."""
    choice = completion.choices[0]
    message = choice.message
    tool_call_deltas = None
    if message.tool_calls:
        tool_call_deltas = [
            SimpleNamespace(
                index=index, id=getattr(tool_call, "id", None), type=getattr(tool_call, "type", "function"),
                function=SimpleNamespace(name=getattr(tool_call.function, "name", None),
                                         arguments=getattr(tool_call.function, "arguments", None)),
            )
            for index, tool_call in enumerate(message.tool_calls)
        ]
    delta = SimpleNamespace(
        role="assistant", content=message.content or None, tool_calls=tool_call_deltas,
        reasoning_content=getattr(message, "reasoning_content", None), reasoning=getattr(message, "reasoning", None),
    )
    data_chunk = SimpleNamespace(
        choices=[SimpleNamespace(index=0, delta=delta, finish_reason=choice.finish_reason)],
        model=completion.model, usage=None,
    )
    usage_chunk = SimpleNamespace(choices=[], model=completion.model, usage=completion.usage)
    chunks = StreamChunks([data_chunk, usage_chunk])
    for key, value in vars(completion).items():
        if key not in ("choices", "usage", "model"):
            setattr(chunks, key, value)
    return chunks


def build_openai_tool_call(*, call_id: str, name: str, arguments: str) -> ChatCompletionMessageToolCall:
    """Build an OpenAI-compatible tool-call object for downstream handling."""
    return ChatCompletionMessageToolCall(
        id=call_id, call_id=call_id, response_item_id=None, type="function",
        function=Function(name=name, arguments=arguments),
    )


def _named_function(container: Any) -> tuple[dict[str, Any], str] | None:
    """``(fn, stripped name)`` from ``container["function"]`` when it is a dict with a non-blank name, else None."""
    fn = container.get("function") if isinstance(container, dict) else None
    name = fn.get("name") if isinstance(fn, dict) else None
    return (fn, name.strip()) if isinstance(name, str) and name.strip() else None


def tool_specs_from_openai_tools(
    tools: list[dict[str, Any]] | None, *, allowlist: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Flatten OpenAI ``tools`` into ``{name, description, parameters}`` specs; malformed entries are skipped."""
    allowed = {str(n).strip() for n in allowlist} if allowlist is not None else None
    specs: list[dict[str, Any]] = []
    for t in tools or []:
        named = _named_function(t)
        if named is None or (allowed is not None and named[1] not in allowed):
            continue
        fn, name = named
        specs.append({"name": name, "description": fn.get("description", ""), "parameters": fn.get("parameters", {})})
    return specs


def render_tool_bridge_sections(
    tools: list[dict[str, Any]] | None, tool_choice: Any = None, *, allowlist: Iterable[str] | None = None,
) -> list[str]:
    """Prompt sections carrying the forwarded tool schemas + choice hint (empty list when neither applies)."""
    specs = tool_specs_from_openai_tools(tools, allowlist=allowlist)
    sections: list[str] = []
    if specs:
        sections.append(TOOL_CALL_CONTRACT + "\n" + json.dumps(specs, ensure_ascii=False))
    if tool_choice is not None:
        sections.append(f"Tool choice hint: {json.dumps(tool_choice, ensure_ascii=False)}")
    return sections


def _parse_tool_call(raw_json: str, ordinal: int) -> ChatCompletionMessageToolCall | None:
    """One ``<tool_call>`` JSON body → tool call, or None when malformed. Missing id → ``acp_call_<ordinal>``."""
    try:
        obj = json.loads(raw_json)
    except Exception:
        return None
    named = _named_function(obj)
    if named is None:
        return None
    fn, fn_name = named
    fn_args = fn.get("arguments", "{}")
    if not isinstance(fn_args, str):
        fn_args = json.dumps(fn_args, ensure_ascii=False)
    call_id = obj.get("id")
    if not isinstance(call_id, str) or not call_id.strip():
        call_id = f"acp_call_{ordinal}"
    return build_openai_tool_call(call_id=call_id, name=fn_name, arguments=fn_args)


KANBAN_VERDICT_TOOLS = frozenset({"kanban_block", "kanban_complete", "kanban_request_review", "kanban_request_changes"})


def _drop_premature_verdict(calls: list[ChatCompletionMessageToolCall]) -> list[ChatCompletionMessageToolCall]:
    """A card verdict written in the same turn as other calls was decided before their results existed
    (the CLI model writes on without stopping and reads the silence as "tools return nothing", then
    blocks the card). Run the calls before it; the next turn decides on the real results."""
    for i, call in enumerate(calls):
        if i and call.function.name in KANBAN_VERDICT_TOOLS:
            return calls[:i]
    return calls


@functools.lru_cache(maxsize=16)
def named_tag_block_re(tool_names: frozenset[str]) -> re.Pattern[str] | None:
    """``<name>…</name>`` for the offered tool names (group ``tag`` = name, ``body`` = argument tags)."""
    if not tool_names:
        return None
    alternatives = "|".join(re.escape(name) for name in sorted(tool_names, key=len, reverse=True))
    return re.compile(rf"<(?P<tag>{alternatives})>(?P<body>.*?)</(?P=tag)>", re.DOTALL)


def _typed_arg(name: str, raw: str) -> Any:
    if name in INVOKE_TEXT_PARAMS:
        return raw
    stripped = raw.strip()
    if stripped[:1] in ("[", "{"):
        try:
            return json.loads(raw)
        except ValueError:
            return raw
    if re.fullmatch(r"-?\d+", stripped):
        return int(stripped)
    if stripped in ("true", "false"):
        return stripped == "true"
    return raw


def _first_markup_run(text: str, block_re: re.Pattern[str], param_re: re.Pattern[str]
                      ) -> tuple[list[ChatCompletionMessageToolCall], str] | None:
    """Calls from the first run of ``block_re`` blocks separated only by whitespace (group 1 = tool name,
    group 2 = argument tags matched by ``param_re``), plus the text before them; None when there is none.

    Only that run is taken: past it the model has kept writing as if the calls had returned — invented
    or "empty" results and follow-up calls built on them — so the rest of the text is dropped, never run."""
    first = block_re.search(text)
    if first is None:
        return None
    calls: list[ChatCompletionMessageToolCall] = []
    pos = first.start()
    while (m := block_re.match(text, pos)) is not None:
        args = {p.group(1): _typed_arg(p.group(1), p.group(2)) for p in param_re.finditer(m.group(2))}
        # Unique per call: the markup carries no id, and a per-response ordinal repeats every turn, so
        # the transcript bound later results to the first turn's call and the model saw them empty.
        calls.append(build_openai_tool_call(call_id=f"invoke_{uuid.uuid4().hex[:16]}", name=m.group(1),
                                            arguments=json.dumps(args, ensure_ascii=False)))
        pos = INVOKE_GAP_RE.match(text, m.end()).end()
    prefix = re.sub(r"</?(?:\w+:)?function_calls>", "", text[:first.start()]).strip()
    return calls, prefix


def _extract_invoke_calls(text: str) -> tuple[list[ChatCompletionMessageToolCall], str] | None:
    """Native ``<invoke name=…>`` or ``<invoke_name>…`` markup → tool calls, or None when there is none."""
    return (_first_markup_run(text, INVOKE_BLOCK_RE, INVOKE_PARAM_RE)
            or _first_markup_run(text, INVOKE_NAME_BLOCK_RE, INVOKE_PARAM_RE))


def _extract_param_run_call(text: str, tool_names: frozenset[str]) -> tuple[list[ChatCompletionMessageToolCall], str] | None:
    """One call from the first ``<parameter name=…>`` run that an offered tool's name shortly precedes,
    whatever wraps them; None when there is none. Calls after it are dropped, as in every other shape."""
    if not tool_names:
        return None
    names = "|".join(re.escape(name) for name in sorted(tool_names, key=len, reverse=True))
    name_re = re.compile(rf"(?<![\w.-])({names})(?![\w.-])")
    for run in PARAM_RUN_RE.finditer(text):
        window_start = max(0, run.start() - _PARAM_RUN_NAME_WINDOW)
        found = list(name_re.finditer(text, window_start, run.start()))
        if not found:
            continue
        name = found[-1]
        args = {p.group(1): _typed_arg(p.group(1), p.group(2)) for p in INVOKE_PARAM_RE.finditer(run.group(0))}
        call = build_openai_tool_call(call_id=f"invoke_{uuid.uuid4().hex[:16]}", name=name.group(1),
                                      arguments=json.dumps(args, ensure_ascii=False))
        tag_start = text.rfind("<", window_start, name.start())
        prefix = text[:tag_start if tag_start >= 0 else name.start()]
        return [call], re.sub(r"</?(?:\w+:)?function_calls>", "", prefix).strip()
    return None


def extract_tool_calls_from_text(
    text: str, tool_names: Iterable[str] = (),
) -> tuple[list[ChatCompletionMessageToolCall], str]:
    """Pull ``<tool_call>`` blocks out of an ACP response → ``(tool_calls, cleaned_text)`` with the consumed blocks
    removed so the assistant message doesn't show raw JSON. Bare-JSON fallback runs only when no XML block parsed;
    native ``<invoke>`` markup, then ``<tool_name>`` tags for the offered ``tool_names``, then a ``<parameter>``
    run after an offered name, only when neither did."""
    if not isinstance(text, str) or not text.strip():
        return [], ""
    extracted: list[ChatCompletionMessageToolCall] = []
    consumed_spans: list[tuple[int, int]] = []
    for pattern, group in ((TOOL_CALL_BLOCK_RE, 1), (TOOL_CALL_JSON_RE, 0)):
        for m in pattern.finditer(text):
            call = _parse_tool_call(m.group(group), len(extracted) + 1)
            if call is not None:
                extracted.append(call)
            consumed_spans.append((m.start(), m.end()))
        if extracted:
            break
    if not extracted:
        offered = frozenset(tool_names)
        invoked = _extract_invoke_calls(text)
        if invoked is None and (named_re := named_tag_block_re(offered)) is not None:
            invoked = _first_markup_run(text, named_re, NAMED_TAG_PARAM_RE)
        if invoked is None:
            invoked = _extract_param_run_call(text, offered)
        if invoked is not None:
            return _drop_premature_verdict(invoked[0]), invoked[1]
    extracted = _drop_premature_verdict(extracted)
    if not consumed_spans:
        return extracted, text.strip()

    consumed_spans.sort()
    merged: list[tuple[int, int]] = []
    for start, end in consumed_spans:
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
    parts: list[str] = []
    cursor = 0
    for start, end in merged:
        if cursor < start:
            parts.append(text[cursor:start])
        cursor = max(cursor, end)
    if cursor < len(text):
        parts.append(text[cursor:])
    cleaned = "\n".join(p.strip() for p in parts if p and p.strip()).strip()
    return extracted, cleaned
