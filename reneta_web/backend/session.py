import os
import uuid
from dataclasses import dataclass, field
from threading import Lock

from dotenv import load_dotenv

load_dotenv()

from reneta_agent import RenetaAgent
from llm_providers import (
    DEFAULT_LLM_PROVIDER,
    default_model_for_provider,
    infer_llm_provider_from_model,
    normalize_llm_provider,
    normalize_model_name,
)


@dataclass
class SessionState:
    agent: RenetaAgent | None = None
    uploaded_files: list[str] = field(default_factory=list)
    selected_mcp_servers: list[str] = field(default_factory=list)
    stop_requested: bool = False
    llm_provider: str = field(default_factory=lambda: DEFAULT_LLM_PROVIDER)
    model_name: str = field(default_factory=lambda: default_model_for_provider(DEFAULT_LLM_PROVIDER))
    api_key: str | None = None


def _create_agent(
    session_id: str,
    expected_files: list[str] | None = None,
    llm_provider: str = DEFAULT_LLM_PROVIDER,
    model_name: str | None = None,
    api_key: str | None = None,
) -> RenetaAgent:
    return RenetaAgent(
        session_id=session_id,
        expected_data_lake_files=expected_files or [],
        llm_provider=llm_provider,
        model_name=model_name,
        api_key=api_key,
    )


class SessionManager:
    def __init__(self):
        self._sessions: dict[str, SessionState] = {}
        self._lock = Lock()

    def create_session(self, llm_provider: str = DEFAULT_LLM_PROVIDER) -> str:
        sid = str(uuid.uuid4())
        normalized_provider = normalize_llm_provider(llm_provider)
        with self._lock:
            # Lazy init agent to avoid blocking /session/new.
            self._sessions[sid] = SessionState(
                llm_provider=normalized_provider,
                model_name=default_model_for_provider(normalized_provider),
            )
        return sid

    def has_session(self, sid: str) -> bool:
        return sid in self._sessions

    def get_agent(self, sid: str) -> RenetaAgent:
        # Fast path: already initialized
        with self._lock:
            state = self._sessions[sid]
            if state.agent is not None:
                return state.agent
            expected_files = list(state.uploaded_files)
            llm_provider = state.llm_provider
            model_name = state.model_name
            api_key = state.api_key

        # Slow path: initialize outside lock
        new_agent = _create_agent(
            sid,
            expected_files=expected_files,
            llm_provider=llm_provider,
            model_name=model_name,
            api_key=api_key,
        )
        if expected_files:
            new_agent.set_uploaded_files(expected_files)
        new_agent.set_selected_mcp_servers(state.selected_mcp_servers)

        # Publish initialized agent
        with self._lock:
            state = self._sessions.get(sid)
            if state is None:
                raise KeyError(f"Session not found: {sid}")
            if state.agent is None:
                state.agent = new_agent
            return state.agent

    def add_uploaded_file(self, sid: str, relative_path: str):
        with self._lock:
            state = self._sessions[sid]
            if relative_path not in state.uploaded_files:
                state.uploaded_files.append(relative_path)
            if state.agent is not None:
                state.agent.set_uploaded_files(state.uploaded_files)

    def set_selected_mcp_servers(self, sid: str, server_ids: list[str]):
        selected = sorted({item.strip() for item in server_ids if item and item.strip()})
        with self._lock:
            state = self._sessions[sid]
            if state.selected_mcp_servers == selected:
                if state.agent is not None:
                    state.agent.set_selected_mcp_servers(selected)
                return
            state.selected_mcp_servers = selected
            # The engine can add MCP tools but cannot unregister them cleanly; rebuild on next run.
            state.agent = None

    def set_runtime_config(
        self,
        sid: str,
        llm_provider: str | None = None,
        model_name: str | None = None,
        api_key: str | None = None,
    ):
        normalized_model = normalize_model_name(model_name) if model_name else None
        inferred_provider = infer_llm_provider_from_model(normalized_model) if normalized_model else None
        normalized_provider = normalize_llm_provider(llm_provider or inferred_provider or DEFAULT_LLM_PROVIDER)
        resolved_model = normalized_model or default_model_for_provider(normalized_provider)
        resolved_api_key = (api_key or "").strip() or None

        with self._lock:
            state = self._sessions[sid]
            if (
                state.llm_provider == normalized_provider
                and state.model_name == resolved_model
                and state.api_key == resolved_api_key
            ):
                return
            state.llm_provider = normalized_provider
            state.model_name = resolved_model
            state.api_key = resolved_api_key
            # Recreate the agent on next access so the new backend takes effect.
            state.agent = None

    def request_stop(self, sid: str) -> None:
        with self._lock:
            state = self._sessions[sid]
            state.stop_requested = True
            if state.agent is not None:
                state.agent.request_cancel()

    def clear_stop(self, sid: str) -> None:
        with self._lock:
            state = self._sessions[sid]
            state.stop_requested = False
            if state.agent is not None:
                state.agent.clear_cancel_request()

    def is_stop_requested(self, sid: str) -> bool:
        with self._lock:
            state = self._sessions[sid]
            return bool(state.stop_requested)

    def get_uploaded_files(self, sid: str) -> list[str]:
        with self._lock:
            return list(self._sessions[sid].uploaded_files)

    def delete_session(self, sid: str):
        with self._lock:
            self._sessions.pop(sid, None)

    def cleanup_all(self):
        with self._lock:
            self._sessions.clear()
