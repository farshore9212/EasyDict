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
    assert not other.settings.service_option("openai", "api_key")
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


def test_a_second_undecryptable_backup_does_not_overwrite_the_first(tmp_path, fake_dpapi):
    store = ConfigStore(tmp_path)
    store.settings.set_service_option("openai", "api_key", "sk-alice")
    store.save()
    fake_dpapi["user"] = "bob"
    bob = ConfigStore(tmp_path)                        # alice's ciphertext -> config.json.undecryptable.bak
    bob.settings.set_service_option("openai", "api_key", "sk-bob")
    bob.save()
    fake_dpapi["user"] = "carol"
    ConfigStore(tmp_path)                              # bob's ciphertext -> a second backup
    first = json.loads((tmp_path / "config.json.undecryptable.bak").read_text(encoding="utf-8"))
    second = json.loads((tmp_path / "config.json.undecryptable.2.bak").read_text(encoding="utf-8"))
    fake_dpapi["user"] = "alice"
    assert dpapi.unprotect(first["service_options"]["openai"]["api_key"]) == "sk-alice"
    fake_dpapi["user"] = "bob"
    assert dpapi.unprotect(second["service_options"]["openai"]["api_key"]) == "sk-bob"


def test_undecryptable_secrets_are_not_rewritten_when_the_backup_fails(tmp_path, fake_dpapi, monkeypatch):
    import shutil
    store = ConfigStore(tmp_path)
    store.settings.set_service_option("openai", "api_key", "sk-alice")
    store.save()
    before = (tmp_path / "config.json").read_text(encoding="utf-8")
    fake_dpapi["user"] = "bob"

    def no_space(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "copy2", no_space)
    other = ConfigStore(tmp_path)
    assert other.undecryptable == [("openai", "api_key")]
    assert (tmp_path / "config.json").read_text(encoding="utf-8") == before      # the only copy survives


def test_problems_after_parsing_do_not_reset_the_settings(tmp_path, fake_dpapi, monkeypatch):
    store = ConfigStore(tmp_path)
    store.settings.first_language = "ja"
    store.settings.set_service_option("openai", "api_key", "sk")
    store.save()

    def broken(value):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(dpapi, "unprotect", broken)
    again = ConfigStore(tmp_path)
    assert again.settings.first_language == "ja"                # not treated as a corrupt file
    assert (tmp_path / "config.json").exists() and not (tmp_path / "config.json.bak").exists()


def test_stored_defaults_of_older_versions_are_dropped_on_load(tmp_path):
    """0.1.0 wrote every field on Save, pinning model names that have been retired since."""
    (tmp_path / "config.json").write_text(json.dumps({"service_options": {
        "openai": {"api_key": "sk", "base_url": "https://api.openai.com/v1", "model": "gpt-4.1-mini", "dict_mode": True},
        "deepseek": {"api_key": "ds", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-reasoner"},
        "gemini": {"api_key": "", "model": "gemini-2.5-flash", "base_url": "https://generativelanguage.googleapis.com"},
        "ollama": {"model": "llama3.2", "base_url": "http://localhost:11434/v1"},
        "claude": {"model": "claude-sonnet-5-5", "effort": "low"},
    }}), encoding="utf-8")
    s = ConfigStore(tmp_path).settings
    assert s.service_options == {
        "openai": {"api_key": "sk"},                               # the old default model is gone
        "deepseek": {"api_key": "ds", "thinking": True},           # the reasoner became a parameter
        "ollama": {"model": "llama3.2"},                           # a real choice is kept
        "claude": {"model": "claude-sonnet-5-5"},
    }
    from easydict_win.services import service_class
    assert service_class("openai")(s).option("model") == "gpt-6-luna"
    assert service_class("deepseek")(s).option("model") == "deepseek-flash"
    assert service_class("deepseek")(s).endpoint() == "https://api.deepseek.com/chat/completions"
    assert service_class("gemini")(s).option("model") == "gemini-3.5-flash-lite"


def test_from_dict_rejects_bool_for_numbers_and_non_strings_in_lists():
    defaults = Settings()
    s = Settings.from_dict({
        "font_size": True,
        "timeout": False,
        "window_width": True,
        "history_enabled": 1,
        "enabled_services": ["google", 123, None, "deepl"],
        "collapsed_services": [42, "openai"],
        "service_order": ["google", 99],
    })
    assert s.font_size == defaults.font_size and type(s.font_size) is int
    assert s.timeout == defaults.timeout and type(s.timeout) is float
    assert s.window_width == defaults.window_width
    assert s.history_enabled is defaults.history_enabled
    assert s.enabled_services == ["google", "deepl"]
    assert s.collapsed_services == ["openai"]
    assert all(isinstance(x, str) for x in s.service_order)


def test_from_dict_clamps_ranges_dedups_lists_and_validates_service_options():
    s = Settings.from_dict({
        "font_size": 999,
        "timeout": 0.1,
        "history_limit": -5,
        "window_width": 50,
        "window_height": 99999,
        "enabled_services": ["google", "google", "deepl"],
        "collapsed_services": ["openai", "openai"],
        "service_order": ["google", "google", "deepl"],
        "service_options": {"openai": {"api_key": "k"}, "bad": "not-a-dict", 123: {"a": 1}},
    })
    assert s.font_size == 22
    assert s.timeout == 3.0
    assert s.history_limit == 100
    assert s.window_width == 300
    assert s.window_height == 2400
    assert s.enabled_services == ["google", "deepl"]
    assert s.collapsed_services == ["openai"]
    assert s.service_order.count("google") == 1
    assert s.service_options == {"openai": {"api_key": "k"}}


def test_save_retries_permission_error_and_cleans_tmp(tmp_path, monkeypatch):
    import os
    store = ConfigStore(tmp_path)
    calls = {"n": 0}
    orig_replace = os.replace

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] < 2:
            raise PermissionError("file locked by antivirus")
        return orig_replace(src, dst)

    monkeypatch.setattr(os, "replace", flaky_replace)
    assert store.save() is True
    assert calls["n"] == 2
    assert not (tmp_path / "config.json.tmp").exists()

    # Persistent failure returns False and removes the temp file
    monkeypatch.setattr(os, "replace", lambda src, dst: (_ for _ in ()).throw(PermissionError("locked")))
    assert store.save() is False
    assert not (tmp_path / "config.json.tmp").exists()


def test_from_dict_validates_enums_languages_and_ordered_enabled_keeps_unlisted():
    defaults = Settings()
    s = Settings.from_dict({
        "ui_language": "fr",
        "theme": "neon",
        "tts_engine": "bogus",
        "ocr_engine": "tesseract",
        "first_language": "xx-invalid",
        "second_language": "zh-Hans",
    })
    assert s.ui_language == defaults.ui_language
    assert s.theme == defaults.theme
    assert s.tts_engine == defaults.tts_engine
    assert s.ocr_engine == defaults.ocr_engine
    # first_language rejected -> stayed "zh-Hans", colliding with second_language="zh-Hans" -> resolved to "en"
    assert s.first_language == "zh-Hans" and s.second_language == "en"

    s2 = Settings(service_order=["google"], enabled_services=["deepl", "google"])
    assert s2.ordered_enabled_services() == ["google", "deepl"]


def test_load_retries_permission_error_preserves_file_and_sets_posix_mode(tmp_path, monkeypatch):
    import os
    import stat
    from pathlib import Path

    store = ConfigStore(tmp_path)
    store.settings.font_size = 18
    store.settings.popup_ignored_apps = ["WindowsTerminal.exe", "mstsc.exe"]
    assert store.save() is True
    if os.name != "nt":
        assert stat.S_IMODE(store.path.stat().st_mode) == 0o600

    # Transient PermissionError on load retries and recovers without backing up/wiping config.json
    orig_read_text = Path.read_text
    calls = {"n": 0}

    def flaky_read(self, *args, **kwargs):
        if self == store.path:
            calls["n"] += 1
            if calls["n"] < 2:
                raise PermissionError("locked by antivirus")
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", flaky_read)
    loaded = ConfigStore(tmp_path)
    assert calls["n"] == 2
    assert loaded.settings.font_size == 18
    assert loaded.settings.popup_ignored_apps == ["WindowsTerminal.exe", "mstsc.exe"]
    assert not store.path.with_suffix(".json.bak").exists()

    # Persistent PermissionError must NOT move or wipe config.json
    def always_locked(self, *args, **kwargs):
        if self == store.path:
            raise PermissionError("permanently locked")
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", always_locked)
    fallback = ConfigStore(tmp_path)
    assert fallback.settings.font_size == Settings().font_size
    assert store.path.exists()
    assert not store.path.with_suffix(".json.bak").exists()

    # Normalized popup_ignored_apps strips whitespace and deduplicates
    s3 = Settings.from_dict({"popup_ignored_apps": ["  WindowsTerminal.exe ", "", "WindowsTerminal.exe", 123, "mstsc.exe"]})
    assert s3.popup_ignored_apps == ["WindowsTerminal.exe", "mstsc.exe"]


@pytest.fixture
def locked_config(tmp_path, monkeypatch):
    """A config.json another program keeps locked; the returned switch unlocks it."""
    from pathlib import Path
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "font_size": 18, "launch_at_login": True, "history_limit": 50_000,
        "service_options": {"openai": {"api_key": "sk-real"}}}), encoding="utf-8")
    state = {"locked": True}
    orig = Path.read_text

    def read_text(self, *args, **kwargs):
        if self == path and state["locked"]:
            raise PermissionError("locked")
        return orig(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    return state


def test_unreadable_config_is_never_overwritten(tmp_path, locked_config):
    before = (tmp_path / "config.json").read_bytes()
    store = ConfigStore(tmp_path)
    assert store.unreadable and store.settings.font_size == Settings().font_size
    store.settings.window_width = 777
    assert store.save() is False                                    # e.g. the window was resized
    assert (tmp_path / "config.json").read_bytes() == before


def test_unreadable_config_is_taken_over_once_it_can_be_read(tmp_path, locked_config):
    store = ConfigStore(tmp_path)
    live, calls = store.settings, []
    store.on_recovered = lambda: calls.append(1)
    store.settings.window_width = 777                               # changed while on defaults
    store.settings.set_service_option("deepl", "api_key", "new")
    assert store.recover() is False and not calls
    locked_config["locked"] = False
    assert store.save() is True and calls == [1]                    # save() recovers by itself
    assert store.settings is live                                   # other components hold this object
    for s in (live, ConfigStore(tmp_path).settings):
        assert (s.font_size, s.window_width, s.launch_at_login) == (18, 777, True)
        assert s.service_option("openai", "api_key") == "sk-real" and s.service_option("deepl", "api_key") == "new"


@pytest.mark.parametrize("damaged", [b"", b"\0" * 64, b"{not json", b"[]", b"\xff\xfe\xff"])
def test_damaged_config_is_restored_from_the_last_good_start(tmp_path, damaged):
    store = ConfigStore(tmp_path)
    store.settings.font_size = 18
    assert store.save()
    assert not ConfigStore(tmp_path).restored_from_backup           # a good start makes the copy
    (tmp_path / "config.json").write_bytes(damaged)
    again = ConfigStore(tmp_path)
    assert again.restored_from_backup and again.settings.font_size == 18
    assert (tmp_path / "config.json.bak").read_bytes() == damaged
    assert again.save() and ConfigStore(tmp_path).settings.font_size == 18


def test_deleting_the_config_still_resets_the_settings(tmp_path):
    store = ConfigStore(tmp_path)
    store.settings.font_size = 18
    store.save()
    ConfigStore(tmp_path)
    (tmp_path / "config.json").unlink()
    assert ConfigStore(tmp_path).settings == Settings()
