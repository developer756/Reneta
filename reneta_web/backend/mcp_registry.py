from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any


BACKEND_ROOT = Path(__file__).resolve().parent
STRATA_ENGINE_ROOT = BACKEND_ROOT.parents[1] if len(BACKEND_ROOT.parents) > 1 else BACKEND_ROOT
PROJECTS_ROOT = BACKEND_ROOT.parents[2] if len(BACKEND_ROOT.parents) > 2 else BACKEND_ROOT
GENERATED_ROOT = (BACKEND_ROOT / "data" / "mcp_generated").resolve()
HELP_DOCS_ROOT = (BACKEND_ROOT / "data" / "merged_prefer_help_txt").resolve()
LEGACY_HELP_DOCS_ROOT = (
    PROJECTS_ROOT
    / "BioScientist"
    / "agent_system"
    / "toolbase"
    / "output"
    / "help_docs"
    / "merged_prefer_help_txt"
).resolve()
HELP_BATCH_ROOT = (
    PROJECTS_ROOT
    / "BioScientist"
    / "agent_system"
    / "toolbase"
    / "mcp_batch_from_help_txt"
).resolve()
MANUAL_BATCH_ROOT = (
    PROJECTS_ROOT
    / "BioScientist"
    / "agent_system"
    / "toolbase"
    / "mcp_batch_from_manual_txt"
).resolve()

DISCOVERY_ROOTS = [
    {
        "id": "generated",
        "label": "Reneta Generated",
        "path": GENERATED_ROOT,
        "priority": 0,
    },
    {
        "id": "help_batch",
        "label": "BioScientist Help Batch",
        "path": HELP_BATCH_ROOT,
        "priority": 1,
    },
    {
        "id": "manual_batch",
        "label": "BioScientist Manual Batch",
        "path": MANUAL_BATCH_ROOT,
        "priority": 2,
    },
]

CATEGORY_SPECS = [
    (
        "featured-metabolomics",
        "Featured",
        "Metabolomics",
        True,
        [
            "metabol",
            "lipid",
            "scmeta",
            "escher",
            "metaphlan",
            "metabolomicsworkbenchr",
        ],
    ),
    (
        "single-cell-spatial",
        "Single Cell",
        "Single Cell & Spatial",
        False,
        [
            "singlecell",
            "scanpy",
            "scvelo",
            "scvis",
            "scarches",
            "sccaf",
            "scelvis",
            "scpred",
            "sccell",
            "scrna",
            "seurat",
            "signac",
            "cellrank",
            "celltypist",
            "cellid",
            "cellmigration",
            "infercnv",
            "spatial",
            "visium",
            "xenium",
            "decontx",
            "tenx",
            "echidna",
            "seacells",
            "talon",
            "spapros",
            "sopa",
            "standr",
            "ggspavis",
            "lisaclust",
            "hoodscanr",
            "cardspa",
            "concordexr",
            "scmageck",
            "spaniel",
            "nebulosa",
            "clustifyr",
            "mosim",
            "scrnaseq",
            "singlecellmultimodal",
        ],
    ),
    (
        "sequencing-alignment",
        "Sequencing",
        "Sequencing, Alignment & Assembly",
        False,
        [
            "fastq",
            "fastp",
            "fastani",
            "fasttree",
            "fastdtw",
            "trimmomatic",
            "seqtk",
            "seqfu",
            "sortmerna",
            "bwa",
            "bowtie",
            "hisat",
            "minimap",
            "blast",
            "flye",
            "abyss",
            "mummer",
            "ngmlr",
            "gmap",
            "gffread",
            "gffutils",
            "samtools",
            "sambamba",
            "samblaster",
            "subread",
            "kallisto",
            "rsem",
            "portcullis",
            "muscle",
            "clustal",
            "famsa",
            "parasail",
            "checkm",
            "assembly",
            "f5c",
            "medaka",
            "stacks",
            "tabix",
            "bbmap",
            "bamtools",
            "bedtools",
            "bedops",
            "circos",
            "augustus",
            "aragorn",
            "barrnap",
            "abundancebin",
            "abricate",
            "dnaio",
            "ucsc-",
            "ena-webin",
            "eva-sub",
            "ncbi-vdb",
            "csvtk",
            "bioawk",
            "coreutils",
        ],
    ),
    (
        "variants-genomics",
        "Genomics",
        "Variants, Genomics & Annotation",
        False,
        [
            "vcf",
            "bcf",
            "variant",
            "delly",
            "whatshap",
            "snpsift",
            "picard",
            "gatk",
            "sentieon",
            "crispresso",
            "dnacopy",
            "genome",
            "annotation",
            "biomart",
            "ensembldb",
            "go.db",
            "org.",
            "kegg",
            "geneplotter",
            "genefilter",
            "iranges",
            "rtracklayer",
            "rsamtools",
            "rhtslib",
            "rhdf5",
            "rhdf5filters",
            "genomicalignments",
            "genomicfeatures",
            "genomeinfodb",
            "bsgenome",
            "xvector",
            "zlibbioc",
            "shortread",
            "variantannotation",
        ],
    ),
    (
        "transcriptomics-expression",
        "Transcriptomics",
        "Transcriptomics & Expression",
        False,
        [
            "deseq",
            "edger",
            "limma",
            "gsva",
            "tximport",
            "scran",
            "glmgampoi",
            "ancombc",
            "speckle",
            "mia",
            "poem",
            "summarizedexperiment",
            "scaledmatrix",
            "matrixgenerics",
            "statial",
            "scrnasim",
            "deblur",
            "doubletdetection",
            "deconvobuddies",
            "decipher",
            "decoupler",
        ],
    ),
    (
        "proteomics",
        "Proteomics",
        "Proteomics",
        False,
        [
            "proteom",
            "peptide",
            "maxquant",
            "sage-proteomics",
            "msproteomicstools",
            "searchgui",
            "peptide-shaker",
            "proteomicsannotationhubdata",
            "rforproteomics",
            "protgenerics",
        ],
    ),
    (
        "phylogeny-comparative",
        "Comparative",
        "Phylogeny, Comparative & Taxonomy",
        False,
        [
            "tree",
            "phylo",
            "ortho",
            "rscape",
            "viennarna",
            "anarci",
            "pangolearn",
            "unifrac",
            "dendro",
            "mash",
            "paml",
            "last",
            "diamond",
            "orthofinder",
            "opticlust",
            "constellations",
        ],
    ),
]


def _humanize_tool_name(tool_name: str) -> str:
    chunks = re.split(r"[-_.]+", tool_name)
    return " ".join(chunk.upper() if len(chunk) <= 4 else chunk.capitalize() for chunk in chunks if chunk)


def _compact_text(value: str, limit: int = 480) -> str:
    compacted = re.sub(r"\s+", " ", value or "").strip()
    if len(compacted) <= limit:
        return compacted
    return f"{compacted[: limit - 3].rstrip()}..."


def _extract_help_metadata(lines: list[str], key: str) -> str:
    prefix = f"{key}:"
    for line in lines:
        if line.startswith(prefix):
            return line[len(prefix) :].strip()
    return ""


def _extract_help_excerpt(lines: list[str], command_index: int) -> str:
    excerpt_lines: list[str] = []
    for line in lines[command_index + 1 :]:
        stripped = line.strip()
        if not stripped or stripped.startswith("[rc="):
            continue
        if stripped.startswith("## "):
            break
        excerpt_lines.append(stripped)
        if len(excerpt_lines) >= 6:
            break
    return "\n".join(excerpt_lines)


def _candidate_help_doc_paths(tool_name: str) -> list[Path]:
    variants = [
        tool_name,
        tool_name.replace("_", "-"),
        tool_name.replace("-", "_"),
    ]
    seen: set[str] = set()
    ordered_variants: list[str] = []
    for variant in variants:
        if variant in seen:
            continue
        seen.add(variant)
        ordered_variants.append(variant)

    paths: list[Path] = []
    for root in [HELP_DOCS_ROOT, LEGACY_HELP_DOCS_ROOT]:
        for variant in ordered_variants:
            candidate = root / f"{variant}.txt"
            if candidate not in paths:
                paths.append(candidate)
    return paths


def _fallback_help_description(lines: list[str], command_index: int) -> str:
    excerpt = _extract_help_excerpt(lines, command_index)
    if excerpt:
        return _compact_text(excerpt)

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(("# ", "## ", "$ ", "[rc=")):
            continue
        if ":" in stripped:
            continue
        return _compact_text(stripped)
    return ""


def _read_help_doc(tool_name: str) -> dict[str, str]:
    help_doc_path = next((path for path in _candidate_help_doc_paths(tool_name) if path.exists()), None)
    if help_doc_path is None:
        return {
            "help_doc_path": "",
            "help_summary": "",
            "help_description": "",
            "help_command": "",
            "help_excerpt": "",
        }

    text = help_doc_path.read_text(encoding="utf-8", errors="ignore")
    lines = [line.rstrip() for line in text.splitlines()]
    summary = _compact_text(_extract_help_metadata(lines, "summary"), limit=220)
    command_index = next((idx for idx, line in enumerate(lines) if line.startswith("$ ")), -1)
    help_command = lines[command_index].strip() if command_index >= 0 else ""
    description = _compact_text(_extract_help_metadata(lines, "description")) or _fallback_help_description(lines, command_index)
    help_excerpt = _extract_help_excerpt(lines, command_index) if command_index >= 0 else ""

    return {
        "help_doc_path": str(help_doc_path),
        "help_summary": summary,
        "help_description": description,
        "help_command": help_command,
        "help_excerpt": help_excerpt,
    }


def _classify_tool(tool_name: str) -> tuple[str, str, str, bool]:
    lowered = tool_name.lower()
    for slug, section, label, featured, keywords in CATEGORY_SPECS:
        if any(keyword in lowered for keyword in keywords):
            return slug, section, label, featured
    return ("utilities-ecosystem", "Utilities", "Utilities & Libraries", False)


def _should_exclude_tool(directory_name: str, tool_name: str, has_server_file: bool) -> bool:
    lowered = f"{directory_name} {tool_name}".lower()
    if not has_server_file:
        return True
    if "copy" in lowered:
        return True
    return False


def _scan_root(root_info: dict[str, Any]) -> list[dict[str, Any]]:
    root_path = Path(root_info["path"])
    if not root_path.exists():
        return []

    items: list[dict[str, Any]] = []
    for server_dir in sorted(root_path.glob("mcp_*")):
        if not server_dir.is_dir():
            continue

        tool_name = server_dir.name.removeprefix("mcp_")
        help_meta = _read_help_doc(tool_name)
        app_dir = server_dir / "app"
        server_candidates = sorted(app_dir.glob("*_server.py")) if app_dir.exists() else []
        shim_candidates = sorted(app_dir.glob("*_shim_server.py")) if app_dir.exists() else []
        has_server_file = bool(server_candidates)
        if _should_exclude_tool(server_dir.name, tool_name, has_server_file):
            continue
        category_slug, category_section, category_label, featured = _classify_tool(tool_name)
        description = (
            help_meta["help_summary"]
            or help_meta["help_description"]
            or f"{category_label} MCP server for {tool_name}."
        )

        items.append(
            {
                "id": server_dir.name,
                "name": tool_name,
                "display_name": _humanize_tool_name(tool_name),
                "directory_name": server_dir.name,
                "category_slug": category_slug,
                "category_section": category_section,
                "category_label": category_label,
                "is_featured": featured,
                "description": description,
                "source_id": root_info["id"],
                "source_label": root_info["label"],
                "root_path": str(root_path),
                "server_dir": str(server_dir),
                "app_dir": str(app_dir) if app_dir.exists() else "",
                "server_file": str(server_candidates[0]) if server_candidates else "",
                "shim_file": str(shim_candidates[0]) if shim_candidates else "",
                "has_server_file": has_server_file,
                "has_shim_file": bool(shim_candidates),
                "has_dockerfile": (server_dir / "Dockerfile").exists(),
                "has_docker_compose": (server_dir / "docker-compose.yml").exists(),
                "has_environment": (server_dir / "environment.yaml").exists(),
                "has_requirements": (server_dir / "requirements.txt").exists()
                or (app_dir / "requirements.txt").exists(),
                "status": "ready",
                "_priority": int(root_info["priority"]),
                **help_meta,
            }
        )
    return items


def discover_mcp_servers() -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}

    for root_info in DISCOVERY_ROOTS:
        for item in _scan_root(root_info):
            key = item["directory_name"]
            existing = merged.get(key)
            summary = {
                "source_id": item["source_id"],
                "source_label": item["source_label"],
                "server_dir": item["server_dir"],
                "status": item["status"],
            }

            if existing is None:
                item["alternate_sources"] = []
                merged[key] = item
                continue

            if item["_priority"] < existing["_priority"]:
                item["alternate_sources"] = [summary, *existing.get("alternate_sources", [])]
                merged[key] = item
                continue

            existing.setdefault("alternate_sources", []).append(summary)

    servers = list(merged.values())
    for server in servers:
        server.pop("_priority", None)
        server["alternate_sources"] = sorted(
            server.get("alternate_sources", []),
            key=lambda source: (source["source_label"], source["server_dir"]),
        )

    return sorted(
        servers,
        key=lambda item: (
            not item["is_featured"],
            item["category_section"].lower(),
            item["display_name"].lower(),
        ),
    )


def list_metabolomics_servers() -> list[dict[str, Any]]:
    return [item for item in discover_mcp_servers() if item["category_slug"] == "featured-metabolomics"]


def resolve_mcp_servers(server_ids: list[str] | None = None) -> list[dict[str, Any]]:
    """Resolve UI-selected MCP server ids/names into executable catalog entries."""
    requested = {item.strip() for item in (server_ids or []) if item and item.strip()}
    if not requested:
        return []

    resolved: list[dict[str, Any]] = []
    seen: set[str] = set()
    for server in discover_mcp_servers():
        keys = {server["id"], server["name"], server["directory_name"]}
        if requested.isdisjoint(keys):
            continue
        if not server.get("has_server_file") or not server.get("server_file"):
            continue
        if server["name"] in seen:
            continue
        seen.add(server["name"])
        resolved.append(server)
    return resolved


def write_selected_mcp_config(server_ids: list[str], config_path: str | Path) -> tuple[Path, list[dict[str, Any]]]:
    """Write an MCP config for servers selected in Available Tool Studio."""
    selected_servers = resolve_mcp_servers(server_ids)
    config_path = Path(config_path)
    config_path.parent.mkdir(parents=True, exist_ok=True)

    payload: dict[str, Any] = {"mcp_servers": {}}
    for server in selected_servers:
        payload["mcp_servers"][server["name"]] = {
            "enabled": True,
            "command": [sys.executable, server["server_file"]],
            "description": (
                server.get("help_description")
                or server.get("description")
                or f"{server['display_name']} MCP server"
            ),
        }

    config_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return config_path, selected_servers
