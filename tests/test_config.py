from pathlib import Path

import pytest

from core import config


def _write(tmp_path: Path, body: str) -> str:
    p = tmp_path / "c.toml"
    p.write_text(body)
    return str(p)


def test_load_fills_defaults(tmp_path: Path) -> None:
    cfg = config.load_config(_write(tmp_path, "auth_tokens = []\nport = 1234\n"))
    assert cfg.port == 1234 and cfg.host == "127.0.0.1" and cfg.instance_label == ""
    assert config.load_config(_write(tmp_path, 'instance_label = "us-prd1"\n')).instance_label == "us-prd1"


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        config.load_config(str(tmp_path / "nope.toml"))


def test_unspecified_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GAMBLERS_TOOLBOX_CONFIG", raising=False)
    with pytest.raises(RuntimeError):
        config.load_config()


def test_default_secret_with_auth_rejected(tmp_path: Path) -> None:
    body = 'auth_tokens = ["x"]\nsecret_key = "dev-insecure-change-me"\n'
    with pytest.raises(RuntimeError):
        config.load_config(_write(tmp_path, body))


def test_short_secret_with_auth_rejected(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        config.load_config(_write(tmp_path, 'auth_tokens = ["x"]\nsecret_key = "short"\n'))


def test_default_secret_ok_when_auth_off(tmp_path: Path) -> None:
    body = 'auth_tokens = []\nsecret_key = "dev-insecure-change-me"\n'
    assert config.load_config(_write(tmp_path, body)).auth_tokens == []


def test_unknown_key_rejected(tmp_path: Path) -> None:
    # A typo'd `auth_token` must fail loudly, not silently disable auth.
    with pytest.raises(ValueError):
        config.load_config(_write(tmp_path, 'auth_token = ["x"]\n'))


def test_module_config_missing_gives_clear_error() -> None:
    from modules.pe_monitor import config as pcfg
    with pytest.raises(FileNotFoundError):
        pcfg.load_config("definitely-missing.toml")
