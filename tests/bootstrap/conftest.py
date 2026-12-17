from collections.abc import Callable
from pathlib import Path

import pytest

from bootstrap.configuration.settings import ProcessSettings
from bootstrap.di.toolbox_di import ToolboxDI

REAL_CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
EXTERNAL_MCP_URLS: tuple[str, ...] = ("GRAFANA_MCP_URL", "POSTGRES_MCP_URL")


@pytest.fixture
def toolbox_env(monkeypatch, tmp_path) -> Path:
    monkeypatch.setenv("TOOLBOX_URL", "http://127.0.0.1:8001/mcp")
    monkeypatch.setenv("OIDC_ISSUER", "https://sso.example.com/realms/example")
    monkeypatch.setenv("OIDC_JWKS_URL", "https://sso.example.com/realms/example/certs")
    monkeypatch.setenv("APP_REQUIRED_ROLE", "tool:use")
    return tmp_path


@pytest.fixture
def make_settings(toolbox_env) -> Callable[..., ProcessSettings]:
    def make(**overrides) -> ProcessSettings:
        values = {
            "role": "toolbox",
            "environment": "debug",
            "configuration_directory": REAL_CONFIG_DIR,
        }
        return ProcessSettings(**values | overrides)

    return make


@pytest.fixture
def make_di(make_settings) -> Callable[..., ToolboxDI]:
    return lambda **overrides: ToolboxDI(make_settings(**overrides))


@pytest.fixture
def without_external_mcp(monkeypatch) -> None:
    for variable in EXTERNAL_MCP_URLS:
        monkeypatch.delenv(variable, raising=False)
