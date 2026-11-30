import pytest

from app.config import SettingsError, load_settings


def test_valid_settings_load(env):
    settings = load_settings(env)
    assert settings.llm_backend == "none"
    assert settings.https_only is False


@pytest.mark.parametrize("name", ["SESSION_SECRET", "DEVICE_TOKEN", "DATA_ENCRYPTION_KEY"])
def test_missing_secret_stops_startup(env, name):
    del env[name]
    with pytest.raises(SettingsError, match=name):
        load_settings(env)


@pytest.mark.parametrize("value", ["change-me", "short", ""])
def test_weak_device_token_is_rejected(env, value):
    env["DEVICE_TOKEN"] = value
    with pytest.raises(SettingsError):
        load_settings(env)


def test_bad_encryption_key_is_rejected(env):
    env["DATA_ENCRYPTION_KEY"] = "not-a-real-key"
    with pytest.raises(SettingsError, match="Fernet"):
        load_settings(env)


def test_unknown_llm_backend_is_rejected(env):
    env["LLM_BACKEND"] = "gpt"
    with pytest.raises(SettingsError, match="LLM_BACKEND"):
        load_settings(env)


def test_llm_backend_defaults_to_none(env):
    del env["LLM_BACKEND"]
    assert load_settings(env).llm_backend == "none"


def test_repr_hides_secrets(env):
    text = repr(load_settings(env))
    assert env["DEVICE_TOKEN"] not in text
    assert env["SESSION_SECRET"] not in text
    assert env["DATA_ENCRYPTION_KEY"] not in text
