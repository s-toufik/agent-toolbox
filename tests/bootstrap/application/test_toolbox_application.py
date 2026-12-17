import pytest
from starlette.testclient import TestClient

from bootstrap.application.toolbox_application import create_toolbox_application
from bootstrap.di import toolbox_di
from tests.support.identity import SIGNED_IN, RoleLessTokens

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {"name": "t", "version": "0"},
    },
}
TOOLS_LIST = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def client(make_settings, monkeypatch):
    monkeypatch.setenv("TOOLBOX_ALLOWED_HOSTS", "portal.example.com, other.example.com")
    monkeypatch.setenv("APP_ROOT_PATH", "/api/toolbox")
    with TestClient(
        create_toolbox_application(make_settings()), base_url="http://127.0.0.1:8001"
    ) as client:
        yield client


def tools(client: TestClient, path: str, headers: dict) -> set[str]:
    answer = client.post(path, json=TOOLS_LIST, headers=ACCEPT | headers).json()
    return {tool["name"] for tool in answer["result"]["tools"]}


def test_the_actuator_is_open_and_reports_ready_once_booted(client) -> None:
    readiness = client.get("/actuator/health/readiness")
    info = client.get("/actuator/info").json()

    assert (readiness.status_code, readiness.json()) == (200, {"status": "UP"})
    assert info["name"] == "agent-toolbox"


def test_each_scope_is_served_at_its_path_with_its_own_server_name(client) -> None:
    auth = SIGNED_IN

    everything = client.post("/mcp", json=INITIALIZE, headers=ACCEPT | auth).json()
    kitchen = client.post("/mcp/kitchen", json=INITIALIZE, headers=ACCEPT | auth).json()

    assert everything["result"]["serverInfo"]["name"] == "toolbox"
    assert kitchen["result"]["serverInfo"]["name"] == "toolbox-kitchen"
    assert tools(client, "/mcp", auth) == {
        "python_executor",
        "file_reader",
        "file_writer",
    }
    assert tools(client, "/mcp/coding", auth) == {"python_executor", "file_reader", "file_writer"}


def test_the_mcp_endpoints_ask_for_a_valid_bearer_token(client) -> None:
    anonymous = client.post("/mcp/kitchen", json=INITIALIZE, headers=ACCEPT)
    forged = client.post(
        "/mcp", json=INITIALIZE, headers=ACCEPT | {"Authorization": "Bearer not.a.token"}
    )

    assert (anonymous.status_code, anonymous.json()) == (
        401,
        {"detail": "a bearer token is required"},
    )
    assert forged.status_code == 401
    assert forged.headers["www-authenticate"] == 'Bearer error="invalid_token"'


def test_a_tool_call_through_mcp_runs_the_tool(client) -> None:
    call = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "python_executor", "arguments": {"code": "result = 6 * 7"}},
    }

    answer = client.post("/mcp/travel", json=call, headers=ACCEPT | SIGNED_IN).json()

    assert answer["result"]["structuredContent"]["result"] == 42


def test_only_the_configured_and_allowed_hosts_are_accepted(client) -> None:
    auth = ACCEPT | SIGNED_IN

    allowed = client.post("/mcp", json=INITIALIZE, headers=auth | {"Host": "portal.example.com"})
    refused = client.post("/mcp", json=INITIALIZE, headers=auth | {"Host": "elsewhere:8001"})

    assert (allowed.status_code, refused.status_code) == (200, 421)


def test_the_portal_reaches_the_toolbox_under_its_root_path(client) -> None:
    proxied = client.post(
        "/api/toolbox/mcp/kitchen",
        json=INITIALIZE,
        headers=ACCEPT | SIGNED_IN | {"Host": "portal.example.com"},
    )

    assert proxied.json()["result"]["serverInfo"]["name"] == "toolbox-kitchen"


def test_a_token_without_the_tool_role_is_refused(make_settings, monkeypatch) -> None:
    monkeypatch.setattr(toolbox_di, "JwksTokenVerifier", RoleLessTokens)
    with TestClient(
        create_toolbox_application(make_settings()), base_url="http://127.0.0.1:8001"
    ) as client:
        refused = client.post("/mcp", json=INITIALIZE, headers=ACCEPT | SIGNED_IN)

    assert refused.status_code == 403
