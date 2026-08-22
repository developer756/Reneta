from __future__ import annotations

import copy

from reneta_runtime.graph.schema_extractor import ToolSchemaExtractor
from reneta_runtime.graph.tool_graph import ToolGraph


class GraphRouter:
    """First-pass GraphRAG router over the explicit tool graph."""

    STAGE_ORDER = ["input_acquisition", "preprocessing", "analysis", "downstream", "reporting"]

    def __init__(self, schema_extractor: ToolSchemaExtractor | None = None):
        self.schema_extractor = schema_extractor or ToolSchemaExtractor()

    def route(
        self,
        query_context: dict,
        tool_graph: ToolGraph,
        *,
        retriever=None,
        llm=None,
        top_k_servers: int = 8,
        candidate_pool: int = 24,
        top_k_tools: int = 12,
    ) -> dict:
        if not tool_graph.get_server_names():
            return {"selected_servers": [], "execution_plan": [], "seed_nodes": [], "workflow_subgraph": []}

        query_semantics = self.schema_extractor.infer_query_semantics(query_context)
        seed_nodes = self._find_seed_nodes(query_semantics, tool_graph)
        scored_servers = []
        for server_name in tool_graph.get_server_names():
            score_detail = self._score_server(server_name, query_context, query_semantics, tool_graph)
            if score_detail["score"] <= 0:
                continue
            scored_servers.append(score_detail)

        scored_servers.sort(key=lambda item: item["score"], reverse=True)
        shortlist = scored_servers[: max(top_k_servers, candidate_pool)]

        if retriever is not None and llm is not None and shortlist:
            reranked = retriever._llm_rerank_servers(
                query_context,
                [item["server_entry"] for item in shortlist],
                top_k=top_k_servers,
                llm=llm,
            )
            if reranked:
                reranked_names = [entry["name"] for entry in reranked]
                shortlist = [item for item in shortlist if item["server_name"] in reranked_names]
                shortlist.sort(key=lambda item: reranked_names.index(item["server_name"]))

        selected_servers = []
        for server_detail in shortlist[:top_k_servers]:
            server_entry = copy.deepcopy(server_detail["server_entry"])
            selected_tools = self._select_tools_for_server(
                server_detail["server_name"],
                query_context,
                query_semantics,
                tool_graph,
                retriever=retriever,
                llm=llm,
                top_k_tools=top_k_tools,
            )
            server_entry["tools"] = selected_tools
            server_entry["score"] = server_detail["score"]
            server_entry["graph_reason"] = server_detail["reason"]
            selected_servers.append(server_entry)

        execution_plan = self._build_execution_plan(selected_servers, tool_graph)
        workflow_subgraph = [
            {
                "server": server["name"],
                "tools": [tool.get("name", "") for tool in server.get("tools", [])],
                "category": server.get("category", "general"),
                "score": server.get("score", 0.0),
            }
            for server in selected_servers
        ]
        return {
            "selected_servers": selected_servers,
            "execution_plan": execution_plan,
            "seed_nodes": seed_nodes,
            "workflow_subgraph": workflow_subgraph,
        }

    def _find_seed_nodes(self, query_semantics: dict, tool_graph: ToolGraph) -> list[str]:
        seeds = []
        for capability in query_semantics.get("capabilities", []):
            node_id = f"capability:{capability}"
            if node_id in tool_graph.nodes:
                seeds.append(node_id)
        for datatype in query_semantics.get("datatypes", []):
            node_id = f"datatype:{datatype}"
            if node_id in tool_graph.nodes:
                seeds.append(node_id)
        for stage in query_semantics.get("stages", []):
            node_id = f"stage:{stage}"
            if node_id in tool_graph.nodes:
                seeds.append(node_id)
        return seeds

    def _score_server(self, server_name: str, query_context: dict, query_semantics: dict, tool_graph: ToolGraph) -> dict:
        entry = tool_graph.get_server_entry(server_name) or {}
        semantics = tool_graph.get_server_semantics(server_name)
        score = 0.0
        reasons = []

        query_keywords = set(query_semantics.get("keywords", []))
        server_keywords = set(semantics.get("keywords", []))
        keyword_overlap = query_keywords & server_keywords
        if keyword_overlap:
            score += min(len(keyword_overlap), 8) * 0.6
            reasons.append(f"keyword overlap={', '.join(sorted(list(keyword_overlap))[:6])}")

        query_capabilities = set(query_semantics.get("capabilities", []))
        server_capabilities = set(semantics.get("capabilities", []))
        capability_overlap = query_capabilities & server_capabilities
        if capability_overlap:
            score += len(capability_overlap) * 3.0
            reasons.append(f"capabilities={', '.join(sorted(capability_overlap))}")

        query_datatypes = set(query_semantics.get("datatypes", []))
        server_datatypes = set(semantics.get("datatypes", []))
        datatype_overlap = query_datatypes & server_datatypes
        if datatype_overlap:
            score += len(datatype_overlap) * 2.0
            reasons.append(f"datatypes={', '.join(sorted(datatype_overlap))}")

        query_stages = set(query_semantics.get("stages", []))
        server_stages = set(semantics.get("stages", []))
        stage_overlap = query_stages & server_stages
        if stage_overlap:
            score += len(stage_overlap) * 1.5
            reasons.append(f"stages={', '.join(sorted(stage_overlap))}")

        for hint in query_context.get("server_hints", []):
            hint_l = str(hint).lower()
            if hint_l and (hint_l in server_name.lower() or hint_l in entry.get("summary", "").lower()):
                score += 4.0
                reasons.append(f"server_hint={hint_l}")

        category = str(entry.get("category", "")).lower()
        for category_hint in query_context.get("categories", []):
            if str(category_hint).lower() == category:
                score += 2.0
                reasons.append(f"category={category}")

        tool_bonus = min(len(tool_graph.get_tool_nodes_for_server(server_name)), 6) * 0.15
        score += tool_bonus

        return {
            "server_name": server_name,
            "server_entry": entry,
            "score": score,
            "reason": reasons,
        }

    def _select_tools_for_server(
        self,
        server_name: str,
        query_context: dict,
        query_semantics: dict,
        tool_graph: ToolGraph,
        *,
        retriever=None,
        llm=None,
        top_k_tools: int = 12,
    ) -> list[dict]:
        tools = tool_graph.get_tool_nodes_for_server(server_name)
        if not tools:
            return []

        scored = []
        query_keywords = set(query_semantics.get("keywords", []))
        query_capabilities = set(query_semantics.get("capabilities", []))
        query_datatypes = set(query_semantics.get("datatypes", []))
        query_stages = set(query_semantics.get("stages", []))

        for tool in tools:
            score = 0.0
            tool_keywords = set(tool.get("keywords", []))
            capability_overlap = query_capabilities & set(tool.get("capabilities", []))
            datatype_overlap = query_datatypes & (set(tool.get("consumes", [])) | set(tool.get("produces", [])))
            stage_overlap = query_stages & {tool.get("stage")} if tool.get("stage") else set()

            keyword_overlap = query_keywords & tool_keywords
            score += min(len(keyword_overlap), 6) * 0.5
            score += len(capability_overlap) * 3.0
            score += len(datatype_overlap) * 2.0
            score += len(stage_overlap) * 1.0

            for hint in query_context.get("server_hints", []):
                hint_l = str(hint).lower()
                if hint_l and hint_l in tool.get("text", "").lower():
                    score += 2.5
            scored.append((score, tool))

        scored.sort(key=lambda item: item[0], reverse=True)
        shortlisted = [self._tool_to_runtime_schema(tool) for _, tool in scored[: max(top_k_tools * 2, top_k_tools)]]

        if retriever is not None and llm is not None and len(shortlisted) > top_k_tools:
            reranked = retriever._llm_rerank_tools(query_context, shortlisted, top_k=top_k_tools, llm=llm)
            if reranked:
                return reranked
        return shortlisted[:top_k_tools]

    def _tool_to_runtime_schema(self, tool: dict) -> dict:
        return {
            "name": tool.get("name"),
            "description": tool.get("description", ""),
            "inputSchema": tool.get("inputSchema", {"properties": {}, "required": []}),
        }

    def _build_execution_plan(self, selected_servers: list[dict], tool_graph: ToolGraph) -> list[dict]:
        plan = []
        for server in selected_servers:
            stage_buckets: dict[str, list[str]] = {}
            for tool in tool_graph.get_tool_nodes_for_server(server["name"]):
                if tool.get("name") not in {candidate.get("name") for candidate in server.get("tools", [])}:
                    continue
                stage = tool.get("stage") or "analysis"
                stage_buckets.setdefault(stage, []).append(tool.get("name"))
            for stage in self.STAGE_ORDER:
                if stage in stage_buckets:
                    plan.append({"stage": stage, "server": server["name"], "tools": sorted(stage_buckets[stage])})
        return plan
