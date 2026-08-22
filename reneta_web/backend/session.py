from __future__ import annotations

import copy
import json
import os
import re
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

from dotenv import load_dotenv
import yaml

load_dotenv()


def _load_server_runtime_config() -> None:
    """Load local server credentials without overriding deployment environment variables."""
    config_root = Path(__file__).resolve().parent.parent
    merged_config: dict[str, Any] = {}
    for path in (config_root / "env.yaml", config_root / "env.local.yaml"):
        if not path.is_file():
            continue
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(payload, dict):
            merged_config.update(payload)

    for key in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "DEEPSEEK_BASE_URL"):
        value = merged_config.get(key)
        if value and not os.getenv(key):
            os.environ[key] = str(value)


_load_server_runtime_config()

from reneta_agent import RenetaAgent
from llm_providers import (
    DEFAULT_LLM_PROVIDER,
    default_model_for_provider,
    infer_llm_provider_from_model,
    normalize_llm_provider,
    normalize_model_name,
)


SESSION_STATE_ROOT = (Path(__file__).resolve().parent / "data" / "session_state").resolve()
PROJECT_STATE_PATH = (Path(__file__).resolve().parent / "data" / "projects.json").resolve()
DATA_ROOT = SESSION_STATE_ROOT.parent

AGENT_PROFILES = {"general", "protein-sequence-design"}
WORKSPACE_SCOPES = {"chatbox", "enzyme-engineering"}


def _normalize_agent_profile(value: str | None) -> str:
    profile = str(value or "general").strip().lower()
    return profile if profile in AGENT_PROFILES else "general"


def _normalize_workspace_scope(value: str | None, agent_profile: str = "general") -> str:
    if value is None and agent_profile == "protein-sequence-design":
        return "enzyme-engineering"
    scope = str(value or "chatbox").strip().lower()
    return scope if scope in WORKSPACE_SCOPES else "chatbox"
PROJECT_DATA_ROOT = DATA_ROOT / "projects"
DEFAULT_PROJECT_ID = "default"
DEFAULT_PROJECT_NAME = "General"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _default_token_usage() -> dict[str, Any]:
    return {
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "estimated": True,
    }


def _safe_directory_name(value: str, label: str) -> str:
    """Keep persisted identifiers from escaping the backend data directory."""
    normalized = str(value or "").strip()
    if not normalized or Path(normalized).name != normalized or normalized in {".", ".."}:
        raise ValueError(f"Invalid {label}")
    return normalized


def _move_directory_contents(source: Path, destination: Path) -> dict[str, str]:
    """Move a directory into an existing destination without dropping colliding artifacts."""
    moved_names: dict[str, str] = {}
    if not source.exists() or not source.is_dir():
        return moved_names
    destination.mkdir(parents=True, exist_ok=True)
    for child in list(source.iterdir()):
        target = destination / child.name
        if target.exists():
            if child.is_dir() and target.is_dir():
                nested = _move_directory_contents(child, target)
                moved_names.update({f"{child.name}/{key}": f"{child.name}/{value}" for key, value in nested.items()})
                continue
            stem, suffix = child.stem, child.suffix
            target = destination / f"{stem}_legacy_{uuid.uuid4().hex[:8]}{suffix}"
        shutil.move(str(child), str(target))
        moved_names[child.name] = target.name
    try:
        source.rmdir()
    except OSError:
        pass
    return moved_names


@dataclass
class SessionState:
    agent: RenetaAgent | None = field(default=None, repr=False)
    uploaded_files: list[str] = field(default_factory=list)
    selected_mcp_servers: list[str] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    stop_requested: bool = False
    is_running: bool = False
    llm_provider: str = field(default_factory=lambda: DEFAULT_LLM_PROVIDER)
    model_name: str = field(default_factory=lambda: default_model_for_provider(DEFAULT_LLM_PROVIDER))
    api_key: str | None = field(default=None, repr=False)
    project_id: str = DEFAULT_PROJECT_ID
    agent_profile: str = "general"
    workspace_scope: str = "chatbox"
    title: str = "New conversation"
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    token_usage: dict[str, Any] = field(default_factory=_default_token_usage)


def _create_agent(
    session_id: str,
    project_id: str,
    expected_files: list[str] | None = None,
    llm_provider: str = DEFAULT_LLM_PROVIDER,
    model_name: str | None = None,
    api_key: str | None = None,
    agent_profile: str = "general",
) -> RenetaAgent:
    return RenetaAgent(
        session_id=session_id,
        project_id=project_id,
        expected_data_lake_files=expected_files or [],
        llm_provider=llm_provider,
        model_name=model_name,
        api_key=api_key,
        agent_profile=agent_profile,
    )


class SessionManager:
    """In-memory runtime sessions backed by JSON conversation snapshots on disk."""

    def __init__(self):
        self._sessions: dict[str, SessionState] = {}
        self._projects: dict[str, dict[str, Any]] = {}
        self._lock = Lock()
        SESSION_STATE_ROOT.mkdir(parents=True, exist_ok=True)
        PROJECT_DATA_ROOT.mkdir(parents=True, exist_ok=True)
        self._load_projects()
        self._load_persisted_sessions()

    def _load_projects(self) -> None:
        try:
            payload = json.loads(PROJECT_STATE_PATH.read_text(encoding="utf-8"))
            projects = payload.get("projects", []) if isinstance(payload, dict) else []
            for item in projects:
                project_id = str(item.get("id") or "").strip()
                name = str(item.get("name") or "").strip()
                try:
                    _safe_directory_name(project_id, "project id")
                except ValueError:
                    continue
                if name:
                    self._projects[project_id] = {
                        "id": project_id,
                        "name": name[:80],
                        "created_at": str(item.get("created_at") or _now()),
                        "updated_at": str(item.get("updated_at") or _now()),
                        "selected_mcp_servers": sorted({
                            str(server_id).strip()
                            for server_id in list(item.get("selected_mcp_servers") or [])
                            if str(server_id).strip()
                        }),
                    }
        except (OSError, ValueError, TypeError):
            pass

        if DEFAULT_PROJECT_ID not in self._projects:
            self._projects[DEFAULT_PROJECT_ID] = {
                "id": DEFAULT_PROJECT_ID,
                "name": DEFAULT_PROJECT_NAME,
                "created_at": _now(),
                "updated_at": _now(),
                "selected_mcp_servers": [],
            }
        for project_id in self._projects:
            self._project_root(project_id).mkdir(parents=True, exist_ok=True)
            self._project_raw_data_dir(project_id).mkdir(parents=True, exist_ok=True)
        self._persist_projects_locked()

    def _persist_projects_locked(self) -> None:
        PROJECT_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = PROJECT_STATE_PATH.with_suffix(".tmp")
        temporary.write_text(
            json.dumps({"projects": list(self._projects.values())}, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(temporary, PROJECT_STATE_PATH)

    def _state_path(self, session_id: str) -> Path:
        return SESSION_STATE_ROOT / f"{session_id}.json"

    @staticmethod
    def _project_root(project_id: str) -> Path:
        return PROJECT_DATA_ROOT / _safe_directory_name(project_id, "project id")

    @classmethod
    def _project_raw_data_dir(cls, project_id: str) -> Path:
        return cls._project_root(project_id) / "raw_data"

    @classmethod
    def _session_workspace_dir(cls, project_id: str, session_id: str) -> Path:
        return cls._project_root(project_id) / _safe_directory_name(session_id, "session id")

    @classmethod
    def _project_raw_data_files(cls, project_id: str) -> list[str]:
        raw_data_dir = cls._project_raw_data_dir(project_id)
        if not raw_data_dir.exists():
            return []
        return sorted(
            str(path.relative_to(DATA_ROOT))
            for path in raw_data_dir.rglob("*")
            if path.is_file()
        )

    @classmethod
    def _available_input_files(cls, state: SessionState) -> list[str]:
        # raw_data belongs to the Project, but a conversation only receives files explicitly attached to it.
        return list(dict.fromkeys(state.uploaded_files))

    def has_project(self, project_id: str) -> bool:
        with self._lock:
            return project_id in self._projects

    def list_project_files(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            if project_id not in self._projects:
                raise KeyError(f"Project not found: {project_id}")
            raw_data_dir = self._project_raw_data_dir(project_id)
            raw_data_dir.mkdir(parents=True, exist_ok=True)
            files: list[dict[str, Any]] = []
            for path in raw_data_dir.rglob("*"):
                if not path.is_file():
                    continue
                stat = path.stat()
                stored_name = path.name
                display_name = re.sub(r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}_", "", stored_name, flags=re.IGNORECASE)
                files.append({
                    "filename": display_name or stored_name,
                    "stored_name": stored_name,
                    "relative_path": str(path.relative_to(DATA_ROOT)),
                    "size": stat.st_size,
                    "modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                })
        return sorted(files, key=lambda item: item["modified_at"], reverse=True)

    def get_project_raw_data_dir_by_id(self, project_id: str) -> Path:
        with self._lock:
            if project_id not in self._projects:
                raise KeyError(f"Project not found: {project_id}")
            raw_data_dir = self._project_raw_data_dir(project_id)
            raw_data_dir.mkdir(parents=True, exist_ok=True)
            return raw_data_dir

    def attach_project_files(self, session_id: str, relative_paths: list[str]) -> list[str]:
        with self._lock:
            state = self._sessions[session_id]
            raw_data_dir = self._project_raw_data_dir(state.project_id).resolve()
            attached: list[str] = []
            for relative_path in relative_paths:
                candidate = (DATA_ROOT / str(relative_path)).resolve()
                if not candidate.is_relative_to(raw_data_dir) or not candidate.is_file():
                    raise ValueError("A selected file is not available in this Project")
                normalized = str(candidate.relative_to(DATA_ROOT))
                if normalized not in state.uploaded_files:
                    state.uploaded_files.append(normalized)
                    attached.append(normalized)
            if state.agent is not None:
                state.agent.set_uploaded_files(self._available_input_files(state))
            self._persist_locked(session_id)
            return attached

    def _migrate_legacy_session_artifacts(self, session_id: str, state: SessionState) -> bool:
        """Move the pre-project storage layout into the session's current project."""
        project_root = self._project_root(state.project_id)
        raw_data_dir = self._project_raw_data_dir(state.project_id)
        workspace = self._session_workspace_dir(state.project_id, session_id)
        project_root.mkdir(parents=True, exist_ok=True)
        raw_data_dir.mkdir(parents=True, exist_ok=True)
        workspace.mkdir(parents=True, exist_ok=True)

        _move_directory_contents(DATA_ROOT / "reneta_sessions" / session_id, workspace)
        _move_directory_contents(DATA_ROOT / "reports" / session_id, workspace / "reports")
        _move_directory_contents(DATA_ROOT / "logs" / session_id, workspace / "logs")
        moved_uploads = _move_directory_contents(DATA_ROOT / "uploads" / session_id, raw_data_dir)

        changed = False
        legacy_prefix = f"uploads/{session_id}/"
        replacement_prefix = f"projects/{state.project_id}/raw_data/"
        migrated_files: list[str] = []
        for relative_path in state.uploaded_files:
            normalized = relative_path.replace("\\", "/")
            if normalized.startswith(legacy_prefix):
                name = normalized[len(legacy_prefix):]
                migrated_files.append(replacement_prefix + moved_uploads.get(name, name))
                changed = True
            else:
                migrated_files.append(relative_path)
        if changed:
            state.uploaded_files = migrated_files
        return changed

    def _serialize(self, session_id: str, state: SessionState) -> dict[str, Any]:
        # API keys and live agent objects intentionally never reach disk.
        return {
            "session_id": session_id,
            "uploaded_files": state.uploaded_files,
            "selected_mcp_servers": state.selected_mcp_servers,
            "messages": state.messages,
            "is_running": state.is_running,
            "llm_provider": state.llm_provider,
            "model_name": state.model_name,
            "project_id": state.project_id,
            "agent_profile": state.agent_profile,
            "workspace_scope": state.workspace_scope,
            "title": state.title,
            "created_at": state.created_at,
            "updated_at": state.updated_at,
            "token_usage": state.token_usage,
        }

    def _persist_locked(self, session_id: str) -> None:
        state = self._sessions[session_id]
        state.updated_at = _now()
        target = self._state_path(session_id)
        temporary = target.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(self._serialize(session_id, state), ensure_ascii=False, default=str),
            encoding="utf-8",
        )
        os.replace(temporary, target)

    def _load_persisted_sessions(self) -> None:
        for path in SESSION_STATE_ROOT.glob("*.json"):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                session_id = str(payload["session_id"])
                provider = normalize_llm_provider(payload.get("llm_provider") or DEFAULT_LLM_PROVIDER)
                model_name = normalize_model_name(payload.get("model_name") or default_model_for_provider(provider))
                agent_profile = _normalize_agent_profile(payload.get("agent_profile"))
                state = SessionState(
                    uploaded_files=list(payload.get("uploaded_files") or []),
                    selected_mcp_servers=list(payload.get("selected_mcp_servers") or []),
                    messages=list(payload.get("messages") or []),
                    is_running=bool(payload.get("is_running")),
                    llm_provider=provider,
                    model_name=model_name,
                    project_id=(
                        str(payload.get("project_id") or DEFAULT_PROJECT_ID)
                        if str(payload.get("project_id") or DEFAULT_PROJECT_ID) in self._projects
                        else DEFAULT_PROJECT_ID
                    ),
                    agent_profile=agent_profile,
                    workspace_scope=_normalize_workspace_scope(payload.get("workspace_scope"), agent_profile),
                    title=str(payload.get("title") or "New conversation"),
                    created_at=str(payload.get("created_at") or _now()),
                    updated_at=str(payload.get("updated_at") or _now()),
                    token_usage={**_default_token_usage(), **dict(payload.get("token_usage") or {})},
                )
                # A worker cannot survive a server restart. Preserve history but mark the incomplete run.
                if state.is_running:
                    state.is_running = False
                    self._mark_latest_assistant_done(
                        state,
                        {"type": "error", "content": "The server restarted before this run completed."},
                    )
                self._sessions[session_id] = state
            except (OSError, ValueError, KeyError, TypeError):
                continue

        for session_id, state in list(self._sessions.items()):
            self._migrate_legacy_session_artifacts(session_id, state)
            self._persist_locked(session_id)

    @staticmethod
    def _safe_event(event: dict[str, Any]) -> dict[str, Any]:
        return json.loads(json.dumps(event, ensure_ascii=False, default=str))

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """A deliberately conservative approximation when providers do not expose usage metadata."""
        if not text:
            return 0
        cjk_characters = len(re.findall(r"[\u3400-\u9fff\uf900-\ufaff]", text))
        remaining_characters = max(0, len(text) - cjk_characters)
        return cjk_characters + max(1, (remaining_characters + 3) // 4)

    @staticmethod
    def _mark_latest_assistant_done(state: SessionState, error_event: dict[str, Any] | None = None) -> None:
        for message in reversed(state.messages):
            if message.get("role") == "assistant" and not message.get("done", False):
                if error_event is not None:
                    message.setdefault("steps", []).append(error_event)
                message["done"] = True
                return

    def create_session(
        self,
        llm_provider: str = DEFAULT_LLM_PROVIDER,
        project_id: str = DEFAULT_PROJECT_ID,
        agent_profile: str = "general",
        workspace_scope: str = "chatbox",
    ) -> str:
        session_id = str(uuid.uuid4())
        normalized_provider = normalize_llm_provider(llm_provider)
        with self._lock:
            if project_id not in self._projects:
                raise KeyError(f"Project not found: {project_id}")
            self._sessions[session_id] = SessionState(
                llm_provider=normalized_provider,
                model_name=default_model_for_provider(normalized_provider),
                project_id=project_id,
                agent_profile=_normalize_agent_profile(agent_profile),
                workspace_scope=_normalize_workspace_scope(workspace_scope, _normalize_agent_profile(agent_profile)),
                selected_mcp_servers=list(self._projects[project_id].get("selected_mcp_servers") or []),
            )
            self._session_workspace_dir(project_id, session_id).mkdir(parents=True, exist_ok=True)
            self._persist_locked(session_id)
        return session_id

    def has_session(self, session_id: str) -> bool:
        with self._lock:
            return session_id in self._sessions

    def list_sessions(
        self,
        project_id: str | None = None,
        workspace_scope: str | None = None,
    ) -> list[dict[str, Any]]:
        normalized_scope = _normalize_workspace_scope(workspace_scope) if workspace_scope else None
        with self._lock:
            summaries = [
                {
                    "session_id": session_id,
                    "project_id": state.project_id,
                    "agent_profile": state.agent_profile,
                    "workspace_scope": state.workspace_scope,
                    "title": state.title,
                    "created_at": state.created_at,
                    "updated_at": state.updated_at,
                    "is_running": state.is_running,
                    "message_count": len(state.messages),
                    "selected_mcp_servers": list(state.selected_mcp_servers),
                    "llm_provider": state.llm_provider,
                    "model_name": state.model_name,
                    "token_usage": copy.deepcopy(state.token_usage),
                }
                for session_id, state in self._sessions.items()
                if (project_id is None or state.project_id == project_id)
                and (normalized_scope is None or state.workspace_scope == normalized_scope)
            ]
        return sorted(summaries, key=lambda item: item["updated_at"], reverse=True)

    def list_projects(self) -> list[dict[str, Any]]:
        with self._lock:
            counts: dict[str, int] = {project_id: 0 for project_id in self._projects}
            for state in self._sessions.values():
                if state.workspace_scope == "chatbox":
                    counts[state.project_id] = counts.get(state.project_id, 0) + 1
            projects = [
                {
                    **copy.deepcopy(project),
                    "conversation_count": counts.get(project_id, 0),
                    "is_default": project_id == DEFAULT_PROJECT_ID,
                }
                for project_id, project in self._projects.items()
            ]
        return sorted(projects, key=lambda item: (not item["is_default"], item["name"].lower()))

    def create_project(self, name: str) -> dict[str, Any]:
        normalized_name = re.sub(r"\s+", " ", str(name or "")).strip()
        if not normalized_name:
            raise ValueError("Project name cannot be empty")
        project = {
            "id": str(uuid.uuid4()),
            "name": normalized_name[:80],
            "created_at": _now(),
            "updated_at": _now(),
            "selected_mcp_servers": [],
        }
        with self._lock:
            self._projects[project["id"]] = project
            self._project_raw_data_dir(project["id"]).mkdir(parents=True, exist_ok=True)
            self._persist_projects_locked()
        return {**project, "conversation_count": 0, "is_default": False}

    def set_project_mcp_servers(self, project_id: str, server_ids: list[str]) -> list[str]:
        """Persist a project-level MCP dispatch and apply it to all its workspaces."""
        selected = sorted({item.strip() for item in server_ids if item and item.strip()})
        with self._lock:
            project = self._projects.get(project_id)
            if project is None:
                raise KeyError(f"Project not found: {project_id}")
            project["selected_mcp_servers"] = selected
            project["updated_at"] = _now()
            for session_id, state in self._sessions.items():
                if state.project_id != project_id:
                    continue
                if state.selected_mcp_servers == selected:
                    continue
                state.selected_mcp_servers = list(selected)
                # Recreate the worker at the next run so removed tools cannot remain registered.
                state.agent = None
                self._persist_locked(session_id)
            self._persist_projects_locked()
        return selected

    def delete_project(self, project_id: str) -> list[str]:
        with self._lock:
            if project_id == DEFAULT_PROJECT_ID:
                raise ValueError("The General project cannot be deleted")
            if project_id not in self._projects:
                raise KeyError(f"Project not found: {project_id}")
            source_root = self._project_root(project_id)
            default_root = self._project_root(DEFAULT_PROJECT_ID)
            default_raw_data = self._project_raw_data_dir(DEFAULT_PROJECT_ID)
            running_session_ids = [
                session_id
                for session_id, state in self._sessions.items()
                if state.project_id == project_id and state.is_running
            ]
            if running_session_ids:
                raise ValueError("Stop the project's running conversations before deleting it")

            default_root.mkdir(parents=True, exist_ok=True)
            default_raw_data.mkdir(parents=True, exist_ok=True)
            _move_directory_contents(source_root / "raw_data", default_raw_data)
            if source_root.exists():
                for child in list(source_root.iterdir()):
                    if child.is_dir():
                        _move_directory_contents(child, default_root / child.name)
                        continue
                    target = default_root / child.name
                    if target.exists():
                        target = default_root / f"{child.stem}_legacy_{uuid.uuid4().hex[:8]}{child.suffix}"
                    shutil.move(str(child), str(target))
                try:
                    source_root.rmdir()
                except OSError:
                    pass
            moved_session_ids = []
            for session_id, state in self._sessions.items():
                if state.project_id == project_id:
                    legacy_prefix = f"projects/{project_id}/raw_data/"
                    state.uploaded_files = [
                        f"projects/{DEFAULT_PROJECT_ID}/raw_data/{path[len(legacy_prefix):]}"
                        if path.replace("\\", "/").startswith(legacy_prefix)
                        else path
                        for path in state.uploaded_files
                    ]
                    state.project_id = DEFAULT_PROJECT_ID
                    state.agent = None
                    self._persist_locked(session_id)
                    moved_session_ids.append(session_id)
            self._projects.pop(project_id)
            self._persist_projects_locked()
        return moved_session_ids

    def get_history(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            state = self._sessions[session_id]
            payload = self._serialize(session_id, state)
        return copy.deepcopy(payload)

    def get_agent(self, session_id: str) -> RenetaAgent:
        with self._lock:
            state = self._sessions[session_id]
            if state.agent is not None:
                return state.agent
            expected_files = self._available_input_files(state)
            llm_provider = state.llm_provider
            model_name = state.model_name
            api_key = state.api_key
            project_id = state.project_id
            agent_profile = state.agent_profile
            selected_mcp_servers = list(state.selected_mcp_servers)

        new_agent = _create_agent(
            session_id,
            project_id=project_id,
            expected_files=expected_files,
            llm_provider=llm_provider,
            model_name=model_name,
            api_key=api_key,
            agent_profile=agent_profile,
        )
        if expected_files:
            new_agent.set_uploaded_files(expected_files)
        new_agent.set_selected_mcp_servers(selected_mcp_servers)

        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                raise KeyError(f"Session not found: {session_id}")
            if state.agent is None and state.project_id == project_id:
                state.agent = new_agent
            if state.agent is not None:
                return state.agent
        return self.get_agent(session_id)

    def begin_run(self, session_id: str, message: str) -> dict[str, Any] | None:
        with self._lock:
            state = self._sessions[session_id]
            if state.is_running:
                return None
            state.stop_requested = False
            state.is_running = True
            state.messages.extend(
                [
                    {"role": "user", "content": message, "created_at": _now()},
                    {
                        "role": "assistant",
                        "steps": [{"type": "thinking", "content": "Preparing Reneta runtime and selected tools..."}],
                        "done": False,
                        "created_at": _now(),
                    },
                ]
            )
            if state.title == "New conversation":
                state.title = re.sub(r"\s+", " ", message).strip()[:56] or state.title
            if state.token_usage.get("estimated", True):
                state.token_usage["input_tokens"] += self._estimate_tokens(message)
                state.token_usage["total_tokens"] = state.token_usage["input_tokens"] + state.token_usage["output_tokens"]
            self._persist_locked(session_id)
            return copy.deepcopy(state.token_usage)

    def record_event(self, session_id: str, event: dict[str, Any]) -> dict[str, Any] | None:
        event_type = str(event.get("type") or "")
        if event_type in {"heartbeat", "done", "usage"}:
            return None
        safe_event = self._safe_event(event)
        with self._lock:
            state = self._sessions[session_id]
            for message in reversed(state.messages):
                if message.get("role") == "assistant" and not message.get("done", False):
                    message.setdefault("steps", []).append(safe_event)
                    break
            if state.token_usage.get("estimated", True):
                content = str(safe_event.get("content") or "")
                state.token_usage["output_tokens"] += self._estimate_tokens(content)
                state.token_usage["total_tokens"] = state.token_usage["input_tokens"] + state.token_usage["output_tokens"]
            self._persist_locked(session_id)
            return copy.deepcopy(state.token_usage)

    def record_provider_usage(self, session_id: str, usage: dict[str, Any]) -> dict[str, Any]:
        """Replace provisional estimates with provider-reported usage and accumulate later calls."""
        input_tokens = max(0, int(usage.get("input_tokens") or 0))
        output_tokens = max(0, int(usage.get("output_tokens") or 0))
        total_tokens = max(0, int(usage.get("total_tokens") or input_tokens + output_tokens))
        with self._lock:
            state = self._sessions[session_id]
            if state.token_usage.get("estimated", True):
                state.token_usage = {
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                    "estimated": False,
                }
            state.token_usage["input_tokens"] += input_tokens
            state.token_usage["output_tokens"] += output_tokens
            state.token_usage["total_tokens"] += total_tokens
            state.token_usage["estimated"] = False
            self._persist_locked(session_id)
            return copy.deepcopy(state.token_usage)

    def finish_run(self, session_id: str) -> None:
        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                return
            self._mark_latest_assistant_done(state)
            state.is_running = False
            state.stop_requested = False
            self._persist_locked(session_id)

    def add_uploaded_file(self, session_id: str, relative_path: str) -> None:
        with self._lock:
            state = self._sessions[session_id]
            if relative_path not in state.uploaded_files:
                state.uploaded_files.append(relative_path)
            if state.agent is not None:
                state.agent.set_uploaded_files(self._available_input_files(state))
            self._persist_locked(session_id)

    def set_selected_mcp_servers(self, session_id: str, server_ids: list[str]) -> None:
        selected = sorted({item.strip() for item in server_ids if item and item.strip()})
        with self._lock:
            state = self._sessions[session_id]
            if state.selected_mcp_servers == selected:
                if state.agent is not None:
                    state.agent.set_selected_mcp_servers(selected)
                return
            state.selected_mcp_servers = selected
            state.agent = None  # The engine cannot unregister MCP tools safely.
            self._persist_locked(session_id)

    def set_runtime_config(
        self,
        session_id: str,
        llm_provider: str | None = None,
        model_name: str | None = None,
        api_key: str | None = None,
    ) -> None:
        normalized_model = normalize_model_name(model_name) if model_name else None
        inferred_provider = infer_llm_provider_from_model(normalized_model) if normalized_model else None
        normalized_provider = normalize_llm_provider(llm_provider or inferred_provider or DEFAULT_LLM_PROVIDER)
        resolved_model = normalized_model or default_model_for_provider(normalized_provider)
        resolved_api_key = (api_key or "").strip() or None

        with self._lock:
            state = self._sessions[session_id]
            if (
                state.llm_provider == normalized_provider
                and state.model_name == resolved_model
                and state.api_key == resolved_api_key
            ):
                return
            state.llm_provider = normalized_provider
            state.model_name = resolved_model
            state.api_key = resolved_api_key
            state.agent = None
            self._persist_locked(session_id)

    def request_stop(self, session_id: str) -> None:
        with self._lock:
            state = self._sessions[session_id]
            state.stop_requested = True
            if state.agent is not None:
                state.agent.request_cancel()
            self._persist_locked(session_id)

    def clear_stop(self, session_id: str) -> None:
        with self._lock:
            state = self._sessions[session_id]
            state.stop_requested = False
            if state.agent is not None:
                state.agent.clear_cancel_request()

    def is_stop_requested(self, session_id: str) -> bool:
        with self._lock:
            return bool(self._sessions[session_id].stop_requested)

    def get_uploaded_files(self, session_id: str) -> list[str]:
        with self._lock:
            return self._available_input_files(self._sessions[session_id])

    def get_session_workspace(self, session_id: str) -> Path:
        with self._lock:
            state = self._sessions[session_id]
            workspace = self._session_workspace_dir(state.project_id, session_id)
            workspace.mkdir(parents=True, exist_ok=True)
            return workspace

    def get_project_raw_data_dir(self, session_id: str) -> Path:
        with self._lock:
            state = self._sessions[session_id]
            raw_data_dir = self._project_raw_data_dir(state.project_id)
            raw_data_dir.mkdir(parents=True, exist_ok=True)
            return raw_data_dir

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            state = self._sessions.pop(session_id, None)
            if state is not None:
                shutil.rmtree(self._session_workspace_dir(state.project_id, session_id), ignore_errors=True)
            try:
                self._state_path(session_id).unlink()
            except FileNotFoundError:
                pass

    def cleanup_all(self) -> None:
        # Persisted history intentionally survives a service shutdown.
        with self._lock:
            for session_id, state in self._sessions.items():
                state.agent = None
                if state.is_running:
                    self._mark_latest_assistant_done(
                        state,
                        {"type": "error", "content": "The server stopped before this run completed."},
                    )
                    state.is_running = False
                self._persist_locked(session_id)
