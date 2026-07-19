#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.request import urlretrieve

from build_generated_mcp_graph import DEFAULT_HELP_ROOT, build_graph, load_server_catalog
from reneta_runtime.agent import A1


PROJECT_ROOT = Path(__file__).resolve().parent
MCP_ROOT = PROJECT_ROOT / "reneta_web" / "backend" / "data" / "mcp_generated"
RUNS_ROOT = PROJECT_ROOT / "paper_reproduction_runs"

DEFAULT_PAPER_TITLE = "Generic paper reproduction task"
DEFAULT_QUERY = (
    "Read the provided paper context and local input files, plan a reproducible workflow, "
    "choose suitable MCP tools, run the feasible analyses, save outputs, and summarize what was reproduced."
)


@dataclass(frozen=True)
class ExampleProfile:
    name: str
    paper_title: str
    paper_context: str
    default_query: str
    input_files: dict[str, str]


@dataclass(frozen=True)
class RunPaths:
    work_root: Path
    data_dir: Path
    results_dir: Path
    graph_dir: Path
    config_path: Path
    prompt_path: Path
    paper_context_path: Path
    query_path: Path
    plan_path: Path


FOXJ1_PROFILE = ExampleProfile(
    name="foxj1",
    paper_title="FOXJ1 mediates taxane resistance through regulation of microtubule dynamics",
    paper_context=(
        "The paper argues that taxane resistance in prostate cancer can emerge through altered "
        "microtubule and cilium-associated programs. Public GEO processed data can be used to "
        "check transcript-level findings such as FOXJ1/GMNC upregulation in LuCaP35CR, ABCB1 "
        "upregulation in LuCaP70CR, and enrichment of microtubule or cilium-related pathways."
    ),
    default_query=(
        "Reproduce the main public-data findings for this paper. Check whether FOXJ1 and GMNC "
        "are upregulated in LuCaP35CR resistant vs sensitive tumors, check whether ABCB1 is "
        "upregulated in LuCaP70CR resistant vs sensitive tumors, and test whether microtubule "
        "or cilium-related pathways are enriched."
    ),
    input_files={
        "GSE276579_Cuff_Gene_Counts_FOXJ1.csv.gz": (
            "https://www.ncbi.nlm.nih.gov/geo/download/?acc=GSE276579&format=file"
            "&file=GSE276579%5FCuff%5FGene%5FCounts%5FFOXJ1%2Ecsv%2Egz"
        ),
        "GSE276579_Cuff_Gene_Counts_LuCaP35CR.csv.gz": (
            "https://www.ncbi.nlm.nih.gov/geo/download/?acc=GSE276579&format=file"
            "&file=GSE276579%5FCuff%5FGene%5FCounts%5FLuCaP35CR%2Ecsv%2Egz"
        ),
        "GSE276579_Cuff_Gene_Counts_LuCaP70CR_Resistant_vs_Sensitive.csv.gz": (
            "https://www.ncbi.nlm.nih.gov/geo/download/?acc=GSE276579&format=file"
            "&file=GSE276579%5FCuff%5FGene%5FCounts%5FLuCaP70CR%5FResistant%5Fvs%5FSensitive%2Ecsv%2Egz"
        ),
        "GSE276579_diff_expression_FOXJ1_OE_vs_EV.csv.gz": (
            "https://www.ncbi.nlm.nih.gov/geo/download/?acc=GSE276579&format=file"
            "&file=GSE276579%5Fdiff%5Fexpression%5FFOXJ1%5FOE%5Fvs%5FEV%2Ecsv%2Egz"
        ),
        "GSE276579_diff_expression_LuCaP35CR_Resistant_vs_Sensitive.csv.gz": (
            "https://www.ncbi.nlm.nih.gov/geo/download/?acc=GSE276579&format=file"
            "&file=GSE276579%5Fdiff%5Fexpression%5FLuCaP35CR%5FResistant%5Fvs%5FSensitive%2Ecsv%2Egz"
        ),
        "GSE276579_diff_expression_LuCaP70CR_Resistant_vs_Sensitive.csv.gz": (
            "https://www.ncbi.nlm.nih.gov/geo/download/?acc=GSE276579&format=file"
            "&file=GSE276579%5Fdiff%5Fexpression%5FLuCaP70CR%5FResistant%5Fvs%5FSensitive%2Ecsv%2Egz"
        ),
    },
)

EXAMPLE_PROFILES = {
    FOXJ1_PROFILE.name: FOXJ1_PROFILE,
}


def slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip().lower()).strip("_")
    return cleaned or "paper_reproduction"


def make_run_paths(run_name: str) -> RunPaths:
    work_root = RUNS_ROOT / run_name
    return RunPaths(
        work_root=work_root,
        data_dir=work_root / "data",
        results_dir=work_root / "results",
        graph_dir=work_root / "mcp_graph",
        config_path=work_root / "mcp_config.yaml",
        prompt_path=work_root / "reproduction_prompt.txt",
        paper_context_path=work_root / "paper_context.md",
        query_path=work_root / "reproduction_query.txt",
        plan_path=work_root / "execution_plan.md",
    )


def ensure_dirs(paths: RunPaths) -> None:
    paths.work_root.mkdir(parents=True, exist_ok=True)
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    paths.results_dir.mkdir(parents=True, exist_ok=True)
    paths.graph_dir.mkdir(parents=True, exist_ok=True)


def extract_final_answer(agent: A1) -> str:
    state = getattr(agent, "_conversation_state", None)
    if not state or "messages" not in state:
        return ""

    for message in reversed(state["messages"]):
        content = str(getattr(message, "content", "")).strip()
        msg_type = str(getattr(message, "type", "")).lower()
        if content and msg_type == "ai":
            return content
    return ""


def _extract_balanced_json_fragments(text: str) -> list[str]:
    fragments: list[str] = []
    source = str(text or "")
    depth = 0
    start = -1
    in_string = False
    escaped = False

    for idx, ch in enumerate(source):
        if in_string:
            if escaped:
                escaped = False
                continue
            if ch == "\\":
                escaped = True
                continue
            if ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
            continue
        if ch == "{":
            if depth == 0:
                start = idx
            depth += 1
            continue
        if ch == "}":
            if depth == 0:
                continue
            depth -= 1
            if depth == 0 and start >= 0:
                fragments.append(source[start : idx + 1])
                start = -1

    return fragments


def _extract_json_payloads_from_text(text: str) -> list[Any]:
    payloads: list[Any] = []
    seen: set[str] = set()
    pending = [str(text or "").strip()]

    while pending:
        current = pending.pop(0).strip()
        if not current or current in seen:
            continue
        seen.add(current)

        candidates = [current, *_extract_balanced_json_fragments(current)]
        for candidate in candidates:
            candidate = candidate.strip()
            if not candidate:
                continue
            try:
                parsed = json.loads(candidate)
            except Exception:
                continue

            payloads.append(parsed)
            if isinstance(parsed, dict):
                for value in parsed.values():
                    if isinstance(value, str):
                        pending.append(value)
                    elif isinstance(value, (dict, list)):
                        pending.append(json.dumps(value, ensure_ascii=False))
            elif isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, str):
                        pending.append(item)
                    elif isinstance(item, (dict, list)):
                        pending.append(json.dumps(item, ensure_ascii=False))

    return payloads


def _collect_output_file_candidates(payload: Any) -> list[tuple[str, Path]]:
    candidates: list[tuple[str, Path]] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            output_files = node.get("output_files")
            if isinstance(output_files, dict):
                for label, raw_path in output_files.items():
                    if not isinstance(raw_path, str):
                        continue
                    path = Path(raw_path.strip())
                    if path.is_absolute():
                        candidates.append((str(label), path))
            for value in node.values():
                if isinstance(value, (dict, list)):
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                if isinstance(item, (dict, list)):
                    walk(item)

    walk(payload)
    return candidates


def _build_persisted_output_name(label: str, source_path: Path) -> str:
    safe_label = slugify(label or "output")
    suffix = "".join(source_path.suffixes) or source_path.suffix
    source_name = source_path.name
    source_stem = source_name[: -len(suffix)] if suffix else source_name
    safe_stem = slugify(source_stem)
    combined = "_".join(part for part in [safe_label, safe_stem] if part)
    return f"{combined or 'mcp_output'}{suffix}"


def persist_output_files_from_text(
    text: str,
    results_dir: Path,
    persisted_map: dict[str, str] | None = None,
) -> dict[str, str]:
    persisted_map = persisted_map if persisted_map is not None else {}
    copied: dict[str, str] = {}

    for payload in _extract_json_payloads_from_text(text):
        for label, source_path in _collect_output_file_candidates(payload):
            source_key = str(source_path)
            if source_key in persisted_map:
                copied[label] = persisted_map[source_key]
                continue
            if not source_path.exists() or not source_path.is_file():
                continue

            candidate = results_dir / _build_persisted_output_name(label, source_path)
            counter = 2
            while candidate.exists():
                candidate = results_dir / f"{candidate.stem}_{counter}{candidate.suffix}"
                counter += 1

            shutil.copy2(source_path, candidate)
            persisted_map[source_key] = str(candidate)
            copied[label] = str(candidate)

    return copied


def discover_available_servers() -> list[str]:
    if not MCP_ROOT.exists():
        return []

    discovered: list[str] = []
    for path in sorted(MCP_ROOT.glob("mcp_*")):
        if not path.is_dir():
            continue

        server_name = path.name.removeprefix("mcp_")
        try:
            find_server_script(server_name)
        except FileNotFoundError:
            continue
        discovered.append(server_name)
    return discovered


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


def resolve_selected_servers(requested_servers: list[str]) -> list[str]:
    available_servers = set(discover_available_servers())

    if requested_servers:
        if len(requested_servers) == 1 and requested_servers[0] == "all":
            return sorted(available_servers)
        selected = requested_servers
    else:
        selected = sorted(available_servers)

    missing = sorted(server for server in selected if server not in available_servers)
    if missing:
        raise FileNotFoundError(
            "The following MCP servers were requested but not found under "
            f"{MCP_ROOT}: {', '.join(missing)}"
        )

    return list(dict.fromkeys(selected))


def build_or_load_mcp_graph(paths: RunPaths, graph_dir_arg: str) -> tuple[Path, list[dict]]:
    if graph_dir_arg:
        graph_dir = Path(graph_dir_arg).expanduser().resolve()
        if not graph_dir.exists():
            raise FileNotFoundError(f"MCP graph directory does not exist: {graph_dir}")
    else:
        graph_dir = build_graph(MCP_ROOT, DEFAULT_HELP_ROOT, paths.graph_dir)

    server_entries = load_server_catalog(graph_dir)
    return graph_dir, server_entries


def select_runtime_server_entries(server_entries: list[dict], requested_servers: list[str]) -> list[dict]:
    constrained_entries = server_entries
    if requested_servers:
        requested_set = set(requested_servers)
        constrained_entries = [entry for entry in server_entries if entry.get("name") in requested_set]
        found_names = {entry.get("name") for entry in constrained_entries}
        missing = sorted(requested_set - found_names)
        if missing:
            raise FileNotFoundError(
                "The following requested MCP servers are missing from the graph catalog: "
                + ", ".join(missing)
            )

    runtime_entries = [
        entry for entry in constrained_entries if entry.get("command_available") or entry.get("server_meta", {}).get("command")
    ]
    if not runtime_entries:
        raise RuntimeError("No executable MCP servers were found in the selected graph catalog.")
    return runtime_entries


def download_profile_inputs(profile: ExampleProfile, paths: RunPaths) -> list[Path]:
    ensure_dirs(paths)
    downloaded: list[Path] = []
    for name, url in profile.input_files.items():
        dest = paths.data_dir / name
        if not dest.exists():
            print(f"Downloading profile input: {name}")
            urlretrieve(url, dest)
        downloaded.append(dest.resolve())
    return downloaded


def collect_local_input_files(
    paths: RunPaths,
    profile: ExampleProfile | None,
    input_files: list[str],
    input_dirs: list[str],
) -> list[Path]:
    collected: list[Path] = []

    if profile is not None:
        collected.extend(download_profile_inputs(profile, paths))

    for raw_path in input_files:
        path = Path(raw_path).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(f"Input file does not exist: {path}")
        if path.is_dir():
            raise IsADirectoryError(f"Expected a file but got a directory: {path}")
        collected.append(path)

    for raw_dir in input_dirs:
        input_dir = Path(raw_dir).expanduser().resolve()
        if not input_dir.exists():
            raise FileNotFoundError(f"Input directory does not exist: {input_dir}")
        if not input_dir.is_dir():
            raise NotADirectoryError(f"Expected a directory but got a file: {input_dir}")
        for path in sorted(candidate for candidate in input_dir.rglob("*") if candidate.is_file()):
            collected.append(path.resolve())

    unique_paths: list[Path] = []
    seen: set[str] = set()
    for path in collected:
        key = str(path)
        if key not in seen:
            seen.add(key)
            unique_paths.append(path)
    return unique_paths


def resolve_paper_title(args: argparse.Namespace, profile: ExampleProfile | None) -> str:
    if args.paper_title:
        return args.paper_title.strip()
    if profile is not None:
        return profile.paper_title
    return DEFAULT_PAPER_TITLE


def resolve_paper_context(args: argparse.Namespace, profile: ExampleProfile | None) -> str:
    parts: list[str] = []

    if profile is not None:
        parts.append(profile.paper_context.strip())

    if args.paper_context:
        parts.append(args.paper_context.strip())

    if args.context_file:
        context_path = Path(args.context_file).expanduser().resolve()
        if not context_path.exists():
            raise FileNotFoundError(f"Context file does not exist: {context_path}")
        parts.append(context_path.read_text(encoding="utf-8").strip())

    if not parts:
        return (
            "No paper summary was provided. Infer the task from the user query and local inputs, "
            "but explicitly note any missing context that limits faithful reproduction."
        )

    return "\n\n".join(part for part in parts if part)


def resolve_query(args: argparse.Namespace, profile: ExampleProfile | None) -> str:
    if args.query:
        return args.query.strip()
    if profile is not None:
        return profile.default_query
    return DEFAULT_QUERY


def write_mcp_config(selected_servers: list[str], output_path: Path, task_label: str) -> Path:
    python_cmd = os.getenv("RENETA_MCP_PYTHON", os.sys.executable)
    lines = [
        f"# Auto-generated MCP config for {task_label}",
        "mcp_servers:",
    ]

    for server_name in selected_servers:
        server_script = find_server_script(server_name)
        lines.extend(
            [
                f"  {server_name}:",
                "    enabled: true",
                f'    command: ["{python_cmd}", "{server_script}"]',
                f'    description: "Auto-selected MCP server for {task_label}: {server_name}"',
            ]
        )

    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_path


def build_agent(workspace_path: Path) -> A1:
    api_key = os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY") or "EMPTY"
    base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
    model = os.getenv("DEEPSEEK_MODEL_NAME", "deepseek-chat")

    return A1(
        path=str(workspace_path),
        llm=model,
        source="Custom",
        use_tool_retriever=True,
        dynamic_mcp_registration=True,
        base_url=base_url,
        api_key=api_key,
        expected_data_lake_files=[],
    )


def force_dynamic_mcp_selection(agent: A1, prompt: str) -> list[dict]:
    """Force the MCP catalog retrieval path before the main agent run."""
    query_context = agent._build_query_context(prompt)
    selected_servers = agent.register_relevant_mcp_servers(prompt, query_context=query_context)
    registered_servers = sorted(getattr(agent, "_registered_mcp_servers", set()))

    if not selected_servers or not registered_servers:
        raise RuntimeError(
            "Dynamic MCP retrieval path did not select any relevant MCP servers for this task. "
            "Refine the query or MCP catalog instead of falling back to local-only analysis."
        )

    print("\n===== FORCED DYNAMIC MCP SELECTION =====")
    print(f"Selected MCP servers: {', '.join(server['name'] for server in selected_servers)}")
    print(f"Registered MCP servers: {', '.join(registered_servers)}")
    print("========================================\n")
    return selected_servers


def format_input_files(input_files: list[Path]) -> str:
    if not input_files:
        return "- No local input files were provided."
    return "\n".join(f"- {path}" for path in input_files)


def format_servers(selected_servers: list[str]) -> str:
    if not selected_servers:
        return "- No MCP servers registered."
    return "\n".join(f"- {server}" for server in selected_servers)


def build_prompt(
    paper_title: str,
    paper_context: str,
    query: str,
    input_files: list[Path],
    selected_servers: list[str],
    graph_dir: Path,
    graph_server_count: int,
    paths: RunPaths,
) -> str:
    server_summary = (
        format_servers(selected_servers)
        if len(selected_servers) <= 20
        else (
            f"- {len(selected_servers)} MCP servers are indexed in the candidate catalog.\n"
            "- The agent must retrieve and register only the servers relevant to the task."
        )
    )
    prompt = f"""
You are a general-purpose paper reproduction agent.

Paper title:
{paper_title}

Paper context:
{paper_context}

User reproduction query:
{query}

Local input files available for this run:
{format_input_files(input_files)}

MCP server catalog available for this run:
{server_summary}

Prebuilt MCP graph directory:
- {graph_dir}
- {graph_server_count} total MCP servers were indexed into the graph before runtime filtering.

Execution protocol:
1. First turn the user query into a concise step-by-step plan.
2. You must use Reneta's MCP catalog retrieval path to identify relevant MCP servers for this task.
3. Dynamically register relevant MCP servers before analysis and use them whenever a suitable MCP tool exists.
4. Do not skip MCP selection just because local Python analysis is possible.
5. Local-only analysis is allowed only for steps where no suitable MCP tool exists or MCP execution fails.
6. If some requested analyses cannot be completed because files, metadata, or methods are missing, clearly state what is missing and continue with the feasible subset.
7. Save all intermediate and final outputs under {paths.results_dir}.
8. If you need derived files for MCP tools, create them inside {paths.results_dir}.
9. Explain which MCP servers were selected dynamically for the task and what tools were attempted.

Expected final answer format:
- Short execution plan
- MCP server and tool choices and why they were used
- Key results
- Output files with paths
- What was reproduced successfully
- Remaining gaps or missing requirements
"""
    paths.prompt_path.write_text(prompt.strip() + "\n", encoding="utf-8")
    return prompt


def write_paper_context_file(
    paper_title: str,
    paper_context: str,
    input_files: list[Path],
    paths: RunPaths,
) -> str:
    content = "\n".join(
        [
            f"# {paper_title}",
            "",
            "## Context",
            paper_context,
            "",
            "## Local Inputs",
            format_input_files(input_files),
        ]
    )
    paths.paper_context_path.write_text(content + "\n", encoding="utf-8")
    return content


def write_query_file(query: str, paths: RunPaths) -> None:
    paths.query_path.write_text(query.strip() + "\n", encoding="utf-8")


def write_execution_plan(
    query: str,
    selected_servers: list[str],
    input_files: list[Path],
    graph_dir: Path,
    graph_server_count: int,
    paths: RunPaths,
) -> str:
    plan = "\n".join(
        [
            "# Execution Template",
            "",
            "## User Query",
            query.strip(),
            "",
            "## Planning Rules",
            "1. Derive the plan from the query, not from a hard-coded paper-specific checklist.",
            "2. Force MCP catalog retrieval before execution and dynamically register relevant MCP servers.",
            "3. Use MCP tools whenever a suitable MCP tool exists for a requested step.",
            "4. Fall back to local reasoning only if no suitable MCP tool exists or MCP execution fails.",
            "5. Save all outputs under the run results directory.",
            "",
            "## MCP Candidate Catalog",
            f"- Prebuilt graph directory: {graph_dir}",
            f"- Graph server count: {graph_server_count}",
            format_servers(selected_servers)
            if len(selected_servers) <= 20
            else f"- {len(selected_servers)} candidate MCP servers discovered for dynamic selection.",
            "",
            "## Local Inputs",
            format_input_files(input_files),
        ]
    )
    paths.plan_path.write_text(plan + "\n", encoding="utf-8")
    return plan


def save_reneta_run_artifacts(
    agent: A1,
    prompt: str,
    log_entries: list[str],
    final_answer: str,
    config_path: Path,
    paths: RunPaths,
    paper_title: str,
    query: str,
    selected_servers: list[str],
    input_files: list[Path],
    graph_dir: Path,
    graph_server_count: int,
    captured_output_files: dict[str, str] | None = None,
) -> dict[str, str]:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    log_txt_path = paths.results_dir / f"reneta_execution_log_{timestamp}.txt"
    log_json_path = paths.results_dir / f"reneta_execution_log_{timestamp}.json"
    final_answer_path = paths.results_dir / f"reneta_final_answer_{timestamp}.txt"
    run_meta_path = paths.results_dir / f"reneta_run_metadata_{timestamp}.json"
    markdown_path = paths.results_dir / f"reneta_conversation_{timestamp}.md"

    log_txt_path.write_text("\n\n".join(str(entry) for entry in log_entries), encoding="utf-8")
    log_json_path.write_text(
        json.dumps({"log_entries": log_entries}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    final_answer_path.write_text(final_answer, encoding="utf-8")

    run_metadata = {
        "timestamp": timestamp,
        "paper_title": paper_title,
        "query": query,
        "prompt_path": str(paths.prompt_path),
        "config_path": str(config_path),
        "results_dir": str(paths.results_dir),
        "graph_dir": str(graph_dir),
        "graph_server_count": graph_server_count,
        "runtime_candidate_server_count": len(selected_servers),
        "selected_servers": selected_servers,
        "input_files": [str(path) for path in input_files],
        "model": os.getenv("DEEPSEEK_MODEL_NAME", "deepseek-chat"),
        "base_url": os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
        "prompt": prompt,
        "log_entry_count": len(log_entries),
        "final_answer_path": str(final_answer_path),
        "log_txt_path": str(log_txt_path),
        "log_json_path": str(log_json_path),
        "captured_output_files": captured_output_files or {},
    }
    run_meta_path.write_text(json.dumps(run_metadata, ensure_ascii=False, indent=2), encoding="utf-8")

    try:
        markdown_content = agent._generate_markdown_content(include_images=True)
        markdown_path.write_text(markdown_content, encoding="utf-8")
    except Exception as exc:
        markdown_path.write_text(
            f"Failed to generate Reneta markdown conversation export: {exc}\n",
            encoding="utf-8",
        )

    artifact_paths = {
        "log_txt": str(log_txt_path),
        "log_json": str(log_json_path),
        "final_answer": str(final_answer_path),
        "run_metadata": str(run_meta_path),
        "conversation_markdown": str(markdown_path),
    }
    for idx, persisted_path in enumerate((captured_output_files or {}).values(), start=1):
        artifact_paths[f"captured_output_{idx}"] = persisted_path
    return artifact_paths


def write_generic_alignment_report(
    paper_title: str,
    query: str,
    final_answer: str,
    selected_servers: list[str],
    input_files: list[Path],
    graph_dir: Path,
    graph_server_count: int,
    paths: RunPaths,
) -> Path:
    report_path = paths.results_dir / "reproduction_report.md"
    lines = [
        "# Reproduction Report",
        "",
        "## Paper Title",
        paper_title,
        "",
        "## User Query",
        query.strip(),
        "",
        "## Registered MCP Servers",
        format_servers(selected_servers),
        "",
        "## MCP Graph",
        str(graph_dir),
        "",
        "## MCP Graph Summary",
        f"- Total indexed graph servers: {graph_server_count}",
        f"- Executable runtime candidates: {len(selected_servers)}",
        "",
        "## Local Inputs",
        format_input_files(input_files),
        "",
        "## Final Answer Snapshot",
        "```text",
        final_answer.strip(),
        "```",
    ]
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Generic Reneta paper reproduction runner. Provide a paper title, optional paper context, "
            "optional local input files, and a natural-language query describing what to reproduce."
        )
    )
    parser.add_argument(
        "--paper-title",
        default="",
        help="Paper title for this run.",
    )
    parser.add_argument(
        "--paper-context",
        default="",
        help="Short paper summary or reproduction scope written directly on the command line.",
    )
    parser.add_argument(
        "--context-file",
        default="",
        help="Path to a markdown or text file containing paper context.",
    )
    parser.add_argument(
        "--query",
        default="",
        help="Natural-language reproduction request. The agent will plan steps from this query.",
    )
    parser.add_argument(
        "--input-file",
        action="append",
        default=[],
        help="Local input file to include. Pass multiple times to provide multiple files.",
    )
    parser.add_argument(
        "--input-dir",
        action="append",
        default=[],
        help="Local directory whose files should be included. Pass multiple times if needed.",
    )
    parser.add_argument(
        "--graph-dir",
        default="",
        help=(
            "Optional prebuilt MCP graph directory containing server_catalog.json. "
            "If omitted, a fresh graph is built from reneta_web/backend/data/mcp_generated."
        ),
    )
    parser.add_argument(
        "--dataset-profile",
        choices=["none", *sorted(EXAMPLE_PROFILES.keys())],
        default="none",
        help="Optional built-in demo profile. Use `foxj1` to preload the existing FOXJ1 example dataset.",
    )
    parser.add_argument(
        "--server",
        action="append",
        default=[],
        help=(
            "Optional MCP server constraint. Pass multiple times to limit the candidate catalog, "
            "or use `--server all` to expose all discovered servers. If omitted, all discovered servers "
            "are indexed and the agent chooses task-relevant ones dynamically."
        ),
    )
    parser.add_argument(
        "--run-name",
        default="",
        help="Output directory name under paper_reproduction_runs. Defaults to a slugified paper title.",
    )
    parser.add_argument(
        "--list-servers",
        action="store_true",
        help="List discovered MCP servers and exit.",
    )
    parser.add_argument(
        "--prepare-only",
        action="store_true",
        help="Only prepare input files, prompt, config, and plan; do not run Reneta.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.list_servers:
        print("Discovered MCP servers:")
        for name in discover_available_servers():
            print(f"  - {name}")
        return

    profile = None if args.dataset_profile == "none" else EXAMPLE_PROFILES[args.dataset_profile]
    paper_title = resolve_paper_title(args, profile)
    query = resolve_query(args, profile)
    run_name = args.run_name.strip() or slugify(paper_title)
    paths = make_run_paths(run_name)
    ensure_dirs(paths)

    paper_context = resolve_paper_context(args, profile)
    requested_servers = resolve_selected_servers(args.server)
    graph_dir, graph_server_entries = build_or_load_mcp_graph(paths, args.graph_dir)
    runtime_server_entries = select_runtime_server_entries(graph_server_entries, requested_servers)
    selected_servers = [entry["name"] for entry in runtime_server_entries]
    input_files = collect_local_input_files(paths, profile, args.input_file, args.input_dir)

    config_path = write_mcp_config(selected_servers, paths.config_path, paper_title)
    write_paper_context_file(paper_title, paper_context, input_files, paths)
    write_query_file(query, paths)
    write_execution_plan(query, selected_servers, input_files, graph_dir, len(graph_server_entries), paths)
    prompt = build_prompt(
        paper_title,
        paper_context,
        query,
        input_files,
        selected_servers,
        graph_dir,
        len(graph_server_entries),
        paths,
    )

    print(f"Run root: {paths.work_root}")
    print(f"MCP graph dir: {graph_dir}")
    print(f"MCP graph server count: {len(graph_server_entries)}")
    print(f"Executable MCP runtime candidates: {len(runtime_server_entries)}")
    print(f"Prompt path: {paths.prompt_path}")
    print(f"Paper context path: {paths.paper_context_path}")
    print(f"Query path: {paths.query_path}")
    print(f"Plan path: {paths.plan_path}")
    print(f"MCP config path: {config_path}")
    print("Input files:")
    for path in input_files:
        print(f"  - {path}")
    print("Indexed MCP candidate servers:")
    for server_name in selected_servers:
        print(f"  - {server_name}")

    if args.prepare_only:
        return

    agent = build_agent(paths.work_root)
    attached_entries = agent.attach_mcp_server_entries(runtime_server_entries)
    print(f"Attached prebuilt MCP graph catalog entries: {len(attached_entries)}")
    selected_dynamic_servers = force_dynamic_mcp_selection(agent, prompt)
    print(f"Using query: {query}")
    log_entries: list[str] = []
    captured_output_files: dict[str, str] = {}
    for step in agent.go_stream(prompt):
        log_entries.append(str(step))
        output = str(step.get("output", "")).strip()
        if not output:
            continue
        copied = persist_output_files_from_text(output, paths.results_dir, captured_output_files)
        for label, saved_path in copied.items():
            print(f"Persisted MCP output `{label}` to: {saved_path}")
    final_answer = extract_final_answer(agent)
    artifact_paths = save_reneta_run_artifacts(
        agent=agent,
        prompt=prompt,
        log_entries=log_entries,
        final_answer=final_answer,
        config_path=config_path,
        paths=paths,
        paper_title=paper_title,
        query=query,
        selected_servers=[server["name"] for server in selected_dynamic_servers],
        input_files=input_files,
        graph_dir=graph_dir,
        graph_server_count=len(graph_server_entries),
        captured_output_files=captured_output_files,
    )
    report_path = write_generic_alignment_report(
        paper_title=paper_title,
        query=query,
        final_answer=final_answer,
        selected_servers=[server["name"] for server in selected_dynamic_servers],
        input_files=input_files,
        graph_dir=graph_dir,
        graph_server_count=len(graph_server_entries),
        paths=paths,
    )

    print("\n===== STRATA_BIO_OS LOG ARTIFACTS =====")
    for name, path in artifact_paths.items():
        print(f"{name}: {path}")
    print(f"reproduction_report: {report_path}")

    print("\n===== FINAL ANSWER =====\n")
    print(final_answer)


if __name__ == "__main__":
    main()
