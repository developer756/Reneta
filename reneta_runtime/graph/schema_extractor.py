from __future__ import annotations

import re
from collections import Counter


class ToolSchemaExtractor:
    """Infer lightweight graph semantics from MCP/tool metadata."""

    CAPABILITY_PATTERNS = {
        "differential_expression": {"deseq2", "differential", "deg", "edger", "expression"},
        "pathway_enrichment": {"gsea", "fgsea", "clusterprofiler", "enrich", "pathway", "go", "kegg", "reactome"},
        "data_inspection": {"inspect", "summary", "schema", "preview", "describe", "table", "query"},
        "format_conversion": {"convert", "transform", "parse", "merge", "filter", "export"},
        "single_cell_analysis": {"single-cell", "singlecell", "scrna", "scanpy", "seurat", "cluster", "umap"},
        "alignment": {"align", "alignment", "bwa", "star", "map"},
        "variant_calling": {"variant", "vcf", "gatk", "snp", "mutation"},
        "annotation": {"annotate", "annotation", "label", "classify"},
        "visualization": {"plot", "visual", "umap", "tsne", "heatmap", "volcano"},
        "database_search": {"query", "search", "download", "fetch", "database", "geo", "pubmed"},
        "quality_control": {"qc", "quality", "filter", "trim", "clean"},
        "statistics": {"stat", "qvalue", "pvalue", "regression", "test", "significance"},
    }

    DATATYPE_PATTERNS = {
        "anndata": {"anndata", "h5ad"},
        "fastq": {"fastq", "fasta", "reads"},
        "bam": {"bam", "sam"},
        "vcf": {"vcf", "variant"},
        "csv": {"csv", "tsv", "table"},
        "json": {"json"},
        "rds": {"rds", "seurat", "spatial object"},
        "count_matrix": {"count", "counts", "matrix", "raw counts"},
        "de_table": {"differential expression", "deg", "log2fc", "padj", "de table"},
        "ranked_gene_list": {"ranked list", "ranked genes", "prerank", "gene ranking"},
        "gene_list": {"gene list", "genes"},
        "pathway_table": {"pathway", "enrichment", "gsea result"},
        "image": {"png", "pdf", "plot", "figure", "image"},
        "text": {"txt", "text", "markdown", "report", "summary"},
    }

    STAGE_RULES = [
        ("input_acquisition", {"database_search"}),
        ("preprocessing", {"data_inspection", "format_conversion", "quality_control", "alignment"}),
        ("analysis", {"differential_expression", "single_cell_analysis", "variant_calling", "statistics"}),
        ("downstream", {"pathway_enrichment", "annotation"}),
        ("reporting", {"visualization"}),
    ]

    STOPWORDS = {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "using",
        "data",
        "tool",
        "file",
        "files",
        "analysis",
        "result",
        "results",
        "input",
        "output",
    }

    def tokenize(self, text: str) -> set[str]:
        return {
            token
            for token in re.findall(r"[a-z0-9_\-\.]{2,}", (text or "").lower())
            if token not in self.STOPWORDS
        }

    def extract_tool_semantics(self, tool: dict, server_name: str | None = None) -> dict:
        name = str(tool.get("name", ""))
        description = str(tool.get("description", ""))
        params = tool.get("inputSchema", {}).get("properties", {}) or tool.get("parameters", {}) or {}
        param_text = " ".join(
            f"{param_name} {spec.get('type', '')} {spec.get('description', '')}" for param_name, spec in params.items()
        )
        combined = " ".join(part for part in [server_name or "", name, description, param_text] if part)
        tokens = self.tokenize(combined)

        capabilities = self._match_labels(combined, self.CAPABILITY_PATTERNS)
        consumes = self._infer_consumed_types(combined, params)
        produces = self._infer_produced_types(combined, params, capabilities)
        stage = self._infer_stage(capabilities, name, description)

        return {
            "name": name,
            "description": description,
            "keywords": sorted(tokens),
            "capabilities": capabilities,
            "consumes": consumes,
            "produces": produces,
            "stage": stage,
            "text": combined,
        }

    def extract_server_semantics(self, server_entry: dict) -> dict:
        tool_semantics = [
            self.extract_tool_semantics(tool, server_name=server_entry.get("name")) for tool in server_entry.get("tools", [])
        ]
        capability_counts = Counter()
        datatype_counts = Counter()
        stage_counts = Counter()
        keywords: set[str] = self.tokenize(
            " ".join(
                [
                    server_entry.get("name", ""),
                    server_entry.get("summary", ""),
                    " ".join(server_entry.get("keywords", [])),
                ]
            )
        )
        for tool in tool_semantics:
            capability_counts.update(tool["capabilities"])
            datatype_counts.update(tool["consumes"])
            datatype_counts.update(tool["produces"])
            if tool["stage"]:
                stage_counts.update([tool["stage"]])
            keywords.update(tool["keywords"])

        return {
            "capabilities": [item for item, _ in capability_counts.most_common()],
            "datatypes": [item for item, _ in datatype_counts.most_common()],
            "stages": [item for item, _ in stage_counts.most_common()],
            "keywords": sorted(keywords),
            "tool_semantics": tool_semantics,
        }

    def infer_query_semantics(self, query_context: dict) -> dict:
        text_parts = [
            query_context.get("rewritten_query", ""),
            query_context.get("retrieval_query", ""),
            " ".join(query_context.get("subtasks", [])),
            " ".join(query_context.get("keywords", [])),
            " ".join(query_context.get("categories", [])),
        ]
        text = " ".join(part for part in text_parts if part)
        capabilities = self._match_labels(text, self.CAPABILITY_PATTERNS)
        datatypes = self._match_labels(text, self.DATATYPE_PATTERNS)
        stages = self._infer_query_stages(query_context, capabilities)
        return {
            "keywords": sorted(self.tokenize(text)),
            "capabilities": capabilities,
            "datatypes": datatypes,
            "stages": stages,
        }

    def _match_labels(self, text: str, pattern_map: dict[str, set[str]]) -> list[str]:
        lowered = (text or "").lower()
        matched = []
        for label, hints in pattern_map.items():
            if any(hint in lowered for hint in hints):
                matched.append(label)
        return matched

    def _infer_consumed_types(self, text: str, params: dict) -> list[str]:
        lowered = (text or "").lower()
        matched = set(self._match_labels(lowered, self.DATATYPE_PATTERNS))
        for param_name, spec in params.items():
            blob = f"{param_name} {spec.get('description', '')}".lower()
            matched.update(self._match_labels(blob, self.DATATYPE_PATTERNS))
            if any(keyword in param_name.lower() for keyword in ("input", "file", "path", "filename")):
                matched.update(self._match_labels(blob, self.DATATYPE_PATTERNS))
        return sorted(matched)

    def _infer_produced_types(self, text: str, params: dict, capabilities: list[str]) -> list[str]:
        lowered = (text or "").lower()
        produced = set()
        for label, hints in self.DATATYPE_PATTERNS.items():
            if any(hint in lowered for hint in hints) and any(
                marker in lowered for marker in ("save", "write", "export", "output", "generate", "produce")
            ):
                produced.add(label)
        for param_name, spec in params.items():
            blob = f"{param_name} {spec.get('description', '')}".lower()
            if any(keyword in param_name.lower() for keyword in ("output", "save", "dest", "dir")):
                produced.update(self._match_labels(blob, self.DATATYPE_PATTERNS))
        if "pathway_enrichment" in capabilities:
            produced.add("pathway_table")
        if "differential_expression" in capabilities:
            produced.add("de_table")
        if "visualization" in capabilities:
            produced.add("image")
        return sorted(produced)

    def _infer_stage(self, capabilities: list[str], name: str, description: str) -> str:
        lowered = f"{name} {description}".lower()
        if any(token in lowered for token in ("plot", "figure", "visual")):
            return "reporting"
        # Prefer later analytical stages over generic preprocessing hints.
        priority_rules = [
            ("downstream", {"pathway_enrichment", "annotation"}),
            ("analysis", {"differential_expression", "single_cell_analysis", "variant_calling", "statistics"}),
            ("preprocessing", {"data_inspection", "format_conversion", "quality_control", "alignment"}),
            ("input_acquisition", {"database_search"}),
        ]
        for stage, stage_capabilities in priority_rules:
            if any(capability in stage_capabilities for capability in capabilities):
                return stage
        for stage, stage_capabilities in self.STAGE_RULES:
            if any(capability in stage_capabilities for capability in capabilities):
                return stage
        return "analysis"

    def _infer_query_stages(self, query_context: dict, capabilities: list[str]) -> list[str]:
        text = " ".join(query_context.get("subtasks", [])) + " " + query_context.get("rewritten_query", "")
        lowered = text.lower()
        stages = []
        if any(token in lowered for token in ("inspect", "load", "schema", "preview")):
            stages.append("preprocessing")
        if any(token in lowered for token in ("analyze", "differential", "compare", "cluster")):
            stages.append("analysis")
        if any(token in lowered for token in ("gsea", "enrichment", "pathway")):
            stages.append("downstream")
        if any(token in lowered for token in ("summarize", "report", "save plot", "visualize")):
            stages.append("reporting")
        if not stages:
            for stage, stage_capabilities in self.STAGE_RULES:
                if any(capability in stage_capabilities for capability in capabilities):
                    stages.append(stage)
        return stages
