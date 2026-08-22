from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from mcp_registry import GENERATED_ROOT, list_metabolomics_servers


BACKEND_ROOT = Path(__file__).resolve().parent
TOOL2MCP_SCRIPT = (BACKEND_ROOT / "tool2mcp.py").resolve()


def _scmeta_config_file() -> Path:
    return GENERATED_ROOT / "metabolomics_mcp.yaml"


def _find_generated_server(tool_name: str) -> Path | None:
    app_dir = GENERATED_ROOT / f"mcp_{tool_name}" / "app"
    if not app_dir.exists():
        return None

    exact = app_dir / f"{tool_name}_server.py"
    if exact.exists():
        return exact

    for candidate in sorted(app_dir.glob("*_server.py")):
        if candidate.is_file():
            return candidate
    return None


def list_metabolomics_tools() -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = []
    for server in list_metabolomics_servers():
        tools.append(
            {
                "name": server["name"],
                "label": server["display_name"],
                "category": "metabolomics",
                "description": server["description"],
                "available": server["has_server_file"],
                "server_path": server["server_file"],
                "source_label": server["source_label"],
                "featured": server["is_featured"],
            }
        )
    return tools


def generate_scmeta_mcp() -> dict[str, Any]:
    GENERATED_ROOT.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        str(TOOL2MCP_SCRIPT),
        "--name",
        "scmeta",
        "--manual",
        "--help",
        "--run_help_command",
        "True",
        "--output_location",
        str(GENERATED_ROOT),
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)
    generated_server = _find_generated_server("scmeta")
    success = result.returncode == 0 and generated_server is not None

    if success:
        write_metabolomics_mcp_config(["scmeta"])

    return {
        "ok": success,
        "returncode": result.returncode,
        "stdout": result.stdout[-4000:],
        "stderr": result.stderr[-4000:],
        "server_path": str(generated_server) if generated_server else "",
        "config_path": str(_scmeta_config_file()) if _scmeta_config_file().exists() else "",
    }


def write_metabolomics_mcp_config(selected_tools: list[str] | None = None) -> Path:
    available_tools = [
        tool for tool in list_metabolomics_servers() if tool.get("has_server_file")
    ]
    if selected_tools:
        selected = set(selected_tools)
        available_tools = [tool for tool in available_tools if tool["name"] in selected]

    if not available_tools:
        raise FileNotFoundError("Cannot write metabolomics config: no metabolomics server file found.")

    config_path = _scmeta_config_file()
    config_path.parent.mkdir(parents=True, exist_ok=True)

    lines = ["mcp_servers:"]
    for tool in available_tools:
        lines.extend(
            [
                f"  {tool['name']}:",
                "    enabled: true",
                f"    command: [\"{sys.executable}\", \"{tool['server_file']}\"]",
                f"    description: \"{tool['display_name']} MCP server for metabolomics tasks\"",
            ]
        )

    config_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return config_path
