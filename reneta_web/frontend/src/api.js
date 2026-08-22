/**
 * API layer: manages sessions and SSE connections.
 *
 * Flow:
 * 1. createSession() -> POST /session/new -> returns session_id
 * 2. streamChat(msg, sid, onEvent) -> GET /chat/stream?... -> continuous callbacks
 */

const EXPLICIT_BASE = import.meta.env.VITE_API_BASE_URL?.trim();
let cachedBase = EXPLICIT_BASE || "";

function buildBaseCandidates() {
  if (typeof window === "undefined") {
    return [EXPLICIT_BASE || "http://127.0.0.1:8000"].filter(Boolean);
  }

  const { protocol, hostname, port, origin } = window.location;
  const inferred = [
    EXPLICIT_BASE,
    port === "8000" ? origin : `${protocol}//${hostname}:8000`,
    "http://127.0.0.1:8000",
    "http://localhost:8000",
  ].filter(Boolean);

  return [...new Set(inferred)];
}

function normalizeErrorText(text) {
  const raw = String(text || "").trim();
  if (!raw) return "Request failed";

  try {
    const parsed = JSON.parse(raw);
    const detail = parsed?.detail;
    if (typeof detail === "string") {
      if (detail === "Not Found") {
        return "Endpoint not found. The backend may not have been restarted with the latest version.";
      }
      return detail;
    }
    if (detail && typeof detail === "object") {
      return JSON.stringify(detail);
    }
  } catch {
    // Keep raw text if it is not JSON.
  }

  if (raw.includes("Not Found")) {
    return "Endpoint not found. The backend may not have been restarted with the latest version.";
  }
  return raw;
}

async function apiFetch(path, init = {}) {
  const bases = cachedBase ? [cachedBase, ...buildBaseCandidates()] : buildBaseCandidates();
  let lastError = null;

  for (const base of [...new Set(bases)]) {
    try {
      const response = await fetch(`${base}${path}`, {
        credentials: "include",
        ...init,
      });
      if (response.ok) {
        cachedBase = base;
        return response;
      }

      const text = await response.text();
      const message = normalizeErrorText(text);
      lastError = new Error(message || `${response.status} ${response.statusText}`);

      if (response.status !== 404) {
        throw lastError;
      }
    } catch (error) {
      lastError = error instanceof Error ? error : new Error(String(error));
    }
  }

  throw lastError || new Error("Unable to connect to the backend service");
}

export function resolveApiUrl(path) {
  const base = cachedBase || buildBaseCandidates()[0] || "http://127.0.0.1:8000";
  return `${base}${path}`;
}

export async function createSession(
  llmProvider = "deepseek",
  projectId = "default",
  agentProfile = "general",
  workspaceScope = "chatbox",
) {
  const res = await apiFetch("/session/new", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      llm_provider: llmProvider,
      project_id: projectId,
      agent_profile: agentProfile,
      workspace_scope: workspaceScope,
    }),
  });
  const data = await res.json();
  return data.session_id;
}

export async function listSessions(workspaceScope = "chatbox") {
  const query = workspaceScope ? `?workspace_scope=${encodeURIComponent(workspaceScope)}` : "";
  const res = await apiFetch(`/sessions${query}`);
  return res.json();
}

export async function listProjects() {
  const res = await apiFetch("/projects");
  return res.json();
}

export async function createProject(name) {
  const res = await apiFetch("/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  return res.json();
}

export async function updateProjectMcpDispatch(projectId, selectedMcpServers) {
  const res = await apiFetch(`/projects/${projectId}/mcp-dispatch`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ selected_mcp_servers: selectedMcpServers || [] }),
  });
  return res.json();
}

export async function scoreEnzymeCandidates(sessionId, candidates) {
  const res = await apiFetch("/enzyme-engineering/score-candidates", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, candidates }),
  });
  return res.json();
}

export async function fetchEnzymeVector(sessionId, accession) {
  const res = await apiFetch("/enzyme-engineering/fetch-vector", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, accession }),
  });
  return res.json();
}

export async function fetchEnzymeStructure(sessionId, accession) {
  const res = await apiFetch("/enzyme-engineering/fetch-structure", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, accession }),
  });
  return res.json();
}

export async function predictEnzymeStructure(sessionId, candidate) {
  const res = await apiFetch("/enzyme-engineering/predict-structure", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      candidate_id: candidate.id,
      candidate_name: candidate.name,
      sequence: candidate.sequence,
    }),
  });
  return res.json();
}

export async function deleteProject(projectId) {
  const res = await apiFetch(`/projects/${projectId}`, { method: "DELETE" });
  return res.json();
}

export async function listProjectFiles(projectId) {
  const res = await apiFetch(`/projects/${projectId}/files`);
  return res.json();
}

export async function uploadProjectFiles(projectId, files) {
  if (!Array.isArray(files) || files.length === 0) {
    throw new Error("No files selected");
  }
  const form = new FormData();
  for (const file of files) {
    form.append("files", file);
  }
  const res = await apiFetch(`/projects/${projectId}/upload`, {
    method: "POST",
    body: form,
  });
  return res.json();
}

export async function attachProjectFiles(sessionId, relativePaths) {
  const res = await apiFetch(`/session/${sessionId}/project-files`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ relative_paths: relativePaths }),
  });
  return res.json();
}

export async function getSessionHistory(sessionId) {
  const res = await apiFetch(`/session/${sessionId}/history`);
  return res.json();
}

export async function deleteSession(sessionId) {
  const res = await apiFetch(`/session/${sessionId}`, {
    method: "DELETE",
  });
  return res.json();
}

export async function updateSessionRuntimeConfig(sessionId, { llmProvider, modelName, apiKey = "" }) {
  const res = await apiFetch(`/session/${sessionId}/runtime-config`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      llm_provider: llmProvider,
      model_name: modelName,
      api_key: apiKey,
    }),
  });
  return res.json();
}

async function uploadSessionBatch(sessionId, files) {
  const form = new FormData();
  for (const file of files) {
    form.append("files", file);
  }
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), 10 * 60 * 1000);

  try {
    const res = await apiFetch(`/session/${sessionId}/upload`, {
      method: "POST",
      body: form,
      signal: controller.signal,
    });
    if (!res.ok) {
      const text = await res.text();
      throw new Error(normalizeErrorText(text) || "Upload failed");
    }
    return res.json();
  } catch (error) {
    if (error?.name === "AbortError") {
      throw new Error("Upload timed out after 10 minutes. Please retry this file or refresh the page and start a new session.");
    }
    throw error;
  } finally {
    window.clearTimeout(timeoutId);
  }
}

export async function uploadSessionFiles(sessionId, files, options = {}) {
  if (!Array.isArray(files) || files.length === 0) {
    throw new Error("No files selected");
  }

  const { onProgress } = options;
  const uploaded = [];

  for (let idx = 0; idx < files.length; idx += 1) {
    const file = files[idx];
    onProgress?.({
      current: idx + 1,
      total: files.length,
      fileName: file.name,
    });
    const batchRes = await uploadSessionBatch(sessionId, [file]);
    if (Array.isArray(batchRes?.files)) {
      uploaded.push(...batchRes.files);
    }
  }

  return {
    files: uploaded,
    uploaded_count: uploaded.length,
  };
}

export async function uploadSessionFile(sessionId, file) {
  return uploadSessionFiles(sessionId, [file]);
}

export async function stopSessionRun(sessionId) {
  const res = await apiFetch(`/session/${sessionId}/stop`, {
    method: "POST",
  });
  return res.json();
}

export async function listMetabolomicsTools() {
  const res = await apiFetch("/metabolomics/tools");
  return res.json();
}

export async function listMcpServers() {
  const res = await apiFetch("/mcp/servers");
  return res.json();
}

export async function generateScmetaMcp() {
  const res = await apiFetch("/metabolomics/scmeta/generate", { method: "POST" });
  return res.json();
}

export async function generateMcpByConverter({ toolName, llmProvider = "deepseek", manualPdf = null }) {
  const form = new FormData();
  form.append("tool_name", toolName);
  form.append("llm_provider", llmProvider);
  if (manualPdf) {
    form.append("manual_pdf", manualPdf);
  }
  const res = await apiFetch("/mcp/converter/generate", {
    method: "POST",
    body: form,
  });
  return res.json();
}

/**
 * Sends a message and receives streaming responses through SSE.
 * @param {string} message
 * @param {string} sessionId
 * @param {function} onEvent - Callback triggered for each event.
 *   Event shape: { type: 'thinking'|'code'|'tool_use'|'result'|'error'|'done', ... }
 * @returns {function} cancel - Call to close the connection.
 */
export function streamChat(message, sessionId, onEvent, options = {}) {
  const base = cachedBase || buildBaseCandidates()[0] || "http://127.0.0.1:8000";
  const params = new URLSearchParams({
    message,
    session_id: sessionId,
    selected_mcp_servers: (options.selectedMcpServers || []).join(","),
  });
  const url = `${base}/chat/stream?${params}`;

  const source = new EventSource(url);
  let sawTerminalEvent = false;
  let sawAnyMessage = false;

  source.onmessage = (e) => {
    try {
      const event = JSON.parse(e.data);
      sawAnyMessage = true;
      onEvent(event);
      if (event.type === "done" || event.type === "error") {
        sawTerminalEvent = true;
        source.close();
      }
    } catch (err) {
      console.error("SSE parse error", err);
    }
  };

  source.onerror = () => {
    if (sawTerminalEvent || source.readyState === EventSource.CLOSED) {
      return;
    }
    if (sawAnyMessage) {
      source.close();
      return;
    }
    onEvent({ type: "error", content: "Connection error" });
    source.close();
  };

  // Return the cancel function.
  return () => source.close();
}
