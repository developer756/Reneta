import contextlib
import re

from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI


class ToolRetriever:
    """Retrieve tools from the tool registry."""

    SERVER_CATEGORY_HINTS = {
        "transcriptomics": {
            "deseq2",
            "rna",
            "rnaseq",
            "bulk",
            "expression",
            "transcript",
        },
        "pathway_enrichment": {
            "fgsea",
            "gsea",
            "clusterprofiler",
            "pathway",
            "go",
            "kegg",
            "reactome",
        },
        "single_cell": {
            "singlecell",
            "single-cell",
            "scanpy",
            "seurat",
            "scvi",
            "cell",
            "neighborhood",
        },
        "genomics": {
            "bwa",
            "gatk",
            "variant",
            "genome",
            "wgs",
            "fastq",
            "alignment",
        },
        "utility": {
            "jq",
            "json",
            "csv",
            "convert",
            "parser",
            "transform",
        },
        "literature": {
            "pubmed",
            "paper",
            "literature",
            "citation",
        },
    }

    def __init__(self):
        pass

    def prompt_based_retrieval(self, query: str, resources: dict, llm=None) -> dict:
        """Use a prompt-based approach to retrieve the most relevant resources for a query.

        Args:
            query: The user's query
            resources: A dictionary with keys 'tools', 'data_lake', 'libraries', and 'know_how',
                      each containing a list of available resources
            llm: Optional LLM instance to use for retrieval (if None, will create a new one)

        Returns:
            A dictionary with the same keys, but containing only the most relevant resources

        """
        # Build prompt sections for available resources
        prompt_sections = []
        prompt_sections.append(f"""
You are an expert biomedical research assistant. Your task is to select the relevant resources to help answer a user's query.

USER QUERY: {query}

Below are the available resources. For each category, select items that are directly or indirectly relevant to answering the query.
Be generous in your selection - include resources that might be useful for the task, even if they're not explicitly mentioned in the query.
It's better to include slightly more resources than to miss potentially useful ones.

AVAILABLE TOOLS:
{self._format_resources_for_prompt(resources.get("tools", []))}

AVAILABLE DATA LAKE ITEMS:
{self._format_resources_for_prompt(resources.get("data_lake", []))}

AVAILABLE SOFTWARE LIBRARIES:
{self._format_resources_for_prompt(resources.get("libraries", []))}""")

        # Add know-how section if available
        if "know_how" in resources and resources["know_how"]:
            prompt_sections.append(f"""
AVAILABLE KNOW-HOW DOCUMENTS (Best Practices & Protocols):
{self._format_resources_for_prompt(resources.get("know_how", []))}""")

        # Build response format based on available categories
        response_format = """
For each category, respond with ONLY the indices of the relevant items in the following format:
TOOLS: [list of indices]
DATA_LAKE: [list of indices]
LIBRARIES: [list of indices]"""

        if "know_how" in resources and resources["know_how"]:
            response_format += "\nKNOW_HOW: [list of indices]"

        response_format += """

For example:
TOOLS: [0, 3, 5, 7, 9]
DATA_LAKE: [1, 2, 4]
LIBRARIES: [0, 2, 4, 5, 8]"""

        if "know_how" in resources and resources["know_how"]:
            response_format += "\nKNOW_HOW: [0, 1]"

        response_format += """

If a category has no relevant items, use an empty list, e.g., DATA_LAKE: []

IMPORTANT GUIDELINES:
1. Be generous but not excessive - aim to include all potentially relevant resources
2. ALWAYS prioritize database tools for general queries - include as many database tools as possible
3. Include all literature search tools
4. For wet lab sequence type of queries, ALWAYS include molecular biology tools
5. For data lake items, include datasets that could provide useful information
6. For libraries, include those that provide functions needed for analysis
7. For know-how documents, include those that provide relevant protocols, best practices, or troubleshooting guidance
8. Don't exclude resources just because they're not explicitly mentioned in the query
9. When in doubt about a database tool or molecular biology tool, include it rather than exclude it
"""

        prompt = "\n".join(prompt_sections) + response_format

        # Use the provided LLM or create a new one
        if llm is None:
            llm = ChatOpenAI(model="gpt-4o")

        # Invoke the LLM
        if hasattr(llm, "invoke"):
            # For LangChain-style LLMs
            response = llm.invoke([HumanMessage(content=prompt)])
            response_content = response.content
        else:
            # For other LLM interfaces
            response_content = str(llm(prompt))

        # Parse the response to extract the selected indices
        selected_indices = self._parse_llm_response(response_content)

        # Get the selected resources
        selected_resources = {
            "tools": [
                resources["tools"][i] for i in selected_indices.get("tools", []) if i < len(resources.get("tools", []))
            ],
            "data_lake": [
                resources["data_lake"][i]
                for i in selected_indices.get("data_lake", [])
                if i < len(resources.get("data_lake", []))
            ],
            "libraries": [
                resources["libraries"][i]
                for i in selected_indices.get("libraries", [])
                if i < len(resources.get("libraries", []))
            ],
        }

        # Add know-how if present
        if "know_how" in resources and resources["know_how"]:
            selected_resources["know_how"] = [
                resources["know_how"][i]
                for i in selected_indices.get("know_how", [])
                if i < len(resources.get("know_how", []))
            ]

        return selected_resources

    def _format_resources_for_prompt(self, resources: list) -> str:
        """Format resources for inclusion in the prompt."""
        formatted = []
        for i, resource in enumerate(resources):
            if isinstance(resource, dict):
                # Handle dictionary format (from tool registry or data lake/libraries with descriptions)
                name = resource.get("name", f"Resource {i}")
                description = resource.get("description", "")
                formatted.append(f"{i}. {name}: {description}")
            elif isinstance(resource, str):
                # Handle string format (simple strings)
                formatted.append(f"{i}. {resource}")
            else:
                # Try to extract name and description from tool objects
                name = getattr(resource, "name", str(resource))
                desc = getattr(resource, "description", "")
                formatted.append(f"{i}. {name}: {desc}")

        return "\n".join(formatted) if formatted else "None available"

    def _parse_llm_response(self, response) -> dict:
        """Parse the LLM response to extract the selected indices.

        Accepts either a plain string or a Responses API-style list of content blocks.
        """
        # Normalize response to string if it's a list of content blocks (Responses API)
        if isinstance(response, list):
            parts = []
            for item in response:
                # LangChain Responses API returns list of dicts like {"type": "text", "text": "..."}
                if isinstance(item, dict):
                    if item.get("type") == "text" and "text" in item:
                        parts.append(str(item.get("text", "")))
                    # If it's a tool_call or other block, ignore for this simple parsing
                elif isinstance(item, str):
                    parts.append(item)
            response = "\n".join([p for p in parts if p])
        elif not isinstance(response, str):
            response = str(response)
        selected_indices = {"tools": [], "data_lake": [], "libraries": [], "know_how": []}

        # Extract indices for each category
        tools_match = re.search(r"TOOLS:\s*\[(.*?)\]", response, re.IGNORECASE)
        if tools_match and tools_match.group(1).strip():
            with contextlib.suppress(ValueError):
                selected_indices["tools"] = [int(idx.strip()) for idx in tools_match.group(1).split(",") if idx.strip()]

        data_lake_match = re.search(r"DATA_LAKE:\s*\[(.*?)\]", response, re.IGNORECASE)
        if data_lake_match and data_lake_match.group(1).strip():
            with contextlib.suppress(ValueError):
                selected_indices["data_lake"] = [
                    int(idx.strip()) for idx in data_lake_match.group(1).split(",") if idx.strip()
                ]

        libraries_match = re.search(r"LIBRARIES:\s*\[(.*?)\]", response, re.IGNORECASE)
        if libraries_match and libraries_match.group(1).strip():
            with contextlib.suppress(ValueError):
                selected_indices["libraries"] = [
                    int(idx.strip()) for idx in libraries_match.group(1).split(",") if idx.strip()
                ]

        # Extract know-how indices
        know_how_match = re.search(r"KNOW[-_]HOW:\s*\[(.*?)\]", response, re.IGNORECASE)
        if know_how_match and know_how_match.group(1).strip():
            with contextlib.suppress(ValueError):
                selected_indices["know_how"] = [
                    int(idx.strip()) for idx in know_how_match.group(1).split(",") if idx.strip()
                ]

        return selected_indices

    def build_mcp_server_entry(self, server_name: str, safe_server_name: str, tools: list, server_meta: dict) -> dict:
        """Build a retrieval document for one MCP server."""
        normalized_tools = []
        for tool in tools:
            if not isinstance(tool, dict):
                continue
            normalized_tools.append(
                {
                    "name": tool.get("name") or tool.get("reneta_name") or "unknown_tool",
                    "description": tool.get("description", ""),
                    "inputSchema": tool.get(
                        "inputSchema",
                        {"properties": tool.get("parameters", {}), "required": []},
                    ),
                }
            )

        combined_text = " ".join(
            [
                server_name,
                safe_server_name,
                server_meta.get("description", ""),
                " ".join(tool.get("name", "") for tool in normalized_tools),
                " ".join(tool.get("description", "") for tool in normalized_tools),
            ]
        )
        tokens = self._tokenize(combined_text)
        category = self._infer_server_category(combined_text, tokens)
        summary = (
            server_meta.get("description")
            or f"MCP server {server_name} with tools: "
            + ", ".join(tool.get("name", "") for tool in normalized_tools[:8])
        ).strip()

        return {
            "name": server_name,
            "safe_name": safe_server_name,
            "module": f"mcp_servers.{safe_server_name}",
            "category": category,
            "summary": summary,
            "keywords": list(tokens)[:40],
            "tools": normalized_tools,
            "tool_names": [tool["name"] for tool in normalized_tools],
            "server_meta": server_meta,
            "score": 0.0,
        }

    def hybrid_server_retrieval(
        self,
        query_context: dict,
        server_entries: list[dict],
        llm=None,
        top_k: int = 8,
        candidate_pool: int = 24,
    ) -> list[dict]:
        """Select relevant MCP servers with lexical scoring plus optional LLM reranking."""
        if not server_entries:
            return []

        scored = []
        for idx, entry in enumerate(server_entries):
            score = self._score_server_entry(query_context, entry)
            enriched = dict(entry)
            enriched["score"] = score
            scored.append((score, idx, enriched))

        scored.sort(key=lambda item: item[0], reverse=True)
        shortlisted = [entry for _, _, entry in scored[: max(top_k, candidate_pool)]]

        selected = self._llm_rerank_servers(query_context, shortlisted, top_k=top_k, llm=llm)
        if selected:
            return selected
        return shortlisted[:top_k]

    def hybrid_tool_selection(
        self,
        query_context: dict,
        tools: list[dict],
        llm=None,
        top_k: int = 12,
    ) -> list[dict]:
        """Select high-signal tools inside a shortlisted MCP server."""
        if len(tools) <= top_k:
            return tools

        scored = []
        for idx, tool in enumerate(tools):
            score = self._score_tool_entry(query_context, tool)
            scored.append((score, idx, tool))
        scored.sort(key=lambda item: item[0], reverse=True)
        shortlisted = [tool for _, _, tool in scored[: max(top_k * 2, top_k)]]

        selected = self._llm_rerank_tools(query_context, shortlisted, top_k=top_k, llm=llm)
        if selected:
            return selected
        return shortlisted[:top_k]

    def _score_server_entry(self, query_context: dict, entry: dict) -> float:
        query_tokens = self._tokenize(self._query_text(query_context))
        if not query_tokens:
            return 0.0

        server_tokens = set(entry.get("keywords", [])) | self._tokenize(entry.get("summary", ""))
        overlap = len(query_tokens & server_tokens)
        score = float(overlap)

        server_name = entry.get("name", "").lower()
        category = entry.get("category", "").lower()

        for hint in query_context.get("server_hints", []):
            hint_l = str(hint).lower()
            if hint_l and hint_l in server_name:
                score += 5.0

        for category_hint in query_context.get("categories", []):
            if str(category_hint).lower() == category:
                score += 3.0

        tool_names = " ".join(entry.get("tool_names", [])).lower()
        for token in query_tokens:
            if token in server_name:
                score += 2.5
            if token in tool_names:
                score += 1.0

        return score

    def _score_tool_entry(self, query_context: dict, tool: dict) -> float:
        query_tokens = self._tokenize(self._query_text(query_context))
        tool_text = " ".join([tool.get("name", ""), tool.get("description", "")])
        tool_tokens = self._tokenize(tool_text)
        overlap = len(query_tokens & tool_tokens)
        score = float(overlap)

        for token in query_tokens:
            if token in tool.get("name", "").lower():
                score += 2.0

        for hint in query_context.get("server_hints", []):
            hint_l = str(hint).lower()
            if hint_l and hint_l in tool_text.lower():
                score += 2.5

        return score

    def _llm_rerank_servers(self, query_context: dict, candidates: list[dict], top_k: int, llm=None) -> list[dict]:
        if llm is None or not candidates:
            return []

        lines = []
        for idx, candidate in enumerate(candidates):
            lines.append(
                f"{idx}. {candidate['name']} | category={candidate.get('category', 'unknown')} | "
                f"tools={', '.join(candidate.get('tool_names', [])[:8])} | summary={candidate.get('summary', '')}"
            )

        prompt = f"""
Select the most relevant MCP servers for this query.

QUERY:
{self._query_text(query_context)}

SERVER CANDIDATES:
{chr(10).join(lines)}

Return ONLY:
SERVERS: [indices]

Choose at most {top_k} servers.
Prefer precise servers over broad but irrelevant ones.
"""
        try:
            response = llm.invoke([HumanMessage(content=prompt)])
            content = response.content if hasattr(response, "content") else str(response)
            text = self._normalize_text(content)
            match = re.search(r"SERVERS:\s*\[(.*?)\]", text, re.IGNORECASE)
            if not match:
                return []
            indices = [int(idx.strip()) for idx in match.group(1).split(",") if idx.strip()]
            return [candidates[idx] for idx in indices if 0 <= idx < len(candidates)]
        except Exception:
            return []

    def _llm_rerank_tools(self, query_context: dict, candidates: list[dict], top_k: int, llm=None) -> list[dict]:
        if llm is None or not candidates:
            return []

        lines = []
        for idx, tool in enumerate(candidates):
            lines.append(f"{idx}. {tool.get('name', 'unknown')}: {tool.get('description', '')}")

        prompt = f"""
Select the most relevant MCP tools for this query.

QUERY:
{self._query_text(query_context)}

TOOL CANDIDATES:
{chr(10).join(lines)}

Return ONLY:
TOOLS: [indices]

Choose at most {top_k} tools.
"""
        try:
            response = llm.invoke([HumanMessage(content=prompt)])
            content = response.content if hasattr(response, "content") else str(response)
            text = self._normalize_text(content)
            match = re.search(r"TOOLS:\s*\[(.*?)\]", text, re.IGNORECASE)
            if not match:
                return []
            indices = [int(idx.strip()) for idx in match.group(1).split(",") if idx.strip()]
            return [candidates[idx] for idx in indices if 0 <= idx < len(candidates)]
        except Exception:
            return []

    def _infer_server_category(self, text: str, tokens: set[str]) -> str:
        lowered = text.lower()
        for category, hints in self.SERVER_CATEGORY_HINTS.items():
            if any(hint in lowered for hint in hints) or tokens.intersection(hints):
                return category
        return "general"

    def _query_text(self, query_context: dict) -> str:
        if not isinstance(query_context, dict):
            return str(query_context)
        return query_context.get("retrieval_query") or query_context.get("rewritten_query") or query_context.get(
            "original_query", ""
        )

    def _tokenize(self, text: str) -> set[str]:
        return {token for token in re.findall(r"[a-zA-Z0-9_\-\.]{3,}", str(text).lower())}

    def _normalize_text(self, content) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    parts.append(str(item.get("text", "")))
                elif isinstance(item, str):
                    parts.append(item)
            return "\n".join([part for part in parts if part])
        return str(content)
