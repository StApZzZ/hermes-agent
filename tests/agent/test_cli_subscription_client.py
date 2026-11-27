"""Real child-process contracts for CLI completions; no accounts or network."""

import base64
import json
from pathlib import Path
import sys

import pytest

from agent.cli_subscription_client import SubscriptionCLIClient, request_parts, request_prompt


@pytest.fixture
def client_factory(tmp_path, monkeypatch):
    from agent.cli_subscription_process import API_ENV_KEYS

    capture = tmp_path / "capture.json"
    env = {"PATH":str(Path(sys.executable).parent), "HOME":str(tmp_path), "CLI_FIXTURE_CAPTURE":str(capture)}
    env.update({key:"must-not-reach-cli" for key in API_ENV_KEYS})
    # Keep native OS essentials for child Python on Windows.
    import os
    for key in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP"):
        if key in os.environ:
            env[key] = os.environ[key]
    monkeypatch.setattr("tools.environments.local.hermes_subprocess_env", lambda:dict(env))
    clients = []

    def make(engine, mode="text"):
        client = SubscriptionCLIClient(engine=engine, command=sys.executable,
            args=[str(Path(__file__).parent / "fixtures/subscription_cli.py"), engine, mode], acp_cwd=str(tmp_path))
        clients.append(client)
        return client, capture

    yield make
    for client in clients:
        client.close()


@pytest.mark.parametrize("engine", ["codex", "gemini", "claude"])
def test_real_cli_completion_preserves_unicode_and_removes_api_auth(client_factory, engine):
    client, capture = client_factory(engine)
    result = client.chat.completions.create(model="default", messages=[{"role":"user","content":"Привет & $(touch nope)"}])
    assert result.choices[0].message.content == "Привет from " + engine
    payload = json.loads(capture.read_text())
    assert "Привет & $(touch nope)" in payload["prompt"]
    assert all(payload["env"][key] is None for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"))
    assert payload["env"]["NO_BROWSER"] == "true"
    assert not any("Привет" in arg for arg in payload["argv"])


@pytest.mark.parametrize("engine", ["codex", "gemini", "claude"])
def test_hermes_tool_calls_roundtrip_through_shared_bridge(client_factory, engine):
    client, _ = client_factory(engine, "tool")
    tools = [{"type":"function","function":{"name":"terminal","parameters":{"type":"object"}}}]
    result = client.chat.completions.create(messages=[{"role":"user","content":"pwd"}], tools=tools, stream=True)
    delta = result[0].choices[0].delta
    assert delta.tool_calls[0].id == "fixture_call"
    assert delta.tool_calls[0].function.name == "terminal"
    assert json.loads(delta.tool_calls[0].function.arguments) == {"command":"pwd"}
    assert result[0].choices[0].finish_reason == "tool_calls"


@pytest.mark.parametrize("engine", ["codex", "gemini", "claude"])
@pytest.mark.parametrize("mode", ["exit", "malformed", "failed"])
def test_cli_failures_propagate_without_credentials_in_errors(client_factory, engine, mode):
    client, _ = client_factory(engine, mode)
    with pytest.raises(RuntimeError) as caught:
        client.chat.completions.create(messages=[{"role":"user","content":"test"}])
    assert "secret-device-code" not in str(caught.value)
    if mode == "failed":
        # The CLI's structured error (e.g. a subscription limit) is what the user needs to see.
        assert "usage limit" in str(caught.value)
    assert not client._processes


def test_claude_receives_the_stable_prefix_as_its_system_prompt_file(client_factory):
    client, capture = client_factory("claude")
    client.chat.completions.create(messages=[{"role":"system","content":"Hermes system Ω"}, {"role":"user","content":"task"}])
    payload = json.loads(capture.read_text())
    assert payload["system"].startswith("Hermes system Ω")
    assert "Hermes system Ω" not in payload["prompt"] and '"task"' in payload["prompt"]
    assert not any("Hermes system" in arg for arg in payload["argv"])


@pytest.mark.parametrize("engine", ["codex", "gemini"])
def test_other_clis_receive_the_stable_prefix_first_on_stdin(client_factory, engine):
    client, capture = client_factory(engine)
    client.chat.completions.create(messages=[{"role":"system","content":"Hermes system Ω"}, {"role":"user","content":"task"}])
    payload = json.loads(capture.read_text())
    assert payload["system"] is None
    assert payload["prompt"].startswith("Hermes system Ω") and '"task"' in payload["prompt"]


def test_timeout_reaps_child_and_close_refuses_new_calls(client_factory):
    client, _ = client_factory("codex", "timeout")
    with pytest.raises(TimeoutError):
        client.chat.completions.create(messages=[{"role":"user","content":"test"}], timeout=0.2)
    assert not client._processes
    client.close()
    with pytest.raises(RuntimeError, match="closed"):
        client.chat.completions.create(messages=[])


def test_concurrent_calls_own_their_processes(client_factory):
    client, _ = client_factory("claude")
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(client.chat.completions.create, messages=[{"role":"user","content":str(i)}]) for i in range(2)]
        assert all(job.result().choices[0].message.content == "Привет from claude" for job in jobs)
    assert not client._processes


def test_transcript_prefix_and_tool_results_are_not_rewritten():
    messages=[{"role":"system","content":"stable instructions"}, {"role":"user","content":"task"},
              {"role":"assistant","content":None,"tool_calls":[{"id":"call_1","function":{"name":"terminal","arguments":"{}"}}]}]
    before=request_prompt(messages, None, None, None)
    result={"role":"tool","tool_call_id":"call_1","content":"result"}
    assert request_prompt([*messages,result], None, None, None).startswith(before)
    assert '"tool_calls"' in before and '"call_1"' in before
    system_before, conversation_before = request_parts(messages, None, None, None)
    system_after, conversation_after = request_parts([*messages,result], None, None, None)
    assert system_after == system_before and conversation_after.startswith(conversation_before)


def test_audio_input_is_rejected_explicitly():
    with pytest.raises(ValueError, match="audio"):
        request_prompt([{"role":"user","content":[{"type":"input_audio","input_audio":{"data":"x"}}]}],None,None,None)


_PNG = b"\x89PNG\r\n\x1a\nfixture-pixels"


def _image_message(text="What is in the picture?"):
    url = "data:image/png;base64," + base64.b64encode(_PNG).decode()
    return {"role":"user","content":[{"type":"text","text":text},{"type":"image_url","image_url":{"url":url}}]}


@pytest.mark.parametrize("engine", ["claude", "codex"])
def test_images_reach_the_cli_as_real_image_input(client_factory, engine):
    client, capture = client_factory(engine)
    result = client.chat.completions.create(messages=[{"role":"system","content":"S"}, _image_message()])
    assert result.choices[0].message.content == "Привет from " + engine
    payload = json.loads(capture.read_text())
    assert [base64.b64decode(data) for data in payload["images"]] == [_PNG]
    assert "[attached image #1]" in payload["prompt"] and "What is in the picture?" in payload["prompt"]
    # Pixels go as image input, never inlined into the transcript or the process table.
    assert base64.b64encode(_PNG).decode() not in payload["prompt"]
    assert not any(base64.b64encode(_PNG).decode() in arg for arg in payload["argv"])


def test_text_only_claude_turns_send_plain_text_input(client_factory):
    client, capture = client_factory("claude")
    client.chat.completions.create(messages=[{"role":"user","content":"hi"}])
    assert "--input-format" not in json.loads(capture.read_text())["argv"]


def test_gemini_refuses_images_instead_of_dropping_them(client_factory):
    client, capture = client_factory("gemini")
    with pytest.raises(ValueError, match="claude-cli or codex-cli"):
        client.chat.completions.create(messages=[_image_message()])
    assert not capture.exists()


def test_remote_image_urls_are_refused():
    from agent.cli_subscription_images import detach_images

    with pytest.raises(ValueError, match="inline images"):
        detach_images([{"role":"user","content":[{"type":"image_url","image_url":{"url":"https://example.com/a.png"}}]}])


def test_image_markers_keep_the_cached_prefix_stable():
    from agent.cli_subscription_images import detach_images

    first, _ = detach_images([_image_message()])
    later, images = detach_images([_image_message(), {"role":"assistant","content":"ok"}, _image_message("again")])
    assert request_prompt(later, None, None, None).startswith(request_prompt(first, None, None, None))
    assert len(images) == 2 and "[attached image #2]" in request_prompt(later, None, None, None)


@pytest.mark.parametrize("stream", [False, True])
def test_async_auxiliary_calls_can_await_the_cli_client(client_factory, stream):
    """vision_analyze and other async auxiliary tasks ``await`` create(); the CLI client is blocking."""
    import asyncio

    from agent.auxiliary_client import _to_async_client

    client, _ = client_factory("claude")
    async_client, _model = _to_async_client(client, "default", is_vision=True)

    async def call():
        result = await async_client.chat.completions.create(messages=[_image_message()], stream=stream)
        if stream:
            return [chunk async for chunk in result]
        return result

    result = asyncio.run(call())
    text = ("".join(c.choices[0].delta.content or "" for c in result if c.choices) if stream
            else result.choices[0].message.content)
    assert text == "Привет from claude"
    assert async_client.base_url == "cli://claude"


def test_claude_images_sit_right_after_their_markers():
    """An earlier image keeps its place when the transcript grows: the cached prefix holds."""
    from agent.cli_subscription_images import claude_stream_input, detach_images

    def blocks(messages):
        detached, images = detach_images(messages)
        _system, conversation = request_parts(detached, None, None, None)
        return json.loads(claude_stream_input(conversation, images))["message"]["content"]

    first = blocks([_image_message("one")])
    later = blocks([_image_message("one"), {"role":"assistant","content":"ok"}, _image_message("two")])
    assert [b["type"] for b in later] == ["text", "image", "text", "image", "text"]
    assert later[0]["text"].endswith("[attached image #1]") and later[2]["text"].endswith("[attached image #2]")
    assert later[:2] == first[:2]


def test_claude_switches_models_on_a_safeguard_flag_instead_of_pausing(client_factory):
    """A paused headless run held a Telegram turn for 14.5 minutes before erroring."""
    client, capture = client_factory("claude")
    client.chat.completions.create(messages=[{"role":"user","content":"hi"}])
    argv = json.loads(capture.read_text())["argv"]
    settings = json.loads(argv[argv.index("--settings") + 1])
    assert settings == {"forceLoginMethod": "claudeai", "switchModelsOnFlag": True}


_TERMINAL = [{"type":"function","function":{"name":"terminal","parameters":{"type":"object"}}}]


@pytest.mark.parametrize(("mode", "expected"), [("runaway", ["fixture_call"]), ("parallel", ["first", "second"])])
def test_claude_stops_at_its_first_tool_call_batch_instead_of_writing_on(client_factory, mode, expected):
    """Live, Claude kept writing past its call, invented empty results and ran 13-15 minutes to its
    output cap; the fixture CLI never exits by itself, so only an early stop returns within the timeout."""
    client, _ = client_factory("claude", mode)
    result = client.chat.completions.create(messages=[{"role":"user","content":"pwd"}], tools=_TERMINAL, timeout=20)
    message = result.choices[0].message
    assert [call.id for call in message.tool_calls] == expected
    assert result.choices[0].finish_reason == "tool_calls"
    assert not message.content
    assert not client._processes


def test_claude_repeating_one_call_is_stopped_with_that_call_run_once(client_factory):
    """Live, one answer repeated the same browser_exec call 180 times for 14 minutes, to its output cap."""
    client, _ = client_factory("claude", "repeat")
    result = client.chat.completions.create(messages=[{"role":"user","content":"pwd"}], tools=_TERMINAL, timeout=20)
    calls = result.choices[0].message.tool_calls
    assert [(c.function.name, json.loads(c.function.arguments)) for c in calls] == [("terminal", {"command": "pwd"})]
    assert not client._processes


@pytest.mark.parametrize("engine", ["claude", "codex"])
def test_a_call_named_by_its_tool_tag_runs_instead_of_reaching_the_user(client_factory, engine):
    client, _ = client_factory(engine, "named")
    result = client.chat.completions.create(messages=[{"role":"user","content":"pwd"}], tools=_TERMINAL, timeout=20)
    message = result.choices[0].message
    assert [(c.function.name, json.loads(c.function.arguments)) for c in message.tool_calls] == [("terminal", {"command": "pwd"})]
    assert result.choices[0].finish_reason == "tool_calls" and not message.content


def test_claude_message_cut_by_the_output_cap_is_not_resumed(client_factory):
    client, _ = client_factory("claude", "max_tokens")
    result = client.chat.completions.create(messages=[{"role":"user","content":"long"}], timeout=20)
    assert result.choices[0].message.content == "A long answer cut by the output cap"
    assert result.usage.completion_tokens == 128000
    assert not client._processes


@pytest.mark.parametrize("engine", ["codex", "gemini"])
def test_calls_written_after_the_first_batch_are_never_run(client_factory, engine):
    """Live, a call written after invented results overwrote a real script with "[snapshot unchanged]"."""
    client, _ = client_factory(engine, "runaway")
    message = client.chat.completions.create(messages=[{"role":"user","content":"pwd"}], tools=_TERMINAL).choices[0].message
    assert [call.id for call in message.tool_calls] == ["fixture_call"]
    assert not message.content


@pytest.mark.parametrize("engine", ["claude", "codex"])
def test_an_interrupt_ends_the_running_cli_and_keeps_the_client_usable(client_factory, engine):
    """Live, an interrupted claude-cli call ran on after the user's next message (the abort found no sockets)."""
    import threading
    import time

    client, _ = client_factory(engine, "timeout")
    errors = []

    def call():
        try:
            client.chat.completions.create(messages=[{"role":"user","content":"slow"}], timeout=60)
        except Exception as exc:
            errors.append(exc)

    worker = threading.Thread(target=call)
    worker.start()
    deadline = time.monotonic() + 20
    while not client._processes and time.monotonic() < deadline:
        time.sleep(0.05)
    started = time.monotonic()
    client.cancel()
    worker.join(20)
    assert not worker.is_alive() and time.monotonic() - started < 10
    assert errors and not isinstance(errors[0], TimeoutError)
    assert not client._processes
    client.args[-1] = "text"
    assert client.chat.completions.create(messages=[{"role":"user","content":"hi"}]).choices[0].message.content
