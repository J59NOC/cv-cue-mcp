import os
from pathlib import Path

import pytest

from cvcue_mcp.config import local as config
from cvcue_mcp.infrastructure.cvcue.client import session_body


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for k in list(os.environ):
        if k.startswith("CVCUE_"):
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(config, "_SECRETS_DIR", tmp_path / "secrets")
    monkeypatch.setattr(config, "_DEFAULT_INI", tmp_path / "missing.ini")
    monkeypatch.setattr(config, "_PROJECT_ROOT", tmp_path / "noproj")
    monkeypatch.chdir(tmp_path)


def test_env_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CVCUE_BASE_URL", "https://x.example.com/wifi/api/")
    monkeypatch.setenv("CVCUE_KEY_ID", "KEY-1")
    monkeypatch.setenv("CVCUE_KEY_VALUE", "secret")
    cfg = config.load_config()
    c = cfg.credentials
    assert c.base_url == "https://x.example.com/wifi/api"
    assert c.auth_type == "apikeycredentials"
    assert session_body(c)["keyId"] == "KEY-1"
    assert cfg.enable_writes is False
    assert cfg.tools.spec_path.endswith("cvcue_openapi.json")


def test_api_key_without_base_url_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CVCUE_KEY_ID", "KEY-1")
    monkeypatch.setenv("CVCUE_KEY_VALUE", "secret")
    assert config.load_config().credentials.base_url == ""


def test_password_requires_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CVCUE_USERNAME", "admin")
    monkeypatch.setenv("CVCUE_PASSWORD", "pw")
    with pytest.raises(SystemExit):
        config.load_config()
    monkeypatch.setenv("CVCUE_BASE_URL", "https://onprem/wifi/api")
    c = config.load_config().credentials
    assert session_body(c)["type"] == "usernamepasswordcredentials"


def test_dotenv_file(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        "# comment\nCVCUE_KEY_ID=KEY-2\nCVCUE_KEY_VALUE='v'\nexport CVCUE_ENABLE_WRITES=true\n",
    )
    cfg = config.load_config()
    assert cfg.credentials.key_id == "KEY-2"
    assert cfg.credentials.key_value == "v"
    assert cfg.enable_writes is True


def test_project_root_is_found_from_source_and_from_a_virtualenv(tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "src" / "cvcue_mcp" / "config").mkdir(parents=True)
    source = project / "src" / "cvcue_mcp" / "config" / "local.py"
    venv = project / ".venv"
    installed = venv / "lib" / "site-packages" / "cvcue_mcp" / "config" / "local.py"
    elsewhere = tmp_path / "tools" / "venv"
    assert config.find_project_root(source, elsewhere) == project
    assert config.find_project_root(installed, venv) == project
    assert config.find_project_root(installed, elsewhere) is None


def test_a_key_id_without_its_value_does_not_hide_the_password(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in (("KEY_ID", "KEY-1"), ("USERNAME", "admin"), ("PASSWORD", "pw"), ("BASE_URL", "https://h/api")):
        monkeypatch.setenv(f"CVCUE_{name}", value)
    c = config.load_config().credentials
    assert c.login_name == "admin"
    assert session_body(c) == {
        "type": "usernamepasswordcredentials", "username": "admin", "password": "pw", "timeout": 3600}


def test_env_beats_dotenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".env").write_text("CVCUE_KEY_ID=from-file\nCVCUE_KEY_VALUE=v\n")
    monkeypatch.setenv("CVCUE_KEY_ID", "from-env")
    assert config.load_config().credentials.key_id == "from-env"


def test_ini_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ini = tmp_path / "creds.ini"
    ini.write_text("[cvcue]\nbase_url=https://h/wifi/api\nkey_id=K\nkey_value=V%x\nverify_ssl=false\n")
    monkeypatch.setenv("CVCUE_CREDENTIALS_FILE", str(ini))
    c = config.load_config().credentials
    assert c.key_value == "V%x"
    assert c.verify_ssl is False


def test_no_credentials_exits() -> None:
    with pytest.raises(SystemExit):
        config.load_config()


def test_dotenv_is_read_as_utf8_on_every_platform(tmp_path: Path) -> None:
    (tmp_path / ".env").write_bytes("\ufeffCVCUE_KEY_ID=KEY-3\n# 日本語のコメント é—\nCVCUE_KEY_VALUE=v\n".encode())
    assert config.load_config().credentials.key_id == "KEY-3"
