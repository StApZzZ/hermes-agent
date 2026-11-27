"""Offline executable fixture for official CLI wire formats; never calls a model."""

import base64
import json
import os
from pathlib import Path
import sys
import threading

engine, mode = sys.argv[1:3]
prompt = sys.stdin.read()
capture = Path(os.environ["CLI_FIXTURE_CAPTURE"])
argv = sys.argv[3:]
stream_json = "--input-format" in argv and argv[argv.index("--input-format") + 1] == "stream-json"
images = [base64.b64encode(Path(arg.split("=", 1)[1]).read_bytes()).decode() for arg in argv if arg.startswith("--image=")]
if stream_json:
    content = json.loads(prompt)["message"]["content"]
    prompt = "".join(block["text"] for block in content if block["type"] == "text")
    images = [block["source"]["data"] for block in content if block["type"] == "image"]
system = (Path(argv[argv.index("--system-prompt-file") + 1]).read_text(encoding="utf-8")
          if "--system-prompt-file" in argv else None)
capture.write_text(json.dumps({"argv":argv, "prompt":prompt, "system":system, "cwd":os.getcwd(), "images":images,
                               "env":{key:os.environ.get(key) for key in (
                                   "OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "NO_BROWSER")}}))
if mode == "timeout":
    threading.Event().wait()
if mode == "exit":
    print("secret-device-code-must-not-escape", file=sys.stderr)
    sys.exit(19)
if mode == "malformed":
    print("unexpected shell banner")
    sys.exit(0)
if mode == "failed":
    print("secret-device-code-must-not-escape", file=sys.stderr)
    print(json.dumps({"type":"turn.failed", "error":{"message":"You've hit your usage limit."}}) if engine=="codex" else
          json.dumps({"type":"result", "is_error":True, "result":"You've hit your usage limit."}) if engine=="claude" else
          json.dumps({"error":{"type":"Error", "message":"You've hit your usage limit."}}))
    # Real CLIs exit non-zero on a failed turn and still print the structured error.
    sys.exit(1)


def tool_call(call_id, command):
    return '<tool_call>' + json.dumps({"id":call_id,"type":"function",
        "function":{"name":"terminal","arguments":json.dumps({"command":command})}}) + '</tool_call>'


# What the model wrote after its calls when it did not stop: invented results, then more calls.
RUNAWAY_TAIL = '\n\n<tool_result>(empty)</tool_result>\nEven echo returned nothing.\n' + tool_call("again", "echo hi")
RESULTS = {
    "tool": tool_call("fixture_call", "pwd"),
    "runaway": tool_call("fixture_call", "pwd"),
    "parallel": tool_call("first", "pwd") + "\n" + tool_call("second", "date"),
    # A degenerate answer: the same call over and over until the output cap.
    "repeat": '<invoke name="terminal"><parameter name="command">pwd</parameter></invoke>\n' * 40,
    "named": "<terminal><command>pwd</command></terminal>",  # the tool's own name as the tag
    "max_tokens": "A long answer cut by the output cap",
}
result = RESULTS.get(mode, "Привет from " + engine)
written = result + (RUNAWAY_TAIL if mode in ("runaway", "parallel") else "")


def stream_event(event):
    print(json.dumps({"type":"stream_event", "event":event}), flush=True)


if engine == "codex":
    print(json.dumps({"type":"item.completed", "item":{"type":"agent_message", "text":written}}))
    print(json.dumps({"type":"turn.completed", "usage":{"input_tokens":12,"output_tokens":3,"cached_input_tokens":4}}))
elif engine == "claude":
    print(json.dumps({"type":"system", "subtype":"init"}), flush=True)
    stream_event({"type":"message_start", "message":{"usage":{"input_tokens":12,"output_tokens":1}}})
    stream_event({"type":"content_block_start", "index":0, "content_block":{"type":"text","text":""}})
    for i in range(0, len(written), 7):  # small chunks split tags the way real deltas do
        stream_event({"type":"content_block_delta", "index":0, "delta":{"type":"text_delta","text":written[i:i + 7]}})
    if mode == "max_tokens":
        stream_event({"type":"message_delta", "delta":{"stop_reason":"max_tokens"}, "usage":{"output_tokens":128000}})
    if mode in ("runaway", "parallel", "max_tokens", "repeat"):
        threading.Event().wait()  # the real CLI writes on for minutes, or resumes the cut message
    stream_event({"type":"message_delta", "delta":{"stop_reason":"end_turn"}, "usage":{"output_tokens":3}})
    print(json.dumps({"type":"result", "subtype":"success", "is_error":False, "result":written,
                      "usage":{"input_tokens":12,"output_tokens":3}}))
else:
    print(json.dumps({"response":written,
                      "usage":{"input_tokens":12,"output_tokens":3}}))
