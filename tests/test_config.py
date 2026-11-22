import json

from easydict_win.config import ConfigStore, Settings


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
