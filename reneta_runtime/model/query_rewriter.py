import json
import re

from langchain_core.messages import HumanMessage


class QueryRewriter:
    """Rewrite vague user queries into a retrieval-friendly task description."""

    STOPWORDS = {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "how",
        "i",
        "in",
        "into",
        "is",
        "it",
        "me",
        "of",
        "on",
        "or",
        "our",
        "please",
        "show",
        "that",
        "the",
        "their",
        "this",
        "to",
        "use",
        "using",
        "want",
        "we",
        "what",
        "with",
    }

    CATEGORY_KEYWORDS = {
        "transcriptomics": {
            "rna",
            "rna-seq",
            "bulk",
            "differential",
            "expression",
            "deseq2",
            "counts",
            "gene",
        },
        "single_cell": {
            "single-cell",
            "singlecell",
            "scrna",
            "scanpy",
            "seurat",
            "cell",
            "cluster",
        },
        "genomics": {
            "genome",
            "variant",
            "vcf",
            "alignment",
            "bwa",
            "gatk",
            "wgs",
            "dna",
        },
        "pathway_enrichment": {
            "gsea",
            "enrichment",
            "pathway",
            "go",
            "kegg",
            "fgsea",
            "clusterprofiler",
        },
        "statistics": {
            "statistics",
            "test",
            "pvalue",
            "qvalue",
            "regression",
            "significance",
        },
        "literature": {
            "paper",
            "literature",
            "pubmed",
            "publication",
            "article",
            "citation",
        },
        "utility": {
            "json",
            "csv",
            "table",
            "parse",
            "transform",
            "filter",
            "convert",
            "merge",
        },
    }

    def rewrite(self, query: str, llm=None) -> dict:
        fallback = self._build_fallback(query)
        if llm is None:
            return fallback

        prompt = f"""
You rewrite vague biomedical analysis requests into a retrieval-friendly task specification.

Return ONLY valid JSON with these keys:
- task_summary: short sentence
- rewritten_query: one concise retrieval-oriented query
- subtasks: list of concrete steps
- keywords: list of important terms
- server_hints: list of likely tool or server names if implied
- categories: list of analysis categories
- input_requirements: list of required data/input hints
- output_requirements: list of expected outputs
- constraints: list of runtime, environment, or quality constraints
- ambiguities: list of unresolved ambiguities

Rules:
- Preserve the user's intent.
- Expand vague requests into concrete analysis wording.
- Mention likely computational steps instead of conversational phrasing.
- Keep lists short and high-signal.

USER QUERY:
{query}
"""

        try:
            response = llm.invoke([HumanMessage(content=prompt)])
            content = self._extract_text(response.content)
            parsed = self._parse_json(content)
            if parsed:
                merged = self._merge_with_fallback(fallback, parsed)
                merged["retrieval_query"] = self._compose_retrieval_query(merged)
                return merged
        except Exception:
            pass

        return fallback

    def _build_fallback(self, query: str) -> dict:
        keywords = self._extract_keywords(query)
        categories = self._infer_categories(keywords, query)
        server_hints = self._infer_server_hints(keywords, query)
        subtasks = self._infer_subtasks(query, categories)

        payload = {
            "original_query": query,
            "task_summary": query.strip(),
            "rewritten_query": query.strip(),
            "subtasks": subtasks,
            "keywords": keywords[:12],
            "server_hints": server_hints[:10],
            "categories": categories[:8],
            "input_requirements": [],
            "output_requirements": [],
            "constraints": [],
            "ambiguities": [],
        }
        payload["retrieval_query"] = self._compose_retrieval_query(payload)
        return payload

    def _merge_with_fallback(self, fallback: dict, parsed: dict) -> dict:
        merged = dict(fallback)
        for key in (
            "task_summary",
            "rewritten_query",
            "subtasks",
            "keywords",
            "server_hints",
            "categories",
            "input_requirements",
            "output_requirements",
            "constraints",
            "ambiguities",
        ):
            value = parsed.get(key)
            if isinstance(value, list):
                merged[key] = [str(item).strip() for item in value if str(item).strip()]
            elif isinstance(value, str) and value.strip():
                merged[key] = value.strip()

        merged["keywords"] = self._merge_lists(merged.get("keywords", []), fallback.get("keywords", []), limit=14)
        merged["server_hints"] = self._merge_lists(
            merged.get("server_hints", []), fallback.get("server_hints", []), limit=10
        )
        merged["categories"] = self._merge_lists(
            merged.get("categories", []), fallback.get("categories", []), limit=8
        )
        return merged

    def _compose_retrieval_query(self, payload: dict) -> str:
        parts = [
            payload.get("rewritten_query", ""),
            payload.get("task_summary", ""),
            " ".join(payload.get("categories", [])),
            " ".join(payload.get("keywords", [])),
            " ".join(payload.get("server_hints", [])),
            " ".join(payload.get("subtasks", [])),
        ]
        return " | ".join([part for part in parts if part]).strip()

    def _extract_keywords(self, query: str) -> list[str]:
        tokens = re.findall(r"[A-Za-z0-9_\-\.]{3,}", query.lower())
        keywords = []
        seen = set()
        for token in tokens:
            if token in self.STOPWORDS:
                continue
            if token not in seen:
                seen.add(token)
                keywords.append(token)
        return keywords

    def _infer_categories(self, keywords: list[str], query: str) -> list[str]:
        text = f"{query.lower()} {' '.join(keywords)}"
        categories = []
        for category, hints in self.CATEGORY_KEYWORDS.items():
            if any(hint in text for hint in hints):
                categories.append(category)
        return categories or ["general_biomedical_analysis"]

    def _infer_server_hints(self, keywords: list[str], query: str) -> list[str]:
        text = f"{query.lower()} {' '.join(keywords)}"
        hints = []
        known = {
            "deseq2": {"differential", "expression", "rna", "rna-seq", "counts", "deseq2"},
            "fgsea": {"gsea", "fgsea", "enrichment", "ranked"},
            "clusterprofiler": {"go", "kegg", "clusterprofiler", "pathway", "enrichment"},
            "qvalue": {"qvalue", "fdr", "adjusted", "pvalue"},
            "jq": {"json", "jq", "filter", "transform"},
            "bwa": {"bwa", "alignment", "fastq", "genome"},
            "gatk": {"gatk", "variant", "vcf", "germline", "somatic"},
            "scvi": {"scvi", "single-cell", "singlecell", "latent", "integration"},
        }
        for name, patterns in known.items():
            if any(pattern in text for pattern in patterns):
                hints.append(name)
        return hints

    def _infer_subtasks(self, query: str, categories: list[str]) -> list[str]:
        text = query.lower()
        steps = []
        if "transcriptomics" in categories:
            steps.extend(
                [
                    "load count or expression matrix",
                    "run differential expression analysis",
                ]
            )
        if "pathway_enrichment" in categories:
            steps.extend(
                [
                    "rank genes or features",
                    "run pathway or gene set enrichment",
                ]
            )
        if "genomics" in categories:
            steps.extend(
                [
                    "prepare reads or aligned files",
                    "run alignment or variant calling workflow",
                ]
            )
        if "single_cell" in categories:
            steps.extend(
                [
                    "load annotated single-cell object",
                    "perform clustering or annotation workflow",
                ]
            )
        if "literature" in categories or "paper" in text:
            steps.append("retrieve literature or metadata relevant to the study")
        return self._merge_lists(steps, [], limit=8)

    def _extract_text(self, response_content) -> str:
        if isinstance(response_content, str):
            return response_content
        if isinstance(response_content, list):
            parts = []
            for item in response_content:
                if isinstance(item, dict) and item.get("type") == "text":
                    parts.append(str(item.get("text", "")))
                elif isinstance(item, str):
                    parts.append(item)
            return "\n".join([part for part in parts if part])
        return str(response_content)

    def _parse_json(self, text: str) -> dict | None:
        text = text.strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"\{[\s\S]*\}", text)
            if not match:
                return None
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                return None

    def _merge_lists(self, primary: list[str], secondary: list[str], limit: int) -> list[str]:
        merged = []
        seen = set()
        for item in list(primary) + list(secondary):
            normalized = str(item).strip()
            lowered = normalized.lower()
            if not normalized or lowered in seen:
                continue
            seen.add(lowered)
            merged.append(normalized)
            if len(merged) >= limit:
                break
        return merged
