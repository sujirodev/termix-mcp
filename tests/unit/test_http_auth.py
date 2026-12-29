from __future__ import annotations

import httpx
import pytest
from pydantic import ValidationError

from termix_mcp.server import build_server

TOKEN = "t" * 40
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "teste", "version": "0"},
    },
}


async def _chamar(settings, metodo: str, caminho: str, **kwargs) -> httpx.Response:
    app = build_server(settings).http_app(
        path=f"/{settings.resolved_http_path}", stateless_http=True
    )
    transporte = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transporte, base_url="http://localhost") as cliente,
    ):
        return await cliente.request(metodo, caminho, **kwargs)


@pytest.mark.parametrize(
    ("cabecalho", "esperado"),
    [(None, 401), ("Bearer " + "x" * 40, 401), (f"Bearer {TOKEN}", 200)],
)
async def test_mcp_exige_o_token(make_settings, cabecalho: str | None, esperado: int) -> None:
    settings = make_settings(TERMIX_MCP_TRANSPORT="http", TERMIX_MCP_AUTH_TOKEN=TOKEN)
    headers = {"Accept": "application/json, text/event-stream"}
    if cabecalho:
        headers["Authorization"] = cabecalho
    r = await _chamar(settings, "POST", "/mcp", json=INITIALIZE, headers=headers)
    assert r.status_code == esperado


async def test_health_responde_sem_token(make_settings, monkeypatch) -> None:
    monkeypatch.setenv("GIT_COMMIT", "abc123")
    settings = make_settings(TERMIX_MCP_TRANSPORT="http", TERMIX_MCP_AUTH_TOKEN=TOKEN)
    r = await _chamar(settings, "GET", "/health")
    assert r.status_code == 200
    assert r.json()["commit"] == "abc123"


@pytest.mark.parametrize("valor", ["", "segredo-curto"])
def test_token_curto_ou_vazio_falha_sem_vazar(make_settings, valor: str) -> None:
    with pytest.raises(ValidationError, match="32 caracteres") as erro:
        make_settings(TERMIX_MCP_TRANSPORT="http", TERMIX_MCP_AUTH_TOKEN=valor)
    assert "segredo-curto" not in str(erro.value)


def test_caminho_explicito_vale_com_token(make_settings) -> None:
    settings = make_settings(
        TERMIX_MCP_TRANSPORT="http", TERMIX_MCP_AUTH_TOKEN=TOKEN, TERMIX_MCP_HTTP_PATH="outro"
    )
    assert settings.resolved_http_path == "outro"
