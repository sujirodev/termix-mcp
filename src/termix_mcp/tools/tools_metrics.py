"""metrics toolset: live/historical host metrics, status, Proxmox stats, active alerts.

SDK surface: client.metrics, client.proxmox_stats, client.alerts. `metrics.py` has ~46
methods; only the read-only, monitoring-relevant ones are exposed here. Two notable SDK
limitations carried over into the tool docstrings below: `get_metrics_history` has no
time-window parameters (the server picks the range), and there's no "list monitored
hosts" endpoint (`list_statuses` is the closest thing - it's a status check, not a
monitoring-enrollment list). `list_active_alerts` lives in `alerts.py`, not `metrics.py`,
despite being grouped in the `metrics` toolset (plano-implementacao.md section 6.1).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field
from termix_sdk import AsyncTermixClient

from termix_mcp.config import Settings
from termix_mcp.policy import guarded
from termix_mcp.shaping import simplify_dict

# Termix 2.9 turned these features into plugins: same routes, under the plugin's prefix.
_HOST_METRICS = "/plugin-api/host-metrics"
_PROXMOX = "/plugin-api/proxmox"


async def _or_termix_29(
    client: AsyncTermixClient,
    sdk_result: Any,
    path: str | None,
    **request_kwargs: Any,
) -> Any:
    """termix-sdk 0.2 (generated from the 2.8 spec) calls routes that Termix 2.9 moved. The
    2.9 server answers those with the SPA HTML, so the SDK returns None. When that happens,
    retry on the 2.9 `path`; with no route left, raise instead of returning an empty result.

    Uses the SDK's private `_request` (auth, retries, TLS) because 0.2 has no method for the
    new routes; the pin is `<0.3`. Remove once an SDK generated from the 2.9 spec is adopted.
    `client.hosts` (database service) is used on purpose: `client.metrics` could be routed to
    a different `service_urls["metrics"]`.
    """
    if sdk_result is not None:
        return sdk_result
    response = await client.hosts._request("GET", path, **request_kwargs) if path else None
    if response is None or response.data is None:
        raise ToolError(
            "Esta versao do Termix nao oferece a rota que esta tool usa (a resposta nao e JSON). "
            "Nao significa que nao ha dados: o termix-mcp ainda nao suporta esta funcao nela."
        )
    return response.data


def register_metrics_tools(mcp: FastMCP, client: AsyncTermixClient, settings: Settings) -> None:
    @guarded(mcp, settings, toolset="metrics", read_only=True, idempotent=True)
    async def termix_get_host_metrics(
        host_id: Annotated[str, Field(description="ID do host")],
    ) -> dict[str, Any]:
        """Metricas atuais (CPU, memoria, disco, rede, uptime, processos) de um host."""
        metrics = await client.metrics.get_metrics(host_id)
        metrics = await _or_termix_29(client, metrics, f"{_HOST_METRICS}/metrics/{host_id}")
        return simplify_dict(metrics)

    @guarded(mcp, settings, toolset="metrics", read_only=True, idempotent=True)
    async def termix_get_metrics_history(
        host_id: Annotated[str, Field(description="ID do host")],
    ) -> dict[str, Any]:
        """Historico de metricas de um host. O Termix decide a janela de tempo
        retornada (nao ha parametro de intervalo nesta versao do SDK); veja
        `termix_get_preferences`/retencao configurada para saber quanto historico existe."""
        history = await client.metrics.get_metrics_history(host_id)
        history = await _or_termix_29(client, history, f"{_HOST_METRICS}/metrics/history/{host_id}")
        return simplify_dict(history, max_items=settings.mcp_max_items)

    @guarded(mcp, settings, toolset="metrics", read_only=True, idempotent=True)
    async def termix_get_host_status(
        host_id: Annotated[str, Field(description="ID do host")],
    ) -> dict[str, Any]:
        """Status de conectividade (online/offline/reachable) de um host especifico."""
        status = await client.metrics.get_status(host_id)
        status = await _or_termix_29(client, status, f"/host/status/{host_id}")
        return simplify_dict(status)

    @guarded(mcp, settings, toolset="metrics", read_only=True, idempotent=True)
    async def termix_list_host_statuses(
        host_ids: Annotated[
            list[str] | None,
            Field(description="IDs dos hosts a consultar; omitido consulta todos"),
        ] = None,
    ) -> dict[str, Any]:
        """Status de conectividade de varios hosts de uma vez."""
        query = {"hostIds": ",".join(host_ids)} if host_ids else None
        if query:
            statuses = await client.metrics.list_statuses(hostIds=query["hostIds"])
        else:
            statuses = await client.metrics.list_statuses()
        statuses = await _or_termix_29(client, statuses, "/host/status", query=query)
        return simplify_dict(statuses)

    @guarded(mcp, settings, toolset="metrics", read_only=True, idempotent=True)
    async def termix_get_proxmox_stats(
        host_id: Annotated[str, Field(description="ID do host Proxmox")],
    ) -> dict[str, Any]:
        """Estatisticas (nos, storage, convidados) em cache de um host Proxmox."""
        stats = await client.proxmox_stats.retrieve(host_id)
        stats = await _or_termix_29(client, stats, f"{_PROXMOX}/stats/{host_id}")
        return simplify_dict(stats)

    @guarded(mcp, settings, toolset="metrics", read_only=True, idempotent=True)
    async def termix_list_active_alerts() -> dict[str, Any]:
        """Lista os alertas ativos no momento."""
        alerts = await client.alerts.list()
        alerts = await _or_termix_29(client, alerts, None)
        return simplify_dict(alerts, max_items=settings.mcp_max_items)

    @guarded(mcp, settings, toolset="metrics", read_only=True, idempotent=True)
    async def termix_diagnose_disk_usage(
        host_id: Annotated[str, Field(description="ID do host")],
    ) -> dict[str, Any]:
        """Diagnostico de espaco em disco de um host, em uma chamada: uso geral do disco,
        quebra por ponto de montagem e arquivos de log conhecidos. Cada secao falha de
        forma independente (`errors`), entao um endpoint indisponivel nao esconde os outros.
        Para descer em diretorios use `termix_list_files` (toolset `files`) e, se houver
        Docker, `termix_list_containers` (toolset `docker`)."""
        report: dict[str, Any] = {}
        errors: dict[str, str] = {}

        try:
            metrics = await client.metrics.get_metrics(host_id)
            metrics = await _or_termix_29(client, metrics, f"{_HOST_METRICS}/metrics/{host_id}")
            report["disk"] = simplify_dict(metrics).get("disk")
        except Exception as exc:
            errors["disk"] = type(exc).__name__

        try:
            breakdown = await client.metrics.get_disk_breakdown(host_id)
            breakdown = await _or_termix_29(
                client, breakdown, f"{_HOST_METRICS}/host-metrics/managers/disk-breakdown/{host_id}"
            )
            report["mounts"] = simplify_dict(breakdown).get("mounts", [])
        except Exception as exc:
            errors["mounts"] = type(exc).__name__

        try:
            logs = await client.metrics.list_log_files(host_id)
            logs = await _or_termix_29(
                client, logs, f"{_HOST_METRICS}/host-metrics/managers/logs/{host_id}/files"
            )
            report["log_files"] = simplify_dict(logs, max_items=settings.mcp_max_items)
        except Exception as exc:
            errors["log_files"] = type(exc).__name__

        if errors:
            report["errors"] = errors
        return report
