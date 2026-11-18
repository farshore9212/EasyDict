import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from easydict_win.config import ConfigStore, Settings  # noqa: E402


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("EASYDICT_CONFIG_DIR", str(tmp_path))
    return ConfigStore(tmp_path)


@pytest.fixture
def settings():
    return Settings()
