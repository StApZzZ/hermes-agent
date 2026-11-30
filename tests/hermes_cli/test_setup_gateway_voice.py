"""The messaging step's speech-to-text offer (hermes_cli/setup_platforms.py::offer_voice_transcription).

The first run skips the Tools step, so the one place a user connects Telegram also has to be the
place voice transcription is offered. Without it the bot accepts voice messages it can never hear.
"""

from unittest.mock import patch

from hermes_cli.setup_platforms import offer_voice_transcription, setup_gateway


def _run(platforms, provider, answer=0):
    with (
        patch("hermes_cli.tools_config._get_enabled_platforms", return_value=platforms),
        patch("tools.transcription_tools.active_stt_provider", return_value=provider),
        patch("hermes_cli.setup.prompt_choice", return_value=answer) as prompt,
        patch("hermes_cli.tools_config._configure_toolset") as configure,
        patch("hermes_cli.setup.save_config"),
    ):
        offer_voice_transcription({})
    return prompt, configure


def test_messaging_without_stt_offers_setup_and_configures_it():
    prompt, configure = _run(["cli", "telegram"], "none")
    assert prompt.called
    assert "telegram" in prompt.call_args[0][0]
    assert configure.call_args[0][0] == "stt"


def test_declining_leaves_stt_untouched():
    prompt, configure = _run(["cli", "telegram"], "none", answer=1)
    assert prompt.called
    assert not configure.called


def test_cli_only_install_is_not_asked():
    # No messaging platform, no voice messages to transcribe: the question would be noise.
    prompt, configure = _run(["cli"], "none")
    assert not prompt.called
    assert not configure.called


def test_working_stt_is_not_asked_again():
    prompt, configure = _run(["cli", "telegram"], "local")
    assert not prompt.called
    assert not configure.called


def test_local_whisper_continues_into_the_model_picker():
    # Picking Local Whisper leaves a provider with no model and no language, and the sizes differ by
    # gigabytes of RAM. The setup finishes the job instead of naming another command.
    with (
        patch("hermes_cli.tools_config._get_enabled_platforms", return_value=["cli", "telegram"]),
        patch("tools.transcription_tools.active_stt_provider", side_effect=["none", "local"]),
        patch("hermes_cli.setup.prompt_choice", return_value=0),
        patch("hermes_cli.tools_config._configure_toolset"),
        patch("hermes_cli.setup.save_config"),
        patch("hermes_cli.setup_stt.setup_stt") as setup_stt,
    ):
        offer_voice_transcription({})
    assert setup_stt.called


def test_cloud_provider_does_not_run_the_local_model_picker():
    with (
        patch("hermes_cli.tools_config._get_enabled_platforms", return_value=["cli", "telegram"]),
        patch("tools.transcription_tools.active_stt_provider", side_effect=["none", "groq"]),
        patch("hermes_cli.setup.prompt_choice", return_value=0),
        patch("hermes_cli.tools_config._configure_toolset"),
        patch("hermes_cli.setup.save_config"),
        patch("hermes_cli.setup_stt.setup_stt") as setup_stt,
    ):
        offer_voice_transcription({})
    assert not setup_stt.called


def _run_setup_gateway(status):
    telegram = {"key": "telegram", "emoji": "", "label": "Telegram"}
    with (
        patch("hermes_cli.gateway._all_platforms", return_value=[telegram]),
        patch("hermes_cli.gateway._platform_status", return_value=status),
        patch("hermes_cli.gateway._configure_platform"),
        patch("hermes_cli.setup.prompt_checklist", return_value=[0]),
        patch("hermes_cli.setup_platforms._warn_missing_home_channels"),
        patch("hermes_cli.gateway._is_service_running", return_value=False),
        patch("hermes_cli.gateway.supports_systemd_services", return_value=False),
        patch("hermes_cli.gateway_setup_service.ensure_gateway_service"),
        patch("hermes_cli.setup_platforms.offer_voice_transcription") as offer,
    ):
        setup_gateway({})
    return offer


def test_connecting_a_platform_offers_voice_transcription():
    # `hermes setup gateway` (and the full wizard's messaging step) is where Telegram gets connected.
    assert _run_setup_gateway("configured").called


def test_no_platform_connected_skips_the_voice_offer():
    assert not _run_setup_gateway("not configured").called
