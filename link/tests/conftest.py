import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """Never touch the real pairing, cache or font folder."""
    monkeypatch.setenv("CUTLINE_LINK_HOME", str(tmp_path / "link"))
    from cutline_link import config
    monkeypatch.setattr(config, "install_fonts", lambda target=None: None)
    return tmp_path / "link"
