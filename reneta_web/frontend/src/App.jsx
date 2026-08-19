import { useEffect, useRef, useState } from "react";
import ChatBox from "./ChatBox";
import McpStudio from "./McpStudio";
import ProjectData from "./ProjectData";
import RemoteLab from "./RemoteLab";
import {
  createProject,
  createSession,
  deleteProject,
  deleteSession,
  listProjects,
  listSessions,
  updateProjectMcpDispatch,
} from "./api";
import "./styles.css";

const EMPTY_TOKEN_USAGE = {
  input_tokens: 0,
  output_tokens: 0,
  total_tokens: 0,
  estimated: true,
};

function conversationFromSession(session) {
  return {
    id: session.session_id,
    sessionId: session.session_id,
    projectId: session.project_id || "default",
    title: session.title || "New conversation",
    isStreaming: Boolean(session.is_running),
    tokenUsage: { ...EMPTY_TOKEN_USAGE, ...(session.token_usage || {}) },
  };
}

export default function App() {
  const [activePage, setActivePage] = useState("chat");
  const [conversations, setConversations] = useState([]);
  const [projects, setProjects] = useState([]);
  const [projectMcpSelections, setProjectMcpSelections] = useState({});
  const [mcpDispatchState, setMcpDispatchState] = useState({ status: "idle", message: "" });
  const [activeProjectId, setActiveProjectId] = useState("default");
  const [activeConversationId, setActiveConversationId] = useState(null);
  const [isCreatingConversation, setIsCreatingConversation] = useState(false);
  const [newProjectName, setNewProjectName] = useState("");
  const [isCreatingProject, setIsCreatingProject] = useState(false);
  const didCreateInitialConversation = useRef(false);

  const createConversation = async () => {
    if (isCreatingConversation) return;
    setIsCreatingConversation(true);
    try {
      const sessionId = await createSession("deepseek", activeProjectId, "general", "chatbox");
      const conversation = {
        id: sessionId,
        sessionId,
        projectId: activeProjectId,
        title: "New conversation",
        isStreaming: false,
        tokenUsage: EMPTY_TOKEN_USAGE,
      };
      setConversations((prev) => [conversation, ...prev]);
      setProjects((prev) => prev.map((project) => (
        project.id === activeProjectId
          ? { ...project, conversation_count: (project.conversation_count || 0) + 1 }
          : project
      )));
      setActiveConversationId(sessionId);
      setActivePage("chat");
    } catch (error) {
      console.error("Failed to create conversation:", error);
    } finally {
      setIsCreatingConversation(false);
    }
  };

  useEffect(() => {
    if (didCreateInitialConversation.current) return;
    didCreateInitialConversation.current = true;
    let isActive = true;

    const restoreConversations = async () => {
      try {
        const [projectPayload, sessionPayload, enzymeSessionPayload] = await Promise.all([
          listProjects(),
          listSessions(),
          listSessions("enzyme-engineering").catch(() => ({ sessions: [] })),
        ]);
        const restoredProjects = projectPayload.projects || [];
        const restoredSessions = sessionPayload.sessions || [];
        const sessionsForToolSelections = [...restoredSessions, ...(enzymeSessionPayload.sessions || [])];
        const restored = restoredSessions.map(conversationFromSession);
        const restoredToolSelections = restoredProjects.reduce((selections, project) => {
          const selectedMcpServers = project.selected_mcp_servers || [];
          if (selectedMcpServers.length > 0) {
            selections[project.id] = selectedMcpServers;
          }
          return selections;
        }, {});
        const selectionsWithLegacySessions = sessionsForToolSelections.reduce((selections, session) => {
          const projectId = session.project_id || "default";
          const selectedMcpServers = session.selected_mcp_servers || [];
          if (!selections[projectId] && selectedMcpServers.length > 0) {
            selections[projectId] = selectedMcpServers;
          }
          return selections;
        }, restoredToolSelections);
        if (!isActive) return;
        const defaultProject = restoredProjects.find((project) => project.is_default) || restoredProjects[0];
        setProjects(restoredProjects);
        setProjectMcpSelections(selectionsWithLegacySessions);
        setActiveProjectId(defaultProject?.id || "default");
        if (restored.length > 0) {
          setConversations(restored);
          const firstConversation = restored.find((conversation) => conversation.projectId === defaultProject?.id) || restored[0];
          setActiveConversationId(firstConversation.id);
        } else {
          createConversation();
        }
      } catch (error) {
        console.warn("Failed to restore persisted conversations:", error);
        if (isActive) createConversation();
      }
    };

    restoreConversations();
    return () => {
      isActive = false;
    };
  }, []);

  const updateConversation = (conversationId, changes) => {
    setConversations((prev) => {
      const conversation = prev.find((item) => item.id === conversationId);
      if (!conversation || Object.entries(changes).every(([key, value]) => conversation[key] === value)) {
        return prev;
      }
      return prev.map((item) => (item.id === conversationId ? { ...item, ...changes } : item));
    });
  };

  const deleteConversation = async (conversationId) => {
    const conversation = conversations.find((item) => item.id === conversationId);
    if (!conversation || conversation.isStreaming) return;

    setConversations((prev) => prev.filter((item) => item.id !== conversationId));
    setProjects((prev) => prev.map((project) => (
      project.id === conversation.projectId
        ? { ...project, conversation_count: Math.max(0, (project.conversation_count || 0) - 1) }
        : project
    )));
    if (activeConversationId === conversationId) {
      const nextConversation = conversations.find((item) => item.id !== conversationId);
      setActiveConversationId(nextConversation?.id || null);
    }

    try {
      await deleteSession(conversation.sessionId);
    } catch (error) {
      console.warn("Failed to delete backend session:", error);
    }
  };

  const submitNewProject = async (event) => {
    event.preventDefault();
    const name = newProjectName.trim();
    if (!name || isCreatingProject) return;
    setIsCreatingProject(true);
    try {
      const project = await createProject(name);
      setProjects((prev) => [...prev, project]);
      setActiveProjectId(project.id);
      setActiveConversationId(null);
      setActivePage("chat");
      setNewProjectName("");
    } catch (error) {
      console.error("Failed to create project:", error);
    } finally {
      setIsCreatingProject(false);
    }
  };

  const removeProject = async (projectId) => {
    if (projectId === "default") return;
    try {
      const result = await deleteProject(projectId);
      const movedIds = new Set(result.moved_session_ids || []);
      const movedConversationIds = conversations.filter((conversation) => movedIds.has(conversation.id));
      setProjects((prev) => prev
        .filter((project) => project.id !== projectId)
        .map((project) => (
          project.id === (result.destination_project_id || "default")
            ? { ...project, conversation_count: (project.conversation_count || 0) + movedConversationIds.length }
            : project
        )));
      setConversations((prev) => prev.map((conversation) => (
        movedIds.has(conversation.id) ? { ...conversation, projectId: result.destination_project_id || "default" } : conversation
      )));
      setProjectMcpSelections((prev) => {
        const next = { ...prev };
        const destinationProjectId = result.destination_project_id || "default";
        if (!next[destinationProjectId] && next[projectId]) next[destinationProjectId] = next[projectId];
        delete next[projectId];
        return next;
      });
      if (activeProjectId === projectId) {
        setActiveProjectId(result.destination_project_id || "default");
        const movedConversation = conversations.find((conversation) => movedIds.has(conversation.id));
        setActiveConversationId(movedConversation?.id || null);
      }
    } catch (error) {
      console.error("Failed to delete project:", error);
    }
  };

  const activeConversation = conversations.find((item) => item.id === activeConversationId) || null;
  const projectConversations = conversations.filter((conversation) => conversation.projectId === activeProjectId);
  const activeProject = projects.find((project) => project.id === activeProjectId) || null;
  const activeProjectMcpServers = projectMcpSelections[activeProjectId] || [];

  const updateActiveProjectMcpSelection = async (nextSelection) => {
    if (mcpDispatchState.status === "saving") return;
    const previousSelection = projectMcpSelections[activeProjectId] || [];
    const selectedMcpServers = [...new Set(
      typeof nextSelection === "function" ? nextSelection(previousSelection) : (nextSelection || [])
    )];
    const unchanged = selectedMcpServers.length === previousSelection.length
      && selectedMcpServers.every((serverId) => previousSelection.includes(serverId));
    if (unchanged) return;

    setProjectMcpSelections((current) => ({ ...current, [activeProjectId]: selectedMcpServers }));
    setMcpDispatchState({ status: "saving", message: "Connecting MCP tools to this project..." });
    try {
      const result = await updateProjectMcpDispatch(activeProjectId, selectedMcpServers);
      const persistedSelection = result.selected_mcp_servers || [];
      setProjectMcpSelections((current) => ({ ...current, [activeProjectId]: persistedSelection }));
      setMcpDispatchState({
        status: "connected",
        message: persistedSelection.length > 0
          ? `${persistedSelection.length} MCP tool(s) connected to Chatbox and Remote Lab.`
          : "All MCP tools have been disconnected from this project.",
      });
    } catch (error) {
      setProjectMcpSelections((current) => ({ ...current, [activeProjectId]: previousSelection }));
      setMcpDispatchState({ status: "error", message: `Unable to update project dispatch: ${String(error.message || error)}` });
    }
  };

  return (
    <div className="app">
      <div className="app-shell">
        <aside className="app-sidebar">
          <div className="sidebar-brand">
            <div className="nav-title">Reneta</div>
            <div className="nav-subtitle">Biomedical research workspace</div>
          </div>
          <nav className="nav-actions">
            <button
              type="button"
              className={`nav-btn ${activePage === "chat" ? "nav-btn-active" : ""}`}
              onClick={() => setActivePage("chat")}
            >
              Chatbox
            </button>
            <button
              type="button"
              className={`nav-btn ${activePage === "mcp" ? "nav-btn-active" : ""}`}
              onClick={() => setActivePage("mcp")}
            >
              Available Tool Studio
            </button>
            <button
              type="button"
              className={`nav-btn ${activePage === "remote-lab" ? "nav-btn-active" : ""}`}
              onClick={() => setActivePage("remote-lab")}
            >
              Remote Lab
            </button>
          </nav>

          <section className="project-sidebar" aria-label="Projects">
            <div className="project-sidebar-header">Projects</div>
            <div className="project-list">
              {projects.map((project) => (
                <div
                  key={project.id}
                  className={`project-item ${project.id === activeProjectId ? "project-item-active" : ""}`}
                >
                  <button
                    type="button"
                    className="project-select"
                    onClick={() => {
                      setActiveProjectId(project.id);
                      setActiveConversationId(
                        conversations.find((conversation) => conversation.projectId === project.id)?.id || null
                      );
                      setActivePage("chat");
                    }}
                    title={project.name}
                  >
                    <span className="project-name">{project.name}</span>
                    <span className="project-count">{project.conversation_count || 0}</span>
                  </button>
                  {!project.is_default && (
                    <button
                      type="button"
                      className="project-delete"
                      onClick={() => removeProject(project.id)}
                      title="Delete project and move its conversations to General"
                      aria-label={`Delete project ${project.name}`}
                    >
                      x
                    </button>
                  )}
                </div>
              ))}
            </div>
            <form className="project-create-form" onSubmit={submitNewProject}>
              <input
                value={newProjectName}
                onChange={(event) => setNewProjectName(event.target.value)}
                placeholder="New project"
                maxLength={80}
                aria-label="New project name"
              />
              <button type="submit" disabled={!newProjectName.trim() || isCreatingProject} title="Create project">
                +
              </button>
            </form>
          </section>

          <section className="project-data-sidebar" aria-label="Project data">
            <div className="project-data-sidebar-header">Project Data</div>
            <button
              type="button"
              className={`project-data-nav-btn ${activePage === "data" ? "project-data-nav-btn-active" : ""}`}
              onClick={() => setActivePage("data")}
            >
              <span>Data Manager</span>
              <span>{activeProject?.name || "Project"}</span>
            </button>
          </section>

          <section className="conversation-sidebar" aria-label="Conversations">
            <div className="conversation-sidebar-header">
              <span>Conversations</span>
              <button
                type="button"
                className="new-conversation-btn"
                onClick={createConversation}
                disabled={isCreatingConversation}
                title="Start a new conversation"
              >
                {isCreatingConversation ? "..." : "+"}
              </button>
            </div>
            <div className="conversation-session-list">
              {projectConversations.map((conversation) => (
                <div
                  key={conversation.id}
                  className={`conversation-session ${conversation.id === activeConversationId ? "conversation-session-active" : ""}`}
                >
                  <button
                    type="button"
                    className="conversation-session-select"
                    onClick={() => {
                      setActiveConversationId(conversation.id);
                      setActivePage("chat");
                    }}
                    title={conversation.title}
                  >
                    <span className="conversation-session-title">{conversation.title}</span>
                    <span className="conversation-session-meta">
                      {conversation.isStreaming ? "Running" : `${conversation.tokenUsage?.total_tokens || 0} tok`}
                    </span>
                  </button>
                  <button
                    type="button"
                    className="conversation-session-delete"
                    onClick={() => deleteConversation(conversation.id)}
                    disabled={conversation.isStreaming}
                    title={conversation.isStreaming ? "Stop the run before deleting this conversation" : "Delete conversation"}
                    aria-label={`Delete ${conversation.title}`}
                  >
                    x
                  </button>
                </div>
              ))}
            </div>
          </section>
        </aside>

        <div className="page-shell">
          <div style={{ display: activePage === "chat" ? "block" : "none", height: "100%" }}>
            {conversations.map((conversation) => (
              <div
                key={conversation.id}
                className="conversation-workspace"
                hidden={conversation.id !== activeConversationId}
              >
                <ChatBox
                  sessionId={conversation.sessionId}
                  selectedMcpServers={activeProjectMcpServers}
                  onTitleChange={(title) => {
                    if (conversation.title === "New conversation") {
                      updateConversation(conversation.id, { title });
                    }
                  }}
                  onStreamingChange={(isStreaming) => updateConversation(conversation.id, { isStreaming })}
                  onSessionStateChange={(state) => updateConversation(conversation.id, state)}
                />
              </div>
            ))}
            {!activeConversation && (
              <div className="empty-project-workspace">
                <button type="button" onClick={createConversation} disabled={isCreatingConversation}>
                  {isCreatingConversation ? "Creating..." : "New conversation"}
                </button>
              </div>
            )}
          </div>
          <div style={{ display: activePage === "mcp" ? "block" : "none", height: "100%" }}>
            <McpStudio
              selectedMcpServers={activeProjectMcpServers}
              onSelectedMcpServersChange={updateActiveProjectMcpSelection}
              dispatchState={mcpDispatchState}
              onOpenChat={() => setActivePage("chat")}
            />
          </div>
          <div style={{ display: activePage === "data" ? "block" : "none", height: "100%" }}>
            <ProjectData
              project={activeProject}
              sessionId={activeConversation?.sessionId || null}
              onCreateConversation={createConversation}
            />
          </div>
          <div style={{ display: activePage === "remote-lab" ? "block" : "none", height: "100%" }}>
            <RemoteLab project={activeProject} selectedMcpServers={activeProjectMcpServers} />
          </div>
        </div>
      </div>
    </div>
  );
}
