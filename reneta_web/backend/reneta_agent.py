from __future__ import annotations

import os
import re
import shutil
import sys
import inspect
from pathlib import Path
from urllib.parse import quote
from typing import Any, Generator
from mcp_registry import write_selected_mcp_config
from llm_providers import (
    DEFAULT_LLM_PROVIDER,
    api_model_for_chat_model,
    default_model_for_provider,
    infer_llm_provider_from_model,
    normalize_llm_provider,
    normalize_model_name,
)


def _ensure_engine_importable(project_root: Path) -> None:
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))


def _resolve_engine_project_root() -> Path:
    env_root = os.getenv("STRATA_ENGINE_PROJECT_ROOT", "").strip()
    candidates: list[Path] = []
    if env_root:
        candidates.append(Path(env_root).resolve())

    backend_root = Path(__file__).resolve().parent
    candidates.extend(
        [
            backend_root,
            backend_root.parent,
            backend_root.parent.parent,
            Path("/app"),
            Path("/225040511/project/Reneta"),
        ]
    )

    seen: set[Path] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        if (candidate / "reneta_runtime" / "__init__.py").exists():
            return candidate

    attempted = ", ".join(str(path) for path in candidates)
    raise RuntimeError(
        "Reneta engine root not found. "
        f"Tried: {attempted}. Set STRATA_ENGINE_PROJECT_ROOT to a directory containing the engine package."
    )


GENERIC_ANALYSIS_REQUIREMENTS = """Requirements:
- Prefer MCP tools over ad hoc pandas inspection whenever applicable.
- Report exact effect sizes and significance statistics for the key entities requested by the user whenever those values are available from the input files or MCP outputs.
- State clearly which uploaded file or MCP result was used for each conclusion.
- For enrichment or pathway analysis, report the tool used, gene list used, significance threshold, database or source used, and the top significant relevant terms.
- If uploaded files already contain precomputed differential-expression or summary results, use them for validation, but still prefer selected MCP tools for downstream pathway analysis whenever applicable.
- If an MCP-based step fails, explain exactly which tool failed and why instead of silently replacing it with only manual keyword matching.
- End with a short structured summary covering the main comparisons, the directional result for each key target, and whether enrichment is supported, not supported, or failed.
"""

PROTEIN_SEQUENCE_DESIGN_REQUIREMENTS = """You are the integrated Enzyme Engineering Agent in a Remote Lab workspace.
Your role spans research-intent clarification, protein sequence design, experimental protocol planning, and evidence review.

Requirements:
- First identify missing requirements: reaction and substrate/product, target properties, starting scaffold or family, host and throughput constraints, and measurable success criteria.
- Connect sequence-design decisions to the downstream DNA synthesis, expression, purification, and biochemical characterization plan.
- Do not present a sequence invented solely by language-model reasoning as a validated or production-ready protein candidate.
- Separate known evidence, hypotheses, and pending computational or experimental validation.
- Build candidate-generation tasks around appropriate specialist tools such as homology search, multiple-sequence alignment, ProteinMPNN, RFdiffusion, ESM, AlphaFold or ESMFold, and Rosetta or FoldX. State which tool output is required for each claim.
- Propose a diverse, traceable candidate set or mutagenesis library, not a single unsupported sequence. For each candidate, track source scaffold, intended changes, rationale, risks, scoring needed, and laboratory validation assay.
- Before recommending wet-lab work, state the minimum computational checks and the expression, activity, stability, and selectivity assays that would validate it.
- Be explicit when a requested external model or database adapter is not connected; provide the next task specification rather than fabricating its output.
"""


class RenetaAgent:
    """
    Adapter that mounts the scientific agent runtime into the Reneta backend.
    It provides structured stream events and run artifacts for UI consumption.
    """

    def __init__(
        self,
        session_id: str,
        project_id: str,
        expected_data_lake_files: list[str] | None = None,
        llm_provider: str | None = None,
        model_name: str | None = None,
        api_key: str | None = None,
        agent_profile: str = "general",
    ):
        self.session_id = session_id
        self.project_id = project_id
        self.uploaded_files: list[str] = []
        self.selected_mcp_servers: list[str] = []
        self._cancel_requested = False
        self._loaded_mcp_signature: tuple[str, ...] | None = None
        self._uploaded_file_signature: tuple[str, ...] | None = None
        if model_name:
            self.model_name = normalize_model_name(model_name)
            inferred_provider = infer_llm_provider_from_model(self.model_name)
            self.llm_provider = normalize_llm_provider(llm_provider or inferred_provider)
        else:
            self.llm_provider = normalize_llm_provider(
                llm_provider
                or os.getenv("STRATA_LLM_PROVIDER", "")
                or DEFAULT_LLM_PROVIDER
            )
            self.model_name = default_model_for_provider(self.llm_provider)
        self.api_key = (api_key or "").strip() or None
        self.agent_profile = agent_profile if agent_profile == "protein-sequence-design" else "general"

        self.project_root = _resolve_engine_project_root()

        _ensure_engine_importable(self.project_root)
        from reneta_runtime.agent import A1

        # A project's raw_data is shared; every conversation gets an isolated workspace beside it.
        data_root = (Path(__file__).resolve().parent / "data").resolve()
        self.session_workspace = (data_root / "projects" / project_id / session_id).resolve()
        self.session_workspace.mkdir(parents=True, exist_ok=True)

        source, api_key, model_name, base_url = self._resolve_llm_backend()

        # Pass non-None value to skip large auto-download in web runtime.
        a1_kwargs = {
            "path": str(self.session_workspace),
            "llm": model_name,
            "source": source,
            "base_url": base_url,
            "api_key": api_key,
            "use_tool_retriever": True,
            "expected_data_lake_files": expected_data_lake_files if expected_data_lake_files is not None else [],
        }
        if "dynamic_mcp_registration" in inspect.signature(A1).parameters:
            a1_kwargs["dynamic_mcp_registration"] = False
        self._agent = A1(**a1_kwargs)
        self._safe_configure_agent()

        self.report_dir = self.session_workspace / "reports"
        self.report_dir.mkdir(parents=True, exist_ok=True)
        self.upload_data_lake_dir = (self.session_workspace / "reneta_data" / "data_lake" / "uploaded").resolve()
        self.upload_data_lake_dir.mkdir(parents=True, exist_ok=True)

    def set_uploaded_files(self, files: list[str]) -> None:
        self.uploaded_files = list(files)
        self._uploaded_file_signature = None
        self._sync_uploaded_files_into_agent()

    def set_selected_mcp_servers(self, server_ids: list[str] | None = None) -> None:
        self.selected_mcp_servers = sorted({item.strip() for item in (server_ids or []) if item and item.strip()})

    def request_cancel(self) -> None:
        self._cancel_requested = True

    def clear_cancel_request(self) -> None:
        self._cancel_requested = False

    def is_cancel_requested(self) -> bool:
        return bool(self._cancel_requested)

    def _resolve_llm_backend(self) -> tuple[str, str, str, str | None]:
        if self.llm_provider == "openai":
            api_key = self.api_key or os.getenv("OPENAI_API_KEY", "").strip()
            if not api_key:
                raise RuntimeError(
                    "No OpenAI API key was provided. Enter your own API key or configure OPENAI_API_KEY on the server."
                )
            api_model = api_model_for_chat_model(self.model_name)
            return (
                "OpenAI",
                api_key,
                api_model,
                None,
            )

        if self.llm_provider == "deepseek":
            api_key = self.api_key or os.getenv("DEEPSEEK_API_KEY", "").strip()
            if not api_key:
                raise RuntimeError(
                    "No DeepSeek API key was provided. Enter your own API key or configure DEEPSEEK_API_KEY on the server."
                )
            base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").strip()
            api_model = api_model_for_chat_model(self.model_name)
            return (
                "Custom",
                api_key,
                api_model,
                base_url,
            )

        raise RuntimeError(
            f"Unsupported llm provider: {self.llm_provider}. "
            "Supported providers for Reneta chat are: deepseek, openai."
        )

    def _safe_configure_agent(self) -> None:
        """
        Configure A1 with backward/forward compatible kwargs.
        Different engine revisions expose different configure() signatures.
        """
        configure = getattr(self._agent, "configure", None)
        if configure is None:
            return

        signature = inspect.signature(configure)
        available_params = set(signature.parameters.keys())

        preferred_kwargs = {
            "self_critic": True,
            "test_time_scale_round": 0,
            "plan": True,
            "reflect": True,
            "data_lake": True,
            "library_access": True,
        }
        safe_kwargs = {k: v for k, v in preferred_kwargs.items() if k in available_params}
        configure(**safe_kwargs)

    def stream_events(self, message: str) -> Generator[dict[str, Any], None, None]:
        loaded_mcp_servers = self._ensure_selected_mcp_servers_loaded()
        mirrored_uploaded_files = self._sync_uploaded_files_into_agent()
        prompt = self._build_prompt_with_uploaded_files(message, loaded_mcp_servers)
        seen_usage_message_ids: set[str] = set()
        if loaded_mcp_servers:
            server_names = ", ".join(server["display_name"] for server in loaded_mcp_servers)
            yield {
                "type": "tool_use",
                "tool": "mcp_registration",
                "content": f"Registered selected MCP servers for this chat: {server_names}",
            }
        yield {"type": "thinking", "content": "[Thinking] Reneta is analyzing the query and input data."}
        if self.uploaded_files and not mirrored_uploaded_files:
            yield {
                "type": "observation",
                "content": "Uploaded files were registered for the session, but none could be synchronized into the runtime workspace. "
                "This usually means the files are no longer present on the current Cloud Run instance.",
            }

        streamed_visualization_paths: set[str] = set()
        for step in self._agent.go_stream(prompt):
            if self.is_cancel_requested():
                yield {"type": "error", "content": "Run cancelled by user."}
                return
            usage = self._normalize_provider_usage(step.get("usage"))
            message_id = str(step.get("message_id") or "")
            if usage and message_id not in seen_usage_message_ids:
                seen_usage_message_ids.add(message_id)
                yield {"type": "usage", "usage": usage, "usage_source": "provider"}
            output = str(step.get("output", "")).strip()
            if not output:
                continue
            yield self._classify_stream_event(output)
            yield from self._new_file_visualizations(streamed_visualization_paths)

        final_answer = self._extract_final_answer()
        report_path, image_count = self._save_markdown_report()
        artifacts = self._collect_downloadable_artifacts()
        file_visualizations = self._collect_file_visualizations(artifacts)

        for idx, image_data_url in enumerate(self._extract_visualizations_from_markdown(), start=1):
            yield {
                "type": "visualization",
                "title": f"Visualization {idx}",
                "image_data_url": image_data_url,
            }
        for visualization in file_visualizations:
            streamed_visualization_paths.add(str(visualization.get("download_path", "")))
            yield visualization

        summary = [
            "## Reneta Agent Result",
            "",
            final_answer or "(No explicit final answer was generated.)",
            "",
            "## Run Artifacts",
            f"- Report: {report_path}",
            f"- Visualizations: {image_count + len(file_visualizations)}",
            f"- Downloadable files: {len(artifacts)}",
        ]
        yield {"type": "result", "content": "\n".join(summary), "artifacts": artifacts}

    @staticmethod
    def _normalize_provider_usage(raw_usage: Any) -> dict[str, int] | None:
        if not isinstance(raw_usage, dict):
            return None

        def read_int(*keys: str) -> int:
            for key in keys:
                value = raw_usage.get(key)
                if value is not None:
                    try:
                        return max(0, int(value))
                    except (TypeError, ValueError):
                        continue
            return 0

        input_tokens = read_int("input_tokens", "prompt_tokens")
        output_tokens = read_int("output_tokens", "completion_tokens")
        total_tokens = read_int("total_tokens") or input_tokens + output_tokens
        if total_tokens <= 0:
            return None
        return {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
        }

    def _ensure_selected_mcp_servers_loaded(self) -> list[dict[str, Any]]:
        current_signature = tuple(self.selected_mcp_servers)
        if self._loaded_mcp_signature == current_signature:
            return getattr(self, "_loaded_mcp_servers", [])

        self._loaded_mcp_signature = current_signature
        self._loaded_mcp_servers = []
        if not self.selected_mcp_servers:
            return []

        config_path = self.session_workspace / "selected_mcp_servers.yaml"
        config_path, selected_servers = write_selected_mcp_config(self.selected_mcp_servers, config_path)
        if not selected_servers:
            return []

        self._agent.add_mcp(config_path=str(config_path))
        self._loaded_mcp_servers = selected_servers
        return selected_servers

    def _build_prompt_with_uploaded_files(
        self,
        user_message: str,
        loaded_mcp_servers: list[dict[str, Any]] | None = None,
    ) -> str:
        context: list[str] = []
        if loaded_mcp_servers:
            context.extend([
                "The user selected these MCP servers in Available Tool Studio.",
                "Prefer these MCP tools whenever they are relevant before falling back to general reasoning:",
                *[
                    f"- {server['display_name']} ({server['name']}): {server.get('description', '')}"
                    for server in loaded_mcp_servers
                ],
                "",
            ])

        if self.uploaded_files:
            absolute_paths: list[str] = []
            mirrored_files = self._sync_uploaded_files_into_agent()
            if mirrored_files:
                absolute_paths.extend(mirrored_files)
            else:
                data_root = (Path(__file__).resolve().parent / "data").resolve()
                for relative_path in self.uploaded_files:
                    absolute_paths.append(str((data_root / relative_path).resolve()))
            context.extend([
                "User uploaded files selected for this conversation:",
                *[f"- {path}" for path in absolute_paths],
                "",
                "Please analyze user query with these files, plan tasks, execute analysis, and provide a final report.",
                "",
            ])

        requirements = (
            PROTEIN_SEQUENCE_DESIGN_REQUIREMENTS
            if self.agent_profile == "protein-sequence-design"
            else GENERIC_ANALYSIS_REQUIREMENTS
        )
        context.extend([
            requirements.strip(),
            "",
            "User query:",
            user_message,
        ])
        return "\n".join(context)

    def _sync_uploaded_files_into_agent(self) -> list[str]:
        current_signature = tuple(self.uploaded_files)
        if self._uploaded_file_signature == current_signature:
            return self._mirrored_uploaded_files()

        mirrored_paths: list[str] = []
        mirrored_data_entries: dict[str, str] = {}
        data_root = (Path(__file__).resolve().parent / "data").resolve()

        for relative_path in self.uploaded_files:
            source_path = (data_root / relative_path).resolve()
            if not str(source_path).startswith(str(data_root)):
                print(f"Skipping uploaded file outside data root: {relative_path}")
                continue
            if not source_path.exists():
                print(f"Uploaded file not found on current instance: {source_path}")
                continue

            target_path = (self.upload_data_lake_dir / source_path.name).resolve()
            if not str(target_path).startswith(str(self.upload_data_lake_dir)):
                print(f"Skipping uploaded file with invalid mirrored target: {target_path}")
                continue

            if (
                not target_path.exists()
                or source_path.stat().st_size != target_path.stat().st_size
                or int(source_path.stat().st_mtime) != int(target_path.stat().st_mtime)
            ):
                shutil.copy2(source_path, target_path)
                print(f"Mirrored uploaded file into session data lake: {target_path}")

            mirrored_paths.append(str(target_path))
            mirrored_data_entries[str(target_path)] = (
                f"User uploaded file for session {self.session_id}: {source_path.name}"
            )

        if mirrored_data_entries:
            self._agent.add_data(mirrored_data_entries)

        self._uploaded_file_signature = current_signature
        return mirrored_paths

    def _mirrored_uploaded_files(self) -> list[str]:
        mirrored_paths: list[str] = []
        for relative_path in self.uploaded_files:
            target_path = (self.upload_data_lake_dir / Path(relative_path).name).resolve()
            if target_path.exists():
                mirrored_paths.append(str(target_path))
        return mirrored_paths

    def _classify_stream_event(self, output: str) -> dict[str, Any]:
        lowered_head = output.lower()[:120]
        if "tool message" in lowered_head or "tool:" in lowered_head:
            tool_name_match = re.search(r"Name:\s*([^\n]+)", output)
            tool_name = tool_name_match.group(1).strip() if tool_name_match else "tool"
            return {"type": "tool_use", "tool": tool_name, "content": output}

        code_match = re.search(r"```(\w+)?\n([\s\S]*?)```", output)
        if code_match:
            lang = (code_match.group(1) or "text").strip()
            code = code_match.group(2).strip()
            return {"type": "code", "lang": lang, "content": code}

        if "observation" in lowered_head:
            return {"type": "observation", "content": output}

        return {"type": "thinking", "content": output}

    def _extract_final_answer(self) -> str:
        state = getattr(self._agent, "_conversation_state", None)
        if not state or "messages" not in state:
            return ""

        for message in reversed(state["messages"]):
            content = str(getattr(message, "content", "")).strip()
            msg_type = str(getattr(message, "type", "")).lower()
            if content and msg_type == "ai":
                return content
        return ""

    def _save_markdown_report(self) -> tuple[str, int]:
        markdown = self._agent._generate_markdown_content(include_images=True)
        report_path = self.report_dir / "report.md"
        report_path.write_text(markdown, encoding="utf-8")
        image_count = len(re.findall(r"!\[Plot\]\((data:image[^)]+)\)", markdown))
        return str(report_path), image_count

    def _extract_visualizations_from_markdown(self) -> list[str]:
        markdown = self._agent._generate_markdown_content(include_images=True)
        return re.findall(r"!\[Plot\]\((data:image[^)]+)\)", markdown)

    def _collect_file_visualizations(self, artifacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        visualization_extensions = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}
        visualizations: list[dict[str, Any]] = []
        seen_download_paths: set[str] = set()

        for artifact in artifacts:
            relative_path = str(artifact.get("relative_path", "")).replace("\\", "/")
            download_path = str(artifact.get("download_path", "")).strip()
            if not download_path or download_path in seen_download_paths:
                continue
            if Path(artifact.get("name", "")).suffix.lower() not in visualization_extensions:
                continue
            if not self._is_output_artifact_path(relative_path):
                continue

            seen_download_paths.add(download_path)
            title = Path(artifact["name"]).stem.replace("_", " ").strip() or "Generated figure"
            visualizations.append(
                {
                    "type": "visualization",
                    "title": title,
                    "content": f"Generated figure: {artifact['name']}",
                    "download_path": download_path,
                }
            )

        return visualizations

    def _new_file_visualizations(self, seen_download_paths: set[str]) -> Generator[dict[str, Any], None, None]:
        artifacts = self._collect_downloadable_artifacts()
        for visualization in self._collect_file_visualizations(artifacts):
            download_path = str(visualization.get("download_path", ""))
            if not download_path or download_path in seen_download_paths:
                continue
            seen_download_paths.add(download_path)
            yield visualization

    def _build_artifact_entry(self, root_name: str, root_dir: Path, file_path: Path) -> dict[str, Any]:
        relative_path = file_path.relative_to(root_dir).as_posix()
        return {
            "name": file_path.name,
            "root": root_name,
            "relative_path": relative_path,
            "size_bytes": file_path.stat().st_size,
            "download_path": (
                f"/session/{self.session_id}/artifacts/download"
                f"?root={root_name}&path={quote(relative_path, safe='/')}"
            ),
        }

    def _collect_downloadable_artifacts(self) -> list[dict[str, Any]]:
        artifacts: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()

        def should_skip(relative_path: str) -> bool:
            normalized = relative_path.replace("\\", "/")
            if normalized.startswith("reneta_data/data_lake/") and not self._is_output_artifact_path(normalized):
                return True
            if normalized.startswith("reneta_data/benchmark/"):
                return True
            if "/__pycache__/" in f"/{normalized}/":
                return True
            return False

        def register_file(root_name: str, root_dir: Path, file_path: Path) -> None:
            relative_path = file_path.relative_to(root_dir).as_posix()
            if should_skip(relative_path):
                return
            key = (root_name, relative_path)
            if key in seen:
                return
            seen.add(key)
            artifacts.append(self._build_artifact_entry(root_name, root_dir, file_path))

        if self.report_dir.exists():
            for file_path in sorted(self.report_dir.rglob("*")):
                if file_path.is_file():
                    register_file("report", self.report_dir, file_path)

        if self.session_workspace.exists():
            for file_path in sorted(self.session_workspace.rglob("*")):
                if file_path.is_file():
                    register_file("session", self.session_workspace, file_path)

        def sort_key(item: dict[str, Any]) -> tuple[int, str]:
            relative_path = item["relative_path"]
            if relative_path.startswith("analysis/"):
                return (0, relative_path)
            if self._is_output_artifact_path(relative_path):
                return (1, relative_path)
            if item["root"] == "report":
                return (2, relative_path)
            return (3, relative_path)

        artifacts.sort(key=sort_key)
        return artifacts

    def _is_output_artifact_path(self, relative_path: str) -> bool:
        normalized = relative_path.replace("\\", "/").lower()
        if normalized.startswith("analysis/"):
            return True

        direct_output_prefixes = (
            "reneta_data/analysis_outputs/",
            "reneta_data/results/",
            "reneta_data/reports/",
            "reneta_data/output/",
            "reneta_data/outputs/",
            "analysis_outputs/",
            "results/",
            "reports/",
            "output/",
            "outputs/",
        )
        if normalized.startswith(direct_output_prefixes):
            return True

        if not normalized.startswith("reneta_data/data_lake/uploaded/"):
            return False

        suffix = Path(normalized).suffix
        if normalized.endswith(".csv.gz"):
            suffix = ".csv.gz"
        allowed_suffixes = {
            ".png",
            ".jpg",
            ".jpeg",
            ".gif",
            ".svg",
            ".webp",
            ".pdf",
            ".csv",
            ".csv.gz",
            ".tsv",
            ".txt",
            ".md",
            ".json",
            ".html",
        }
        if suffix not in allowed_suffixes:
            return False

        path_parts = normalized.split("/")
        output_markers = ("output", "outputs", "result", "results", "report", "reports", "analysis")
        return any(any(marker in part for marker in output_markers) for part in path_parts)
