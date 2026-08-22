from __future__ import annotations

import copy
import re
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from reneta_runtime.graph import GraphRouter, ToolGraph, ToolSchemaExtractor


def build_test_catalog(config_path: Path) -> None:
    payload = {
        "mcp_servers": {
            "bioconductor-deseq2": {
                "enabled": True,
                "description": "Differential expression analysis for bulk RNA-seq count matrix using DESeq2.",
                "command": ["python", "fake_deseq2_server.py"],
                "tools": [
                    {
                        "name": "run_deseq2",
                        "description": "Run DESeq2 differential expression on a count matrix and save a DE table.",
                        "inputSchema": {
                            "properties": {
                                "counts_path": {"type": "string", "description": "Input count matrix CSV file"},
                                "metadata_path": {"type": "string", "description": "Sample metadata table"},
                                "output_path": {"type": "string", "description": "Output DE results CSV file"},
                            },
                            "required": ["counts_path", "metadata_path"],
                        },
                    },
                    {
                        "name": "inspect_counts",
                        "description": "Preview count matrix dimensions and summarize samples before analysis.",
                        "inputSchema": {
                            "properties": {
                                "counts_path": {"type": "string", "description": "Input count matrix CSV file"},
                            },
                            "required": ["counts_path"],
                        },
                    },
                ],
            },
            "bioconductor-fgsea": {
                "enabled": True,
                "description": "GSEA and pathway enrichment analysis from ranked genes with fgsea.",
                "command": ["python", "fake_fgsea_server.py"],
                "tools": [
                    {
                        "name": "run_fgsea",
                        "description": "Run FGSEA pathway enrichment from a ranked gene list and save pathway results.",
                        "inputSchema": {
                            "properties": {
                                "ranked_list_path": {"type": "string", "description": "Ranked gene list TXT file"},
                                "output_path": {"type": "string", "description": "Output pathway enrichment CSV file"},
                            },
                            "required": ["ranked_list_path"],
                        },
                    }
                ],
            },
            "jq": {
                "enabled": True,
                "description": "Inspect and transform JSON and CSV files for lightweight preprocessing.",
                "command": ["python", "fake_jq_server.py"],
                "tools": [
                    {
                        "name": "jq_filter",
                        "description": "Filter JSON records and export a simplified file.",
                        "inputSchema": {
                            "properties": {
                                "input_path": {"type": "string", "description": "Input JSON file"},
                                "filter": {"type": "string", "description": "jq-style filter expression"},
                            },
                            "required": ["input_path", "filter"],
                        },
                    }
                ],
            },
        }
    }
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")


class SimpleRetriever:
    """Dependency-light retriever shim for smoke tests."""

    def build_mcp_server_entry(self, server_name: str, safe_server_name: str, tools: list[dict], server_meta: dict) -> dict:
        text = " ".join(
            [
                server_name,
                safe_server_name,
                server_meta.get("description", ""),
                " ".join(tool.get("name", "") for tool in tools),
                " ".join(tool.get("description", "") for tool in tools),
            ]
        ).lower()
        if any(token in text for token in ("deseq2", "bulk", "rnaseq", "expression")):
            category = "transcriptomics"
        elif any(token in text for token in ("fgsea", "gsea", "pathway", "reactome", "kegg")):
            category = "pathway_enrichment"
        else:
            category = "utility"

        tokens = re.findall(r"[a-z0-9_\-\.]{2,}", text)
        return {
            "name": server_name,
            "safe_name": safe_server_name,
            "module": f"mcp_servers.{safe_server_name}",
            "category": category,
            "summary": server_meta.get("description", "").strip(),
            "keywords": tokens[:40],
            "tools": tools,
            "tool_names": [tool["name"] for tool in tools],
            "server_meta": server_meta,
            "score": 0.0,
        }


class LightweightA1Harness:
    """Minimal harness that mirrors the new graph-routing registration path."""

    def __init__(self, work_dir: Path):
        self.path = str(work_dir)
        self.dynamic_mcp_registration = True
        self._mcp_server_catalog: dict[str, dict] = {}
        self._registered_mcp_servers: set[str] = set()
        self._dynamic_mcp_config_paths: list[str] = []
        self._fake_added_mcp_configs: list[str] = []
        self.last_graph_route: dict = {}
        self.schema_extractor = ToolSchemaExtractor()
        self.tool_graph = ToolGraph(schema_extractor=self.schema_extractor)
        self.graph_router = GraphRouter(schema_extractor=self.schema_extractor)
        self.retriever = SimpleRetriever()
        self.llm = None
        self.mcp_server_top_k = 3
        self.mcp_tool_top_k = 4
        self.mcp_server_candidate_pool = 6

    def add_mcp(self, config_path: str | Path) -> None:
        self._fake_added_mcp_configs.append(str(config_path))

    def _load_mcp_tool_metadata(self, server_meta: dict) -> list[dict]:
        return server_meta.get("tools", [])

    def attach_mcp_catalog(self, config_path: Path) -> list[dict]:
        cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        mcp_servers = cfg.get("mcp_servers", {})
        catalog_entries = []
        for server_name, server_meta in mcp_servers.items():
            if not server_meta.get("enabled", True):
                continue
            safe_server_name = re.sub(r"[^0-9a-zA-Z_]", "_", server_name)
            tools = self._load_mcp_tool_metadata(server_meta)
            entry = self.retriever.build_mcp_server_entry(
                server_name=server_name,
                safe_server_name=safe_server_name,
                tools=tools,
                server_meta=server_meta,
            )
            entry["config_path"] = str(config_path)
            self._mcp_server_catalog[server_name] = entry
            catalog_entries.append(entry)

        self.tool_graph.build_from_server_entries(list(self._mcp_server_catalog.values()))
        return catalog_entries

    def _write_runtime_mcp_config(self, selected_servers: list[dict]) -> Path:
        runtime_root = Path(self.path) / "runtime_mcp_configs"
        runtime_root.mkdir(parents=True, exist_ok=True)

        payload = {"mcp_servers": {}}
        for server in selected_servers:
            server_meta = copy.deepcopy(server.get("server_meta", {}))
            if server.get("tools"):
                server_meta["tools"] = server["tools"]
            payload["mcp_servers"][server["name"]] = server_meta

        temp_path = runtime_root / f"runtime_mcp_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.yaml"
        temp_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
        return temp_path

    def register_relevant_mcp_servers(self, _prompt: str, query_context: dict) -> list[dict]:
        if not self.dynamic_mcp_registration or not self._mcp_server_catalog:
            return []

        route_result = self.graph_router.route(
            query_context=query_context,
            tool_graph=self.tool_graph,
            retriever=None,
            llm=None,
            top_k_servers=self.mcp_server_top_k,
            candidate_pool=self.mcp_server_candidate_pool,
            top_k_tools=self.mcp_tool_top_k,
        )
        selected_servers = route_result.get("selected_servers", [])
        self.last_graph_route = route_result

        to_register = []
        for server in selected_servers:
            if server["name"] not in self._registered_mcp_servers:
                to_register.append(copy.deepcopy(server))

        if not to_register:
            return selected_servers

        temp_config_path = self._write_runtime_mcp_config(to_register)
        self.add_mcp(temp_config_path)
        self._dynamic_mcp_config_paths.append(str(temp_config_path))
        self._registered_mcp_servers.update(server["name"] for server in to_register)
        return selected_servers


class GraphRouterSmokeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work_dir = Path(self.temp_dir.name)
        self.catalog_path = self.work_dir / "test_mcp_catalog.yaml"
        build_test_catalog(self.catalog_path)
        self.agent = LightweightA1Harness(self.work_dir)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_a1_source_contains_graph_router_wiring(self) -> None:
        source_path = PROJECT_ROOT / "reneta_runtime" / "agent" / "a1.py"
        source = source_path.read_text(encoding="utf-8")

        self.assertIn("from reneta_runtime.graph import GraphRouter, ToolGraph, ToolSchemaExtractor", source)
        self.assertIn("self.tool_graph.build_from_server_entries", source)
        self.assertIn("route_result = self.graph_router.route(", source)
        self.assertIn("self.last_graph_route = route_result", source)

    def test_attach_catalog_builds_tool_graph(self) -> None:
        entries = self.agent.attach_mcp_catalog(self.catalog_path)

        self.assertEqual(len(entries), 3)
        self.assertIn("bioconductor-deseq2", self.agent._mcp_server_catalog)
        self.assertIn("bioconductor-fgsea", self.agent._mcp_server_catalog)
        self.assertIn("server:bioconductor-deseq2", self.agent.tool_graph.nodes)
        self.assertIn("capability:differential_expression", self.agent.tool_graph.nodes)
        self.assertIn("datatype:de_table", self.agent.tool_graph.nodes)

    def test_graph_router_selects_relevant_servers_and_writes_runtime_config(self) -> None:
        self.agent.attach_mcp_catalog(self.catalog_path)
        query_context = {
            "task_summary": "Reproduce differential expression and pathway enrichment for a bulk RNA-seq dataset.",
            "rewritten_query": (
                "Load a count matrix, inspect the data, run DESeq2 differential expression, "
                "then run FGSEA pathway enrichment from the ranked genes."
            ),
            "retrieval_query": "bulk rnaseq deseq2 differential expression fgsea pathway enrichment count matrix",
            "subtasks": [
                "inspect count matrix",
                "run differential expression",
                "run gsea pathway enrichment",
            ],
            "keywords": ["deseq2", "fgsea", "gsea", "count matrix", "differential expression", "pathway"],
            "server_hints": ["deseq2", "fgsea"],
            "categories": ["transcriptomics", "pathway_enrichment"],
        }

        selected = self.agent.register_relevant_mcp_servers("Run differential expression and pathway enrichment.", query_context)

        selected_names = {server["name"] for server in selected}
        self.assertIn("bioconductor-deseq2", selected_names)
        self.assertIn("bioconductor-fgsea", selected_names)
        self.assertTrue(self.agent._fake_added_mcp_configs)
        self.assertTrue(self.agent.last_graph_route["selected_servers"])
        self.assertTrue(self.agent.last_graph_route["seed_nodes"])
        self.assertTrue(self.agent.last_graph_route["execution_plan"])

        runtime_config_path = Path(self.agent._fake_added_mcp_configs[-1])
        self.assertTrue(runtime_config_path.exists())

        runtime_config = yaml.safe_load(runtime_config_path.read_text(encoding="utf-8"))
        runtime_servers = runtime_config["mcp_servers"]
        self.assertIn("bioconductor-deseq2", runtime_servers)
        self.assertIn("bioconductor-fgsea", runtime_servers)
        self.assertTrue(runtime_servers["bioconductor-deseq2"]["tools"])
        self.assertTrue(runtime_servers["bioconductor-fgsea"]["tools"])

        plan_stages = {step["stage"] for step in self.agent.last_graph_route["execution_plan"]}
        self.assertIn("analysis", plan_stages)
        self.assertIn("downstream", plan_stages)


if __name__ == "__main__":
    unittest.main(verbosity=2)
