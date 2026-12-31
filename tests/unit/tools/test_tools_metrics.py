from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastmcp.exceptions import ToolError
from termix_sdk import NotFoundError

from termix_mcp.tools.tools_metrics import register_metrics_tools


async def test_get_host_metrics_happy_path(build_mcp, mock_client) -> None:
    mock_client.metrics.get_metrics = AsyncMock(return_value={"cpu": {"percent": 12}})
    mcp, _ = build_mcp(register_metrics_tools)

    result = await mcp.call_tool("termix_get_host_metrics", {"host_id": "1"})
    assert result.structured_content["cpu"]["percent"] == 12


async def test_get_host_metrics_not_found(build_mcp, mock_client) -> None:
    mock_client.metrics.get_metrics = AsyncMock(side_effect=NotFoundError("no host"))
    mcp, _ = build_mcp(register_metrics_tools)

    with pytest.raises(ToolError):
        await mcp.call_tool("termix_get_host_metrics", {"host_id": "x"})


async def test_get_metrics_history_happy_path(build_mcp, mock_client) -> None:
    mock_client.metrics.get_metrics_history = AsyncMock(
        return_value={"rows": [{"t": 1}, {"t": 2}], "fromTs": "a", "toTs": "b"}
    )
    mcp, _ = build_mcp(register_metrics_tools)

    result = await mcp.call_tool("termix_get_metrics_history", {"host_id": "1"})
    assert result.structured_content["fromTs"] == "a"


async def test_get_host_status_happy_path(build_mcp, mock_client) -> None:
    mock_client.metrics.get_status = AsyncMock(return_value={"status": "online"})
    mcp, _ = build_mcp(register_metrics_tools)

    result = await mcp.call_tool("termix_get_host_status", {"host_id": "1"})
    assert result.structured_content["status"] == "online"


async def test_list_host_statuses_without_filter(build_mcp, mock_client) -> None:
    mock_client.metrics.list_statuses = AsyncMock(return_value={"statuses": []})
    mcp, _ = build_mcp(register_metrics_tools)

    await mcp.call_tool("termix_list_host_statuses", {})
    mock_client.metrics.list_statuses.assert_awaited_once_with()


async def test_list_host_statuses_with_filter(build_mcp, mock_client) -> None:
    mock_client.metrics.list_statuses = AsyncMock(return_value={"statuses": []})
    mcp, _ = build_mcp(register_metrics_tools)

    await mcp.call_tool("termix_list_host_statuses", {"host_ids": ["1", "2"]})
    mock_client.metrics.list_statuses.assert_awaited_once_with(hostIds="1,2")


async def test_get_proxmox_stats_happy_path(build_mcp, mock_client) -> None:
    mock_client.proxmox_stats.retrieve = AsyncMock(return_value={"node": {"cpu": 0.1}})
    mcp, _ = build_mcp(register_metrics_tools)

    result = await mcp.call_tool("termix_get_proxmox_stats", {"host_id": "1"})
    assert result.structured_content["node"]["cpu"] == 0.1


async def test_list_active_alerts_happy_path(build_mcp, mock_client) -> None:
    mock_client.alerts.list = AsyncMock(
        return_value={"alerts": [{"id": "1"}], "cached": False, "total_count": 1}
    )
    mcp, _ = build_mcp(register_metrics_tools)

    result = await mcp.call_tool("termix_list_active_alerts", {})
    assert result.structured_content["total_count"] == 1


async def test_all_metrics_tools_are_read_only(build_mcp) -> None:
    from termix_mcp.tools.toolsets import TOOL_TABLE

    build_mcp(register_metrics_tools)
    assert len(TOOL_TABLE) == 7
    assert all(meta.read_only for meta in TOOL_TABLE.values())


async def test_diagnose_disk_usage_happy_path(build_mcp, mock_client) -> None:
    mock_client.metrics.get_metrics = AsyncMock(return_value={"disk": {"percent": 91}})
    mock_client.metrics.get_disk_breakdown = AsyncMock(
        return_value={"mounts": [{"mount": "/", "usedPercent": 91}]}
    )
    mock_client.metrics.list_log_files = AsyncMock(return_value={"files": [{"path": "/var/log/a"}]})
    mcp, _ = build_mcp(register_metrics_tools)

    result = await mcp.call_tool("termix_diagnose_disk_usage", {"host_id": "1"})
    content = result.structured_content
    assert content["disk"]["percent"] == 91
    assert content["mounts"][0]["mount"] == "/"
    assert "errors" not in content


async def test_diagnose_disk_usage_partial_failure(build_mcp, mock_client) -> None:
    mock_client.metrics.get_metrics = AsyncMock(return_value={"disk": {"percent": 91}})
    mock_client.metrics.get_disk_breakdown = AsyncMock(side_effect=NotFoundError("x"))
    mock_client.metrics.list_log_files = AsyncMock(return_value={"files": []})
    mcp, _ = build_mcp(register_metrics_tools)

    result = await mcp.call_tool("termix_diagnose_disk_usage", {"host_id": "1"})
    assert result.structured_content["errors"] == {"mounts": "NotFoundError"}
    assert result.structured_content["disk"]["percent"] == 91


def _response(data: object) -> SimpleNamespace:
    return SimpleNamespace(data=data)


async def test_get_host_status_falls_back_to_host_route(build_mcp, mock_client) -> None:
    mock_client.metrics.get_status = AsyncMock(return_value=None)
    mock_client.hosts._request = AsyncMock(
        return_value=_response({"status": "online", "lastChecked": "x"})
    )
    mcp, _ = build_mcp(register_metrics_tools)

    result = await mcp.call_tool("termix_get_host_status", {"host_id": "1"})
    assert result.structured_content["status"] == "online"
    mock_client.hosts._request.assert_awaited_once_with("GET", "/host/status/1")


async def test_list_host_statuses_falls_back_with_filter(build_mcp, mock_client) -> None:
    mock_client.metrics.list_statuses = AsyncMock(return_value=None)
    mock_client.hosts._request = AsyncMock(return_value=_response({"1": {"status": "online"}}))
    mcp, _ = build_mcp(register_metrics_tools)

    result = await mcp.call_tool("termix_list_host_statuses", {"host_ids": ["1", "2"]})
    assert result.structured_content["1"]["status"] == "online"
    mock_client.hosts._request.assert_awaited_once_with(
        "GET", "/host/status", query={"hostIds": "1,2"}
    )


async def test_list_host_statuses_falls_back_without_filter(build_mcp, mock_client) -> None:
    mock_client.metrics.list_statuses = AsyncMock(return_value=None)
    mock_client.hosts._request = AsyncMock(return_value=_response({"1": {"status": "online"}}))
    mcp, _ = build_mcp(register_metrics_tools)

    await mcp.call_tool("termix_list_host_statuses", {})
    mock_client.hosts._request.assert_awaited_once_with("GET", "/host/status", query=None)


async def test_status_fallback_not_used_when_sdk_returns_data(build_mcp, mock_client) -> None:
    mock_client.metrics.get_status = AsyncMock(return_value={"status": "online"})
    mock_client.metrics.list_statuses = AsyncMock(return_value={"1": {"status": "online"}})
    mock_client.hosts._request = AsyncMock()
    mcp, _ = build_mcp(register_metrics_tools)

    await mcp.call_tool("termix_get_host_status", {"host_id": "1"})
    await mcp.call_tool("termix_list_host_statuses", {})
    mock_client.hosts._request.assert_not_awaited()


@pytest.mark.parametrize("response", [None, _response(None)])
async def test_no_route_left_raises_instead_of_returning_empty(
    build_mcp, mock_client, response
) -> None:
    mock_client.metrics.get_status = AsyncMock(return_value=None)
    mock_client.hosts._request = AsyncMock(return_value=response)
    mcp, _ = build_mcp(register_metrics_tools)

    with pytest.raises(ToolError, match="versao do Termix"):
        await mcp.call_tool("termix_get_host_status", {"host_id": "1"})


@pytest.mark.parametrize(
    ("tool", "service", "method", "path"),
    [
        (
            "termix_get_host_metrics",
            "metrics",
            "get_metrics",
            "/plugin-api/host-metrics/metrics/1",
        ),
        (
            "termix_get_metrics_history",
            "metrics",
            "get_metrics_history",
            "/plugin-api/host-metrics/metrics/history/1",
        ),
        ("termix_get_proxmox_stats", "proxmox_stats", "retrieve", "/plugin-api/proxmox/stats/1"),
    ],
)
async def test_falls_back_to_plugin_route(
    build_mcp, mock_client, tool, service, method, path
) -> None:
    setattr(getattr(mock_client, service), method, AsyncMock(return_value=None))
    mock_client.hosts._request = AsyncMock(return_value=_response({"ok": 1}))
    mcp, _ = build_mcp(register_metrics_tools)

    result = await mcp.call_tool(tool, {"host_id": "1"})
    assert result.structured_content == {"ok": 1}
    mock_client.hosts._request.assert_awaited_once_with("GET", path)


async def test_active_alerts_without_route_raises(build_mcp, mock_client) -> None:
    mock_client.alerts.list = AsyncMock(return_value=None)
    mcp, _ = build_mcp(register_metrics_tools)

    with pytest.raises(ToolError, match="versao do Termix"):
        await mcp.call_tool("termix_list_active_alerts", {})


async def test_diagnose_disk_usage_falls_back_to_plugin_routes(build_mcp, mock_client) -> None:
    for method in ("get_metrics", "get_disk_breakdown", "list_log_files"):
        setattr(mock_client.metrics, method, AsyncMock(return_value=None))
    base = "/plugin-api/host-metrics"
    data = {
        f"{base}/metrics/1": {"disk": {"percent": 91}},
        f"{base}/host-metrics/managers/disk-breakdown/1": {"mounts": [{"mount": "/"}]},
        f"{base}/host-metrics/managers/logs/1/files": {"files": ["/var/log/a"]},
    }
    mock_client.hosts._request = AsyncMock(side_effect=lambda _, path: _response(data[path]))
    mcp, _ = build_mcp(register_metrics_tools)

    result = await mcp.call_tool("termix_diagnose_disk_usage", {"host_id": "1"})
    assert result.structured_content == {
        "disk": {"percent": 91},
        "mounts": [{"mount": "/"}],
        "log_files": {"files": ["/var/log/a"]},
    }
