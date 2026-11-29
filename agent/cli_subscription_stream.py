"""Claude Code's streamed answer, read only until Hermes has its next step.

Hermes runs Claude Code with its native tools off, so nothing stops generation at a Hermes tool call:
the model sometimes writes on as if the call had returned, "sees" an empty result, retries with other
calls, and keeps going until its output cap, after which Claude Code resumes the truncated message by
itself. Live on Telegram, such calls took 13-15 minutes (~128k output tokens each) and their final text
claimed that every tool, even ``echo``, returned nothing. Reading the stream lets Hermes end the CLI as
soon as the first batch of calls is complete, and when the first message runs out of output tokens.
"""

from __future__ import annotations

import functools
import json
import queue
import re
import subprocess
import threading
import time

from agent.acp_openai_bridge import INVOKE_BLOCK_RE, INVOKE_NAME_BLOCK_RE, TOOL_CALL_BLOCK_RE, named_tag_block_re

_CALL_BLOCK = f"{TOOL_CALL_BLOCK_RE.pattern}|{INVOKE_BLOCK_RE.pattern}|{INVOKE_NAME_BLOCK_RE.pattern}"
# Native markup closes its batch explicitly; whatever follows was written without the results.
_BATCH_CLOSE_RE = re.compile(r"\s*</(?:\w+:)?function_calls>")
_CALL_OPEN = r"<(?:\w+:)?(?:tool_call|invoke_name|invoke|function_calls)\b"
_LONGEST_OPENER = len("</function_calls>")
# Live (27.11), with no stop after its calls the model wrote their results itself as more calls
# (``<invoke name="tool_result">…``) and went on with calls built on them; another answer repeated one
# browser_exec call 180 times until its 128k output cap (14 minutes). Either one ends the batch.
_INVENTED_RESULT_RE = re.compile(r'<(?:\w+:)?invoke name="(?:tool|function)_results?"')


@functools.lru_cache(maxsize=16)
def _batch_patterns(tool_names: frozenset[str]) -> tuple[re.Pattern[str], re.Pattern[str], re.Pattern[str], int]:
    """``(call block, one batch step, call opener, longest opener)`` for the offered tool names."""
    block, opener, longest = _CALL_BLOCK, _CALL_OPEN, _LONGEST_OPENER
    if (named := named_tag_block_re(tool_names)) is not None:
        block = f"{block}|{named.pattern}"
        opener += "|<(?:" + "|".join(re.escape(name) for name in tool_names) + ")>"
        longest = max(longest, max(map(len, tool_names)) + 2)
    # Inside one batch: whitespace, further call blocks, and the opening wrapper of native markup.
    step = rf"\s*(?:{block}|<(?:\w+:)?function_calls>)"
    return re.compile(block, re.DOTALL), re.compile(step, re.DOTALL), re.compile(opener), longest


def tool_batch_end(text: str, tool_names: frozenset[str] = frozenset()) -> int | None:
    """End offset of the first complete batch of tool calls once text that is not another call follows
    it (or an explicit ``</function_calls>`` closes it, or the model repeats a call or writes a result);
    None while the batch may still grow."""
    block_re, step_re, open_re, longest = _batch_patterns(frozenset(tool_names))
    first = block_re.search(text)
    if first is None:
        return None
    end, seen = first.end(), {first.group(0)}
    while (step := step_re.match(text, end)) is not None:
        written = step.group(0).strip()
        if written in seen or _INVENTED_RESULT_RE.match(written):
            return end
        seen.add(written)
        end = step.end()
    if (close := _BATCH_CLOSE_RE.match(text, end)) is not None:
        return close.end()
    tail = text[end:].lstrip()
    if not tail or open_re.match(tail):
        return None
    if tail.startswith("<") and ">" not in tail and len(tail) < longest:
        return None  # a tag still being written may open the next call
    return end


def _event(line: str) -> dict:
    try:
        row = json.loads(line)
    except ValueError:
        return {}
    event = row.get("event") if isinstance(row, dict) and row.get("type") == "stream_event" else None
    return event if isinstance(event, dict) else {}


def _pump(stream, sink: queue.Queue | None) -> None:
    try:
        for line in stream:
            if sink is not None:
                sink.put(line)
    except (OSError, ValueError):
        pass  # the pipe was closed under us when the process was ended early
    if sink is not None:
        sink.put(None)


def read_claude_stream(proc: subprocess.Popen, prompt: str, timeout: float,
                       tool_names: frozenset[str] = frozenset()) -> tuple[str, str | None, dict | None]:
    """``(stdout read, early text, usage)``. ``early text`` is the answer up to the end of its first
    complete tool-call batch, or the whole first message when it hit ``max_tokens``; it is None when the
    CLI finished by itself, and the caller then decodes the CLI's own result record from stdout.
    Raises ``subprocess.TimeoutExpired`` past ``timeout`` seconds."""
    lines: queue.Queue = queue.Queue()
    for stream, sink in ((proc.stdout, lines), (proc.stderr, None)):
        threading.Thread(  # health: allow HX012 -- pipe drainer, reads no profile-scoped state
            target=_pump, args=(stream, sink), daemon=True).start()
    try:
        proc.stdin.write(prompt)
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass  # the CLI exited before reading its input; its exit status says why
    deadline = time.monotonic() + timeout
    out: list[str] = []
    text, usage = "", None
    while True:
        try:
            line = lines.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            raise subprocess.TimeoutExpired(proc.args, timeout) from None
        if line is None:
            break
        out.append(line)
        event = _event(line)
        kind = event.get("type")
        if kind == "message_start":
            # A safeguard model switch starts a fresh message; only the current one is the answer.
            text, usage = "", dict((event.get("message") or {}).get("usage") or {})
        elif kind == "content_block_delta" and (event.get("delta") or {}).get("type") == "text_delta":
            text += event["delta"].get("text") or ""
            if (cut := tool_batch_end(text, tool_names)) is not None:
                return "".join(out), text[:cut], usage
        elif kind == "message_delta":
            usage = {**(usage or {}), **(event.get("usage") or {})}
            if (event.get("delta") or {}).get("stop_reason") == "max_tokens":
                return "".join(out), text, usage
    proc.wait(timeout=max(0.1, deadline - time.monotonic()))
    return "".join(out), None, usage
