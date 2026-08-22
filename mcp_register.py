#!/usr/bin/env python3
from __future__ import annotations

import json
import os
from pathlib import Path

from reneta_runtime.agent import A1


PROJECT_ROOT = Path(__file__).resolve().parent
MCP_ROOT = PROJECT_ROOT / "reneta_web" / "backend" / "data" / "mcp_generated"
CONFIG_PATH = PROJECT_ROOT / "reneta_mcp_smoke_config_shim.yaml"

# Keep the smoke config aligned with the MCP servers distributed in this repository.
SELECTED_SERVERS = [
    "esm2_sequence_scoring",
    "protein_resources",
    "proteinmpnn_design",
    "scrna_analysis",
    "virtual_lab_gateway",
]


def find_server_script(server_name: str) -> Path:
    server_dir = MCP_ROOT / f"mcp_{server_name}" / "app"
    shim_candidates = sorted(server_dir.glob("*_shim_server.py"))
    if shim_candidates:
        return shim_candidates[0].resolve()

    raw_candidates = sorted(
        candidate
        for candidate in server_dir.glob("*_server.py")
        if not candidate.name.endswith("_shim_server.py")
    )
    if raw_candidates:
        return raw_candidates[0].resolve()

    raise FileNotFoundError(f"No MCP server script found for {server_name}: {server_dir}")


def write_smoke_config(selected_servers: list[str]) -> Path:
    lines = [
        "# Auto-generated smoke-test MCP config",
        "",
        "mcp_servers:",
    ]
    python_cmd = os.getenv("RENETA_MCP_PYTHON", os.sys.executable)

    for server_name in selected_servers:
        server_script = find_server_script(server_name)
        lines.extend(
            [
                f"  {server_name}:",
                "    enabled: true",
                f'    command: ["{python_cmd}", "{server_script}"]',
                f'    description: "Smoke-test MCP server for {server_name}"',
            ]
        )

    CONFIG_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return CONFIG_PATH


def build_agent() -> A1:
    # The smoke tests below directly call MCP tool wrappers, so a real LLM key is
    # only needed if you later switch this script back to agent.go(...).
    api_key = os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY") or "EMPTY"
    base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
    model = os.getenv("DEEPSEEK_MODEL_NAME", "deepseek-chat")

    return A1(
        path="./data",
        llm=model,
        source="Custom",
        base_url=base_url,
        api_key=api_key,
        expected_data_lake_files=[],
    )


def run_smoke_tests(agent: A1) -> list[dict]:
    test_cases = [
        {
            "tool_name": "get_virtual_lab_gateway_status",
            "task": "Read the virtual laboratory gateway status.",
            "kwargs": {},
        },
        {
            "tool_name": "get_scrna_marker_reference",
            "task": "Read the built-in single-cell marker reference.",
            "kwargs": {},
        },
        {
            "tool_name": "search_uniprot_scaffolds",
            "task": "Search public UniProt scaffolds for PETase.",
            "kwargs": {"query": "PETase", "limit": 3},
        },
    ]

    results: list[dict] = []
    for case in test_cases:
        tool_name = case["tool_name"]
        wrapper = agent.get_custom_tool(tool_name)
        if wrapper is None:
            results.append(
                {
                    "tool_name": tool_name,
                    "task": case["task"],
                    "status": "not_registered",
                    "detail": "Tool wrapper not found after MCP registration.",
                }
            )
            continue

        try:
            tool_result = wrapper(**case["kwargs"])
            results.append(
                {
                    "tool_name": tool_name,
                    "task": case["task"],
                    "status": "called",
                    "detail": tool_result,
                }
            )
        except Exception as exc:  # pragma: no cover - smoke test reporting
            results.append(
                {
                    "tool_name": tool_name,
                    "task": case["task"],
                    "status": "call_failed",
                    "detail": str(exc),
                }
            )

    return results


def run_reneta_real_task(agent: A1) -> str:
    query = (
        "Use MCP tool get_virtual_lab_gateway_status to inspect the laboratory gateway. "
        "Report the gateway status, connected instrument count, and available commands."
    )
    _, final_answer = agent.go(query)
    return final_answer


def main() -> None:
    config_path = write_smoke_config(SELECTED_SERVERS)
    print(f"Smoke-test config written to: {config_path}")

    agent = build_agent()
    agent.add_mcp(config_path=str(config_path))

    registered_tools = sorted(agent.list_custom_tools())
    print("\n===== REGISTERED MCP TOOLS =====")
    for tool_name in registered_tools:
        print(tool_name)

    print("\n===== SMOKE TEST RESULTS =====")
    for result in run_smoke_tests(agent):
        print(json.dumps(result, ensure_ascii=False, indent=2))

    print("\n===== STRATA_BIO_OS REAL TASK (MCP-DRIVEN) =====")
    try:
        final_answer = run_reneta_real_task(agent)
        print(final_answer)
    except Exception as exc:  # pragma: no cover - runtime integration reporting
        print(f"Reneta real-task run failed: {exc}")


if __name__ == "__main__":
    main()
