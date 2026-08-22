from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any


def _ensure_bioclaw_importable(project_root: Path) -> None:
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))


class V1ExecutorAgent:
    """
    Adapter for BioClawMCP v1 executor.
    Exposes a `go(message)` interface compatible with the existing SSE wrapper.
    """

    def __init__(
        self,
        session_id: str,
        expected_data_lake_files: list[str] | None = None,
    ):
        self.session_id = session_id
        self.expected_data_lake_files = expected_data_lake_files or []
        self.data_root = Path("./data").resolve()
        self.task_scope = os.getenv("BIOCLAW_TASK_SCOPE", "first_pipeline")
        self.execution_backend = os.getenv("BIOCLAW_EXECUTION_BACKEND", "python")
        self.project_root = Path(
            os.getenv("BIOCLAW_PROJECT_ROOT", "/225040511/project/BioClawMCP")
        ).resolve()

        if not self.project_root.exists():
            raise RuntimeError(
                f"BIOCLAW project root not found: {self.project_root}. "
                "Set BIOCLAW_PROJECT_ROOT to your BioClawMCP path."
            )

        _ensure_bioclaw_importable(self.project_root)
        from agent_system.engines.v1_executor import BioinfoV1Executor
        from agent_system.shared_memory import SharedKnowledgeSpace

        self._memory = SharedKnowledgeSpace(self.project_root / "shared_knowledge")
        self._executor = BioinfoV1Executor(
            memory=self._memory,
            default_results_root=self.project_root / "results" / "web_runs",
            project_root=self.project_root,
            execution_backend=self.execution_backend,
        )

    def set_uploaded_files(self, files: list[str]) -> None:
        self.expected_data_lake_files = list(files)

    def go(self, message: str) -> None:
        print("[Thinking] Switched backend agent to BioClawMCP v1 executor.")
        manifest = self._build_manifest_from_uploads()
        print(
            "Observation: using uploaded FASTQ pair "
            f"r1={manifest['r1']}, r2={manifest['r2']}"
        )

        report = self._executor.execute_task(
            task=message,
            input_manifest=manifest,
            task_scope=self.task_scope,
            pipeline_config=None,
        )
        self._emit_step_events(report)
        print(f"<solution>\n{self._format_final_result(report)}\n</solution>")

    def _build_manifest_from_uploads(self) -> dict[str, Any]:
        candidates = self._resolve_fastq_candidates(self.expected_data_lake_files)
        if len(candidates) < 2:
            raise ValueError(
                "v1 executor requires at least 2 FASTQ files (R1/R2). "
                "Please upload paired FASTQ files in this session."
            )
        r1, r2 = self._pick_pair(candidates)
        return {"r1": str(r1), "r2": str(r2)}

    def _resolve_fastq_candidates(self, relative_files: list[str]) -> list[Path]:
        fastq_ext = (".fastq", ".fq", ".fastq.gz", ".fq.gz")
        resolved: list[Path] = []
        for rel in relative_files:
            full = (self.data_root / rel).resolve()
            if full.exists() and full.name.lower().endswith(fastq_ext):
                resolved.append(full)
        return resolved

    @staticmethod
    def _pick_pair(candidates: list[Path]) -> tuple[Path, Path]:
        if len(candidates) == 2:
            return candidates[0], candidates[1]

        # Prefer explicit R1/R2 naming.
        for r1 in candidates:
            n1 = r1.name
            if not re.search(r"(_R?1\b|\.R1\.|_1\.)", n1, flags=re.IGNORECASE):
                continue
            expected = [
                re.sub(r"_R1\b", "_R2", n1, flags=re.IGNORECASE),
                re.sub(r"\.R1\.", ".R2.", n1, flags=re.IGNORECASE),
                re.sub(r"_1\.", "_2.", n1, flags=re.IGNORECASE),
            ]
            for r2 in candidates:
                if r2.name in expected:
                    return r1, r2

        ordered = sorted(candidates, key=lambda p: p.name)
        return ordered[0], ordered[1]

    def _emit_step_events(self, report: dict[str, Any]) -> None:
        metrics = report.get("metrics", {}) if isinstance(report, dict) else {}
        plan = metrics.get("plan") or []
        step_results = metrics.get("step_results") or {}
        router = metrics.get("router") or {}

        if plan:
            print(f"[Thinking] Planned {len(plan)} step(s) via v1 executor.")

        for idx, step in enumerate(plan, start=1):
            step_name = step.get("name", f"step_{idx}")
            desc = step.get("description", "")
            print(f"Thought: Step {idx}/{len(plan)} `{step_name}` {desc}")

            route = router.get(step_name) or {}
            selected_function = route.get("selected_function")
            if selected_function:
                print(f"Action: {selected_function}({step_name})")

            step_payload = step_results.get(step_name) or {}
            ok = bool(step_payload.get("ok"))
            skipped = bool(step_payload.get("skipped"))
            result = step_payload.get("result")
            status = "ok" if ok else ("skipped" if skipped else "failed")
            compact_result = json.dumps(result, ensure_ascii=False)[:600]
            print(f"Observation: {step_name} -> {status} | {compact_result}")

    @staticmethod
    def _format_final_result(report: dict[str, Any]) -> str:
        status = report.get("status", "unknown")
        run_id = report.get("run_id", "")
        metrics = report.get("metrics", {}) if isinstance(report, dict) else {}
        warnings = metrics.get("warnings") or []
        artifacts = report.get("output_artifacts") or []

        lines = [
            "## BioClawMCP v1 Executor Result",
            f"- run_id: {run_id}",
            f"- status: {status}",
            f"- warnings: {len(warnings)}",
            "",
            "### Artifacts",
        ]
        if artifacts:
            for item in artifacts:
                lines.append(f"- {item}")
        else:
            lines.append("- (none)")
        return "\n".join(lines)
