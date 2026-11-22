import base64
import json
import sys

import pytest

from easydict_win.config import ConfigStore, Settings
from easydict_win.platform import dpapi


def test_roundtrip(store):
    store.settings.first_language = "ja"
    store.settings.hotkeys.input_translate = "Ctrl+Alt+T"
    store.settings.set_service_option("deepl", "api_key", "abc:fx")
    store.save()
    again = ConfigStore(store.directory)
    assert again.settings.first_language == "ja"
    assert again.settings.hotkeys.input_translate == "Ctrl+Alt+T"
    assert again.settings.service_option("deepl", "api_key") == "abc:fx"


def test_bad_values_and_new_services(tmp_path):
    (tmp_path / "config.json").write_text(json.dumps({
        "font_size": "huge", "timeout": 30, "unknown": 1, "service_order": ["google"],
        "hotkeys": {"input_translate": "Alt+Q", "bogus": "x"},
    }), encoding="utf-8")
    s = ConfigStore(tmp_path).settings
    assert s.font_size == Settings().font_size
    assert s.timeout == 30.0 and isinstance(s.timeout, float)
    assert s.service_order[0] == "google" and "deepl" in s.service_order
    assert s.hotkeys.input_translate == "Alt+Q"


def test_corrupt_file_is_backed_up(tmp_path):
    (tmp_path / "config.json").write_text("{not json", encoding="utf-8")
    s = ConfigStore(tmp_path).settings
    assert s == Settings()
    assert (tmp_path / "config.json.bak").exists()


def test_ordered_enabled():
    s = Settings(service_order=["a", "b", "c"], enabled_services=["c", "a"])
    assert s.ordered_enabled_services() == ["a", "c"]


def test_config_with_utf8_bom_is_read(tmp_path):
    (tmp_path / "config.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"first_language": "ja"}).encode())
    s = ConfigStore(tmp_path).settings
    assert s.first_language == "ja"
    assert not (tmp_path / "config.json.bak").exists()


def test_save_failure_is_logged_not_raised(tmp_path):
    store = ConfigStore(tmp_path)
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    store.directory = blocker                      # mkdir() on a file path fails
    store.path = blocker / "config.json"
    assert store.save() is False


# ---- secrets at rest -------------------------------------------------------
@pytest.fixture
def fake_dpapi(monkeypatch):
    """A reversible stand-in for DPAPI so the store logic is tested on every platform."""
    state = {"user": "alice"}

    def protect(text):
        if not text or dpapi.is_protected(text):
            return text
        return dpapi.PREFIX + base64.b64encode(f"{state['user']}|{text}".encode()).decode()

    def unprotect(value):
        if not dpapi.is_protected(value):
            return value
        user, _, text = base64.b64decode(value[len(dpapi.PREFIX):]).decode().partition("|")
        return text if user == state["user"] else None

    monkeypatch.setattr(dpapi, "available", lambda: True)
    monkeypatch.setattr(dpapi, "protect", protect)
    monkeypatch.setattr(dpapi, "unprotect", unprotect)
    return state


def _raw(directory):
    return json.loads((directory / "config.json").read_text(encoding="utf-8"))


def test_secrets_are_encrypted_in_the_file_only(tmp_path, fake_dpapi):
    store = ConfigStore(tmp_path)
    store.settings.set_service_option("openai", "api_key", "sk-secret")
    store.settings.set_service_option("openai", "model", "gpt-6-luna")
    store.settings.set_service_option("tencent", "secret_key", "tencent-secret")
    store.settings.set_service_option("deepl", "api_key", "")
    assert store.save()
    text = (tmp_path / "config.json").read_text(encoding="utf-8")
    assert "sk-secret" not in text and "tencent-secret" not in text
    raw = _raw(tmp_path)["service_options"]
    assert dpapi.is_protected(raw["openai"]["api_key"]) and dpapi.is_protected(raw["tencent"]["secret_key"])
    assert raw["openai"]["model"] == "gpt-6-luna" and raw["deepl"]["api_key"] == ""    # not secrets / empty
    assert store.settings.service_option("openai", "api_key") == "sk-secret"            # memory stays plain
    again = ConfigStore(tmp_path)
    assert again.settings.service_option("openai", "api_key") == "sk-secret"
    assert again.settings.service_option("tencent", "secret_key") == "tencent-secret"
    assert not again.undecryptable


def test_plain_text_secrets_are_migrated_on_load(tmp_path, fake_dpapi):
    (tmp_path / "config.json").write_text(json.dumps(
        {"service_options": {"openai": {"api_key": "sk-old-plain", "model": "m"}}}), encoding="utf-8")
    store = ConfigStore(tmp_path)
    assert store.settings.service_option("openai", "api_key") == "sk-old-plain"
    assert "sk-old-plain" not in (tmp_path / "config.json").read_text(encoding="utf-8")   # rewritten at once
    assert ConfigStore(tmp_path).settings.service_option("openai", "api_key") == "sk-old-plain"


def test_secrets_from_another_user_are_dropped_with_a_backup(tmp_path, fake_dpapi):
    store = ConfigStore(tmp_path)
    store.settings.set_service_option("openai", "api_key", "sk-alice")
    store.settings.set_service_option("deepl", "api_key", "deepl-alice")
    store.settings.first_language = "ja"
    store.save()
    fake_dpapi["user"] = "bob"                       # the file was copied to another account
    other = ConfigStore(tmp_path)
    assert sorted(other.undecryptable) == [("deepl", "api_key"), ("openai", "api_key")]
    assert other.settings.service_option("openai", "api_key") == ""
    assert other.settings.first_language == "ja"     # everything else is kept
    backup = tmp_path / "config.json.undecryptable.bak"
    assert backup.exists() and "dpapi:" in backup.read_text(encoding="utf-8")
    assert not ConfigStore(tmp_path).undecryptable   # reported once, not on every start
    fake_dpapi["user"] = "alice"                     # the backup still decrypts for its owner
    kept = json.loads(backup.read_text(encoding="utf-8"))["service_options"]["openai"]["api_key"]
    assert dpapi.unprotect(kept) == "sk-alice"


def test_without_dpapi_secrets_stay_plain(tmp_path, monkeypatch):
    monkeypatch.setattr(dpapi, "available", lambda: False)
    store = ConfigStore(tmp_path)
    store.settings.set_service_option("openai", "api_key", "sk-plain")
    store.save()
    assert _raw(tmp_path)["service_options"]["openai"]["api_key"] == "sk-plain"
    assert dpapi.unprotect("dpapi:AAAA") is None and dpapi.unprotect("plain") == "plain"


@pytest.mark.skipif(sys.platform != "win32", reason="real DPAPI")
def test_real_dpapi_round_trip():
    secret = "sk-密钥-" + "k" * 64
    blob = dpapi.protect(secret)
    assert dpapi.is_protected(blob) and secret not in blob
    assert dpapi.unprotect(blob) == secret
    assert dpapi.protect(blob) == blob and dpapi.protect("") == ""
    tampered = blob[:-8] + ("AAAAAAA=" if not blob.endswith("AAAAAAA=") else "BBBBBBB=")
    assert dpapi.unprotect(tampered) is None
    assert dpapi.unprotect(dpapi.PREFIX + "not base64!") is None
