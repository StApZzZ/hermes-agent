"""Claude Code's streamed answer, read only until Hermes has its next step.

Hermes runs Claude Code with its native tools off, so nothing stops generation at a Hermes tool call:
the model sometimes writes on as if the call had returned, "sees" an empty result, retries with other
calls, and keeps going until its output cap, after which Claude Code resumes the truncated message by
itself. Live on Telegram, such calls took 13-15 minutes (~128k output tokens each) and their final text
claimed that every tool, even ``echo``, returned nothing. Reading the stream lets Hermes end the CLI as
soon as the first batch of calls is complete, and when the first message runs out of output tokens.
"""

from __future__ import annotations

import json
import queue
import re
import subprocess
import threading
import time

from agent.acp_openai_bridge import INVOKE_BLOCK_RE, TOOL_CALL_BLOCK_RE

_CALL_BLOCK_RE = re.compile(f"{TOOL_CALL_BLOCK_RE.pattern}|{INVOKE_BLOCK_RE.pattern}", re.DOTALL)
# Inside one batch: whitespace, further call blocks, and the opening wrapper of native markup.
_BATCH_STEP_RE = re.compile(rf"\s*(?:{_CALL_BLOCK_RE.pattern}|<(?:\w+:)?function_calls>)", re.DOTALL)
# Native markup closes its batch explicitly; whatever follows was written without the results.
_BATCH_CLOSE_RE = re.compile(r"\s*</(?:\w+:)?function_calls>")
_CALL_OPEN_RE = re.compile(r"<(?:\w+:)?(?:tool_call|invoke|function_calls)\b")
_LONGEST_OPENER = len("</function_calls>")


def tool_batch_end(text: str) -> int | None:
    """End offset of the first complete batch of tool calls once text that is not another call follows
    it (or an explicit ``</function_calls>`` closes it); None while the batch may still grow."""
    first = _CALL_BLOCK_RE.search(text)
    if first is None:
        return None
    end = first.end()
    while (step := _BATCH_STEP_RE.match(text, end)) is not None:
        end = step.end()
    if (close := _BATCH_CLOSE_RE.match(text, end)) is not None:
        return close.end()
    tail = text[end:].lstrip()
    if not tail or _CALL_OPEN_RE.match(tail):
        return None
    if tail.startswith("<") and ">" not in tail and len(tail) < _LONGEST_OPENER:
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


def read_claude_stream(proc: subprocess.Popen, prompt: str, timeout: float) -> tuple[str, str | None, dict | None]:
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
            if (cut := tool_batch_end(text)) is not None:
                return "".join(out), text[:cut], usage
        elif kind == "message_delta":
            usage = {**(usage or {}), **(event.get("usage") or {})}
            if (event.get("delta") or {}).get("stop_reason") == "max_tokens":
                return "".join(out), text, usage
    proc.wait(timeout=max(0.1, deadline - time.monotonic()))
    return "".join(out), None, usage
