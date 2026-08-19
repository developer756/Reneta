import { useState, useEffect, useRef } from "react";
import {
  getSessionHistory,
  resolveApiUrl,
  stopSessionRun,
  streamChat,
  updateSessionRuntimeConfig,
  uploadSessionFiles,
} from "./api";

const MODEL_OPTIONS = [
  { value: "gpt-5.5", label: "GPT-5.5", provider: "openai" },
  { value: "gpt-5.4", label: "GPT-5.4", provider: "openai" },
  { value: "deepseek-v4-flash", label: "DeepSeek V4 Flash", provider: "deepseek" },
  { value: "deepseek-v4-pro", label: "DeepSeek V4 Pro", provider: "deepseek" },
];

const DEFAULT_MODEL_NAME = "deepseek-v4-flash";

export default function ChatBox({
  sessionId,
  selectedMcpServers = [],
  onTitleChange,
  onStreamingChange,
  onSessionStateChange,
  workspaceTitle = "Reneta",
  workspaceSubtitle = "Conversation + Structured Reasoning",
  inputPlaceholder = "Enter a biomedical task, e.g.: Predict ADMET for CC(C)CC1=CC=C(C=C1)C(C)C(=O)O",
  uploadsEnabled = true,
  initialInput = "",
  autoSubmitInitialInput = false,
  embedded = false,
  assistantMessageLabel = "Reneta Agent Results",
  onFinalResult,
  autoRunRequest,
}) {
  const [modelName, setModelName] = useState(DEFAULT_MODEL_NAME);
  const [apiKey, setApiKey] = useState("");
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadStatus, setUploadStatus] = useState("");
  const [selectedFiles, setSelectedFiles] = useState([]);
  const [uploadedFiles, setUploadedFiles] = useState([]);
  const [activeAssistantIndex, setActiveAssistantIndex] = useState(null);
  const [isHistoryLoaded, setIsHistoryLoaded] = useState(false);
  const [sessionCopied, setSessionCopied] = useState(false);
  const [tokenUsage, setTokenUsage] = useState({
    input_tokens: 0,
    output_tokens: 0,
    total_tokens: 0,
    estimated: true,
  });
  const cancelRef = useRef(null);
  const restoredRunRef = useRef(false);
  const sessionStateChangeRef = useRef(onSessionStateChange);
  const fileInputRef = useRef(null);
  const folderInputRef = useRef(null);
  const conversationBottomRef = useRef(null);
  const reasoningBottomRef = useRef(null);
  const processedAutoRunIdRef = useRef(null);
  const submittedInitialInputSessionRef = useRef(null);

  useEffect(() => {
    sessionStateChangeRef.current = onSessionStateChange;
  }, [onSessionStateChange]);

  useEffect(() => () => cancelRef.current?.(), []);

  useEffect(() => {
    onStreamingChange?.(isStreaming);
  }, [isStreaming, onStreamingChange]);

  const applySessionHistory = (history) => {
    const nextMessages = Array.isArray(history.messages) ? history.messages : [];
    const nextUsage = {
      input_tokens: 0,
      output_tokens: 0,
      total_tokens: 0,
      estimated: true,
      ...(history.token_usage || {}),
    };
    setMessages(nextMessages);
    setTokenUsage(nextUsage);
    if (history.model_name && MODEL_OPTIONS.some((option) => option.value === history.model_name)) {
      setModelName(history.model_name);
    }
    const latestAssistantIndex = nextMessages.map((message, index) => (
      message.role === "assistant" ? index : null
    )).filter((index) => index != null).pop();
    setActiveAssistantIndex(latestAssistantIndex ?? null);
    sessionStateChangeRef.current?.({
      title: history.title || "New conversation",
      isStreaming: Boolean(history.is_running),
      tokenUsage: nextUsage,
    });
    // Replay persisted result events so embedded workspaces can rebuild structured panels after reload.
    nextMessages.forEach((message) => {
      if (message.role !== "assistant") return;
      const resultSteps = (message.steps || [])
        .filter((step) => step.type === "result" && step.content)
        .map((step) => step.content);
      const content = message.content || resultSteps.at(-1) || "";
      if (content) onFinalResult?.({ content, artifacts: [], fromHistory: true });
    });
  };

  useEffect(() => {
    let isActive = true;
    setIsHistoryLoaded(false);
    getSessionHistory(sessionId)
      .then((history) => {
        if (!isActive) return;
        restoredRunRef.current = Boolean(history.is_running);
        applySessionHistory(history);
        if (!history.messages?.length && initialInput.trim()) {
          setInput((current) => current.trim() ? current : initialInput.trim());
        }
        setIsStreaming(Boolean(history.is_running));
        setIsHistoryLoaded(true);
      })
      .catch((error) => {
        console.warn("Failed to restore session history:", error);
        if (isActive) setIsHistoryLoaded(true);
      });
    return () => {
      isActive = false;
    };
  }, [initialInput, sessionId]);

  useEffect(() => {
    if (!isStreaming || !restoredRunRef.current) return undefined;
    let isActive = true;
    const refreshHistory = async () => {
      try {
        const history = await getSessionHistory(sessionId);
        if (!isActive) return;
        applySessionHistory(history);
        if (!history.is_running) {
          restoredRunRef.current = false;
          setIsStreaming(false);
        }
      } catch (error) {
        console.warn("Failed to refresh a resumed session:", error);
      }
    };
    refreshHistory();
    const timerId = window.setInterval(refreshHistory, 2000);
    return () => {
      isActive = false;
      window.clearInterval(timerId);
    };
  }, [isStreaming, sessionId]);

  // Auto-scroll to the latest message.
  useEffect(() => {
    conversationBottomRef.current?.scrollIntoView({ behavior: "smooth" });
    reasoningBottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const sendMessage = async (messageOverride = "") => {
    const requestText = (messageOverride || input).trim();
    if (!requestText || isStreaming || !sessionId || isUploading) return;

    const selectedModel = MODEL_OPTIONS.find((option) => option.value === modelName) || MODEL_OPTIONS[0];

    try {
      await updateSessionRuntimeConfig(sessionId, {
        llmProvider: selectedModel.provider,
        modelName: selectedModel.value,
        apiKey,
      });
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", steps: [{ type: "error", content: String(err) }], done: true },
      ]);
      return;
    }

    let finalMessage = requestText;
    if (selectedFiles.length > 0) {
      const uploadedSignatures = new Set(
        uploadedFiles.map((f) => `${f.name}::${f.size}::${f.lastModified}`)
      );
      const pendingFiles = selectedFiles.filter(
        (f) => !uploadedSignatures.has(`${f.name}::${f.size}::${f.lastModified}`)
      );

      if (pendingFiles.length > 0) {
        setIsUploading(true);
        setUploadStatus(`Uploading 1/${pendingFiles.length}...`);
        try {
          const uploadRes = await uploadSessionFiles(sessionId, pendingFiles, {
            onProgress: ({ current, total, fileName }) => {
              setUploadStatus(`Uploading ${current}/${total}: ${fileName}`);
            },
          });
          const uploadedNow = pendingFiles.map((f, idx) => ({
            ...(uploadRes?.files?.[idx] || {}),
            name: f.name,
            size: f.size,
            lastModified: f.lastModified,
          }));
          setUploadedFiles((prev) => [...prev, ...uploadedNow]);
        } catch (err) {
          setMessages((prev) => [
            ...prev,
            { role: "assistant", steps: [{ type: "error", content: String(err) }], done: true },
          ]);
          setUploadStatus("");
          setIsUploading(false);
          return;
        }
        setUploadStatus("");
        setIsUploading(false);
      }

      finalMessage = `${finalMessage}\n\n[Use uploaded files: ${selectedFiles
        .map((f) => f.name)
        .join(", ")}]`;
    }

    const userMsg = { role: "user", content: requestText };
    const agentMsg = {
      role: "assistant",
      steps: [],   // Each step: { type, content, lang?, tool? }
      done: false,
    };

    setMessages((prev) => {
      const next = [...prev, userMsg, agentMsg];
      setActiveAssistantIndex(next.length - 1);
      return next;
    });
    setIsStreaming(true);
    restoredRunRef.current = false;
    onTitleChange?.(requestText.replace(/\s+/g, " ").slice(0, 56));
    if (!messageOverride) setInput("");

    const cancel = streamChat(finalMessage, sessionId, (event) => {
      if (event.type === "heartbeat") return;

      if (event.type === "usage") {
        const nextUsage = {
          input_tokens: 0,
          output_tokens: 0,
          total_tokens: 0,
          estimated: true,
          ...(event.usage || {}),
        };
        setTokenUsage(nextUsage);
        sessionStateChangeRef.current?.({ tokenUsage: nextUsage, isStreaming: true });
        return;
      }

      if (event.type === "done") {
        setIsStreaming(false);
        sessionStateChangeRef.current?.({ isStreaming: false });
        setMessages((prev) => {
          const msgs = [...prev];
          msgs[msgs.length - 1] = { ...msgs[msgs.length - 1], done: true };
          return msgs;
        });
        return;
      }

      if (event.type === "result") {
        onFinalResult?.({
          content: event.content || "",
          artifacts: Array.isArray(event.artifacts) ? event.artifacts : [],
        });
      }

      if (event.type === "error") {
        setIsStreaming(false);
        sessionStateChangeRef.current?.({ isStreaming: false });
        setMessages((prev) => {
          const msgs = [...prev];
          const last = msgs[msgs.length - 1];
          msgs[msgs.length - 1] = {
            ...last,
            done: true,
            steps: [...last.steps, event],
          };
          return msgs;
        });
        return;
      }

      // Append each event to the latest assistant message.
      setMessages((prev) => {
        const msgs = [...prev];
        const last = msgs[msgs.length - 1];
        const steps = last.steps || [];

        msgs[msgs.length - 1] = {
          ...last,
          steps: [...steps, event],
        };
        return msgs;
      });
    }, { selectedMcpServers });

    cancelRef.current = cancel;
  };

  useEffect(() => {
    if (!autoRunRequest?.id || !autoRunRequest?.message || isStreaming || isUploading) return;
    if (processedAutoRunIdRef.current === autoRunRequest.id) return;
    processedAutoRunIdRef.current = autoRunRequest.id;
    sendMessage(autoRunRequest.message);
  }, [autoRunRequest, isStreaming, isUploading]);

  useEffect(() => {
    if (!autoSubmitInitialInput || !isHistoryLoaded || !sessionId || !initialInput.trim()) return;
    if (isStreaming || isUploading || messages.length > 0) return;
    if (submittedInitialInputSessionRef.current === sessionId) return;
    submittedInitialInputSessionRef.current = sessionId;
    sendMessage(initialInput);
  }, [autoSubmitInitialInput, initialInput, isHistoryLoaded, isStreaming, isUploading, messages.length, sessionId]);

  const stopCurrentRun = async () => {
    if (sessionId) {
      try {
        await stopSessionRun(sessionId);
      } catch (err) {
        console.warn("Failed to notify backend stop:", err);
      }
    }
    cancelRef.current?.();
    cancelRef.current = null;
    setIsStreaming(false);
    sessionStateChangeRef.current?.({ isStreaming: false });
    setMessages((prev) => {
      if (prev.length === 0) return prev;
      const msgs = [...prev];
      const last = msgs[msgs.length - 1];
      if (last?.role !== "assistant" || last.done) return prev;
      msgs[msgs.length - 1] = {
        ...last,
        done: true,
        steps: [...last.steps, { type: "error", content: "Run cancelled by user." }],
      };
      return msgs;
    });
  };

  const handleKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  const appendSelectedFiles = (incomingFiles) => {
    setSelectedFiles((prev) => {
      const merged = [...prev];
      const seen = new Set(prev.map((f) => `${f.name}::${f.size}::${f.lastModified}`));
      for (const file of incomingFiles) {
        const key = `${file.name}::${file.size}::${file.lastModified}`;
        if (!seen.has(key)) {
          merged.push(file);
          seen.add(key);
        }
      }
      return merged;
    });
    setUploadedFiles([]);
  };

  const onFileChange = (e) => {
    const files = Array.from(e.target.files || []);
    appendSelectedFiles(files);
    e.target.value = "";
  };

  const onFolderChange = (e) => {
    const files = Array.from(e.target.files || []);
    appendSelectedFiles(files);
    e.target.value = "";
  };

  const copySessionId = async () => {
    if (!sessionId) return;
    try {
      await navigator.clipboard.writeText(sessionId);
      setSessionCopied(true);
      window.setTimeout(() => setSessionCopied(false), 1500);
    } catch (err) {
      console.warn("Failed to copy session id:", err);
    }
  };

  const assistantIndexes = messages
    .map((msg, idx) => ({ msg, idx }))
    .filter((item) => item.msg.role === "assistant");
  const selectedModel = MODEL_OPTIONS.find((option) => option.value === modelName) || MODEL_OPTIONS[0];
  const currentAssistant =
    activeAssistantIndex != null && messages[activeAssistantIndex]?.role === "assistant"
      ? messages[activeAssistantIndex]
      : assistantIndexes.length > 0
        ? assistantIndexes[assistantIndexes.length - 1].msg
        : null;

  return (
    <div className={`chat-workspace ${embedded ? "agent-dialogue-workspace" : ""}`}>
      <div className="workspace-header">
        <div>
          <div className="header-title">{workspaceTitle}</div>
          <div className="header-subtitle">{workspaceSubtitle}</div>
        </div>
        <div className="session-badge-wrap">
          <span className="session-badge" title={sessionId || "Initializing"}>
            {sessionId ? `Session ${sessionId}` : "Initializing…"}
          </span>
          {sessionId && (
            <button type="button" className="session-copy-btn" onClick={copySessionId}>
              {sessionCopied ? "Copied" : "Copy"}
            </button>
          )}
          <span
            className="token-usage-badge"
            title={tokenUsage.estimated
              ? "Estimated from the request and streamed output. Provider usage metadata was unavailable."
              : "Reported by the model provider across this session."}
          >
            {`${tokenUsage.total_tokens || 0} ${tokenUsage.estimated ? "estimated tokens" : "tokens"}`}
          </span>
        </div>
      </div>

      <div className={`workspace-body ${embedded ? "agent-dialogue-body" : ""}`}>
        <section className={`conversation-pane ${embedded ? "agent-dialogue-pane" : ""}`}>
          {!embedded && <div className="pane-title">Conversation</div>}
          <div className="conversation-list">
            {messages.map((msg, i) => (
              <ConversationItem
                key={i}
                message={msg}
                isActive={!embedded && i === activeAssistantIndex}
                selectable={!embedded}
                assistantMessageLabel={assistantMessageLabel}
                onSelect={() => msg.role === "assistant" && setActiveAssistantIndex(i)}
              />
            ))}
            {isStreaming && (
              <div className="streaming-indicator">
                <span className="dot" /><span className="dot" /><span className="dot" />
              </div>
            )}
            <div ref={conversationBottomRef} />
          </div>
        </section>

        {!embedded && (
          <section className="reasoning-pane">
            <div className="pane-title">Reasoning</div>
            <div className="reasoning-list">
              {currentAssistant ? (
                <ReasoningPanel steps={currentAssistant.steps} done={currentAssistant.done} />
              ) : (
                <div className="empty-hint">
                  Run a request to see the agent reasoning breakdown.
                </div>
              )}
              <div ref={reasoningBottomRef} />
            </div>
          </section>
        )}
      </div>

      <div className="input-dock">
        <div className="file-row">
          <select
            value={modelName}
            onChange={(e) => setModelName(e.target.value)}
            disabled={isStreaming || isUploading}
            className="runtime-select"
          >
            {MODEL_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          <input
            className="runtime-key-input"
            type="password"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder="Optional API key. Leave blank to use the internal default."
            disabled={isStreaming || isUploading}
            autoComplete="off"
            spellCheck="false"
          />
          {uploadsEnabled && (
            <>
              <input
                ref={fileInputRef}
                className="upload-hidden"
                type="file"
                multiple
                onChange={onFileChange}
                disabled={isStreaming || !sessionId || isUploading}
              />
              <input
                ref={folderInputRef}
                className="upload-hidden"
                type="file"
                multiple
                webkitdirectory="true"
                directory="true"
                onChange={onFolderChange}
                disabled={isStreaming || !sessionId || isUploading}
              />
              <div className="upload-actions">
                <button
                  type="button"
                  className="upload-btn"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={isStreaming || !sessionId || isUploading}
                >
                  📄 Upload Files
                </button>
                <button
                  type="button"
                  className="upload-btn"
                  onClick={() => folderInputRef.current?.click()}
                  disabled={isStreaming || !sessionId || isUploading}
                >
                  📁 Upload Folder
                </button>
              </div>
            </>
          )}
          <span className="file-hint">
            {`Model: ${selectedModel.label} | API key: ${apiKey.trim() ? "custom" : "internal default"} | MCP: ${selectedMcpServers.length} selected | `}
            {uploadsEnabled && selectedFiles.length > 0
              ? `Selected ${selectedFiles.length} file(s): ${selectedFiles
                  .map((f) => f.name)
                  .join(", ")}${uploadedFiles.length > 0 ? " (uploaded)" : ""}`
              : uploadsEnabled ? "Optional: upload one or multiple files for this run" : "Research conversation and protocol planning"}
          </span>
        </div>
        <div className="composer-row">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={inputPlaceholder}
            disabled={isStreaming || !sessionId || isUploading}
            rows={5}
          />
          <button
            onClick={isStreaming ? stopCurrentRun : sendMessage}
            disabled={!sessionId || isUploading || (!isStreaming && !input.trim())}
          >
            {isStreaming ? "Stop" : (isUploading ? (uploadStatus || "Uploading...") : "Run")}
          </button>
        </div>
      </div>
    </div>
  );
}

function ConversationItem({ message, isActive, onSelect, selectable = true, assistantMessageLabel }) {
  if (message.role === "user") {
    return (
      <div className="conversation-item user-item">
        <div className="item-label">User</div>
        <div className="item-content">{message.content}</div>
      </div>
    );
  }

  const finalStep = getAssistantFinalStep(message);
  const content = (
    <>
      <div className="item-top">
        <span className="item-label">{assistantMessageLabel}</span>
      </div>
      <div className="item-content">
        <RenderedFinalResult
          content={finalStep?.content || ""}
          artifacts={Array.isArray(finalStep?.artifacts) ? finalStep.artifacts : []}
        />
      </div>
    </>
  );

  if (!selectable) {
    return <div className="conversation-item assistant-item">{content}</div>;
  }

  return (
    <button
      type="button"
      className={`conversation-item assistant-item ${isActive ? "active-item" : ""}`}
      onClick={onSelect}
    >
      {content}
    </button>
  );
}

function getAssistantFinalStep(message) {
  const result = [...message.steps].reverse().find((s) => s.type === "result");
  if (result?.content) return result;
  const err = [...message.steps].reverse().find((s) => s.type === "error");
  if (err?.content) return err;
  return {
    content: message.done ? "No final result output." : "Running... (final result pending)",
    artifacts: [],
  };
}

function RenderedFinalResult({ content, artifacts = [] }) {
  const blocks = parseMarkdownLikeBlocks(prepareFinalResultContent(content || ""));
  const visualizationArtifacts = getVisualizationArtifacts(artifacts);
  return (
    <div className="final-render">
      {visualizationArtifacts.length > 0 && <ArtifactGallery artifacts={visualizationArtifacts} />}
      {artifacts.length > 0 && <ArtifactDownloads artifacts={artifacts} />}
      {blocks.map((block, idx) => {
        if (block.type === "table") {
          return <ResultTable key={idx} headers={block.headers} rows={block.rows} />;
        }
        return <ResultTextBlock key={idx} content={block.content} />;
      })}
    </div>
  );
}

function ArtifactGallery({ artifacts }) {
  return (
    <div className="artifact-gallery">
      <div className="artifact-title">Generated Figures</div>
      <div className="artifact-gallery-grid">
        {artifacts.map((artifact, idx) => {
          const href = resolveApiUrl(artifact.download_path);
          return (
            <a
              key={`${artifact.root}:${artifact.relative_path}:${idx}`}
              className="artifact-gallery-card"
              href={href}
              target="_blank"
              rel="noreferrer"
            >
              <img
                className="artifact-gallery-image"
                src={href}
                alt={artifact.name || "Generated figure"}
              />
              <div className="artifact-gallery-name">{artifact.name || artifact.relative_path}</div>
            </a>
          );
        })}
      </div>
    </div>
  );
}

function ArtifactDownloads({ artifacts }) {
  return (
    <div className="artifact-panel">
      <div className="artifact-title">Download Files</div>
      <div className="artifact-list">
        {artifacts.map((artifact, idx) => (
          <a
            key={`${artifact.root}:${artifact.relative_path}:${idx}`}
            className="artifact-link"
            href={resolveApiUrl(artifact.download_path)}
            target="_blank"
            rel="noreferrer"
          >
            <span className="artifact-name">{artifact.name || artifact.relative_path}</span>
            <span className="artifact-size">{formatArtifactSize(artifact.size_bytes)}</span>
          </a>
        ))}
      </div>
    </div>
  );
}

function getVisualizationArtifacts(artifacts = []) {
  const imageExts = new Set([".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"]);
  return artifacts.filter((artifact) => {
    const name = String(artifact?.name || "");
    const relativePath = String(artifact?.relative_path || "");
    const ext = name.includes(".") ? `.${name.split(".").pop().toLowerCase()}` : "";
    return imageExts.has(ext) && isOutputArtifactPath(relativePath);
  });
}

function isOutputArtifactPath(relativePath = "") {
  const normalized = String(relativePath || "").replace(/\\/g, "/").toLowerCase();
  if (normalized.startsWith("analysis/")) return true;
  const outputMarkers = ["analysis", "output", "outputs", "result", "results", "report", "reports"];
  return outputMarkers.some((marker) => normalized.includes(marker));
}

function formatArtifactSize(sizeBytes) {
  const size = Number(sizeBytes || 0);
  if (!Number.isFinite(size) || size <= 0) return "0 B";
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(2)} KB`;
  if (size < 1024 * 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(2)} MB`;
  return `${(size / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function ResultTextBlock({ content }) {
  const sections = parseRichTextSections(normalizeForDisplay(content || ""));
  return (
    <div className="result-rich">
      {sections.map((section, idx) => {
        if (section.type === "heading") {
          return (
            <div key={idx} className={`result-heading h${section.level}`}>
              {renderInlineMarkdown(section.text)}
            </div>
          );
        }
        if (section.type === "list") {
          return (
            <ul key={idx} className="result-list">
              {section.items.map((item, i) => (
                <li key={i}>{renderInlineMarkdown(item)}</li>
              ))}
            </ul>
          );
        }
        if (section.type === "quote") {
          return <blockquote key={idx} className="result-quote">{renderInlineMarkdown(section.text)}</blockquote>;
        }
        if (section.type === "sequence") {
          return (
            <div key={idx} className="result-seq-wrap">
              <div className="result-code-lang">Sequence</div>
              <pre className="result-seq">{section.text}</pre>
            </div>
          );
        }
        return <div key={idx} className="result-text">{renderInlineMarkdown(section.text)}</div>;
      })}
    </div>
  );
}

function ResultTable({ headers, rows }) {
  return (
    <div className="result-table-wrap">
      <table className="result-table">
        <thead>
          <tr>
            {headers.map((h, i) => (
              <th key={i}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rIdx) => (
            <tr key={rIdx}>
              {headers.map((_, cIdx) => (
                <td key={cIdx}>{renderInlineMarkdown(row[cIdx] || "")}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function parseMarkdownLikeBlocks(input) {
  const lines = input.split("\n");
  const blocks = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // fenced code block
    if (line.trim().startsWith("```")) {
      const lang = line.trim().slice(3).trim();
      i += 1;
      const codeLines = [];
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      blocks.push({ type: "code", lang, content: codeLines.join("\n") });
      continue;
    }

    // markdown table block
    if (isTableHeaderLine(line) && i + 1 < lines.length && isTableDividerLine(lines[i + 1])) {
      const headerCells = splitTableCells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && isTableRowLine(lines[i])) {
        rows.push(splitTableCells(lines[i]));
        i += 1;
      }
      blocks.push({ type: "table", headers: headerCells, rows });
      continue;
    }

    // plain text block
    const textLines = [line];
    i += 1;
    while (i < lines.length) {
      const atCode = lines[i].trim().startsWith("```");
      const atTable = isTableHeaderLine(lines[i]) && i + 1 < lines.length && isTableDividerLine(lines[i + 1]);
      if (atCode || atTable) break;
      textLines.push(lines[i]);
      i += 1;
    }
    blocks.push({ type: "text", content: textLines.join("\n") });
  }

  return blocks.filter((b) => {
    if (b.type === "text") return b.content.trim().length > 0;
    if (b.type === "code") return b.content.trim().length > 0;
    return true;
  });
}

function isTableHeaderLine(line) {
  const trimmed = line.trim();
  return trimmed.includes("|") && splitTableCells(trimmed).length >= 2;
}

function isTableDividerLine(line) {
  return /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
}

function isTableRowLine(line) {
  const trimmed = line.trim();
  return trimmed.length > 0 && trimmed.includes("|");
}

function splitTableCells(line) {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim());
}

function prepareFinalResultContent(raw) {
  let text = String(raw || "");
  const solutionMatch = text.match(/<solution>([\s\S]*?)<\/solution>/i);
  if (solutionMatch?.[1]) {
    text = solutionMatch[1];
  }

  text = text.replace(/<execute>[\s\S]*?<\/execute>/gi, " ");
  text = text.replace(/<observation>[\s\S]*?<\/observation>/gi, " ");
  text = text.replace(/<output>[\s\S]*?<\/output>/gi, " ");
  text = text.replace(/<\/?(solution|observation|output|execute)>/gi, " ");
  text = normalizeForDisplay(text);
  text = text.replace(/`<\/?(solution|observation|output|execute)>`/gi, " ");
  text = text.replace(/^\s*```[\s\S]*?```\s*$/gm, " ");
  text = text.replace(/^\s*with\s+open\(.*$/gim, " ");
  text = text.replace(/^\s*print\(.*$/gim, " ");
  text = text.replace(/^\s*for\s+.+:\s*$/gim, " ");
  text = text.replace(/^\s*\w+\s*=\s*os\.path\..*$/gim, " ");
  text = text.replace(/\n{3,}/g, "\n\n");
  return text.trim();
}

function renderInlineMarkdown(text) {
  const lines = String(text || "").split("\n");
  return lines.map((line, index) => (
    <span key={index}>
      {renderInlineMarkdownSegments(line)}
      {index < lines.length - 1 ? <br /> : null}
    </span>
  ));
}

function renderInlineMarkdownSegments(text) {
  const source = String(text || "");
  const regex = /(\*\*([^*]+)\*\*|`([^`]+)`)/g;
  const parts = [];
  let lastIndex = 0;
  let match;

  while ((match = regex.exec(source)) !== null) {
    if (match.index > lastIndex) {
      parts.push(source.slice(lastIndex, match.index));
    }
    if (match[2] != null) {
      parts.push(<strong key={`b-${match.index}`} className="result-inline-bold">{match[2]}</strong>);
    } else if (match[3] != null) {
      parts.push(<code key={`c-${match.index}`} className="result-inline-code">{match[3]}</code>);
    }
    lastIndex = regex.lastIndex;
  }

  if (lastIndex < source.length) {
    parts.push(source.slice(lastIndex));
  }
  return parts;
}

function ReasoningPanel({ steps, done }) {
  const [lightboxImage, setLightboxImage] = useState(null);
  const expandedSteps = normalizeReasoningSteps(steps);
  const displaySteps = buildReasoningDisplaySteps(expandedSteps);
  const readableSteps = displaySteps
    .map((step) => ({
      ...step,
      readableContent: summarizeReasoningStep(step),
    }))
    .filter((step) => Boolean((step.readableContent || "").trim()));

  const hasNonProcessFinal = expandedSteps.some((step) => step.type === "result" || step.type === "error");
  const latestProcessStep = readableSteps[readableSteps.length - 1] || null;
  const stats = getReasoningStats(readableSteps);
  const figureCount = readableSteps.reduce(
    (sum, step) => sum + ((step.attached_visualizations || []).length || 0),
    0
  );

  if (!readableSteps.length && done) {
    return <div className="empty-hint">No structured process output was captured for this run.</div>;
  }

  const openImage = (src, title) => setLightboxImage({ src, title });

  return (
    <div className="reasoning-shell">
      <div className="reasoning-summary">
        <span className="summary-chip">Total {readableSteps.length}</span>
        <span className="summary-chip">Reasoning {stats.thinking}</span>
        <span className="summary-chip">Tools {stats.tool}</span>
        <span className="summary-chip">Code {stats.code}</span>
        <span className="summary-chip">Observations {stats.observation}</span>
        <span className="summary-chip">Figures {figureCount}</span>
        {!done && <span className="summary-chip live-summary-chip">Execution Running</span>}
      </div>
      {!done && <ExecutionStatusIndicator step={latestProcessStep} />}
      <div className="reasoning-timeline">
        {readableSteps.map((step, idx) => (
          <div
            key={idx}
            className={`timeline-item ${!done && idx === readableSteps.length - 1 ? "live-step" : ""}`}
          >
            <div className="timeline-node" />
            <ReasoningCard
              step={step}
              index={idx + 1}
              isLive={!done && idx === readableSteps.length - 1}
              onOpenImage={openImage}
            />
          </div>
        ))}
      </div>
      {!readableSteps.length && !done && (
        <div className="running-hint">Waiting for the first structured event from the backend…</div>
      )}
      {done && hasNonProcessFinal && (
        <div className="running-hint">Final result is shown in the left conversation pane.</div>
      )}
      {lightboxImage && <ImageLightbox image={lightboxImage} onClose={() => setLightboxImage(null)} />}
    </div>
  );
}

function ExecutionStatusIndicator({ step }) {
  return (
    <div className="execution-indicator" aria-live="polite">
      <div className="execution-indicator-top">
        <span className="execution-label">Execution</span>
        <span className="execution-caption">{getExecutionStatusLabel(step)}</span>
      </div>
      <div className="execution-bar" aria-hidden="true">
        <span className="execution-bar-fill" />
      </div>
      <div className="execution-dots" aria-hidden="true">
        <span className="execution-dot dot-1" />
        <span className="execution-dot dot-2" />
        <span className="execution-dot dot-3" />
      </div>
    </div>
  );
}

function ReasoningCard({ step, index, isLive, onOpenImage }) {
  const meta = getStepMeta(step, index);
  return (
    <div className={`reasoning-card ${getStepToneClass(step.type)}`}>
      <div className="card-header">
        <span className="card-tag">{meta.title}</span>
        <span className={`state-pill ${isLive ? "live-pill" : ""}`}>{isLive ? "LIVE" : "DONE"}</span>
      </div>
      <div className="card-subtitle">{meta.subtitle}</div>
      <div className="card-icon">{meta.icon}</div>
      <ReasoningContent step={step} isLive={isLive} onOpenImage={onOpenImage} />
    </div>
  );
}

function ReasoningContent({ step, isLive = false, onOpenImage }) {
  if (step.type === "visualization") {
    const imageSrc = step.image_data_url || (step.download_path ? resolveApiUrl(step.download_path) : "");
    const caption = String(step.readableContent || step.content || step.title || "Generated figure").trim();
    if (!imageSrc) return null;
    return (
      <div className="visualization-card">
        <div className="visualization-caption">{caption}</div>
        <button
          type="button"
          className="visualization-link"
          onClick={() => onOpenImage?.(imageSrc, step.title || "Generated visualization")}
          title="Open image preview"
        >
          <img className="visualization-image" src={imageSrc} alt={step.title || "Generated visualization"} />
        </button>
      </div>
    );
  }

  const content = String(step.readableContent || "").trim();
  if (!content) return null;

  if (step.type === "thinking") {
    return (
      <div className="plain-block planning-block">
        <StructuredReasoningText content={content} variant="thinking" />
      </div>
    );
  }

  if (step.type === "tool_use") {
    const toolName = formatToolDisplayName(step.tool || "MCP Tool");
    return (
      <div className={`tool-activity-card ${isLive ? "tool-activity-live" : ""}`}>
        <div className="tool-activity-top">
          <span className="tool-activity-label">MCP Invocation</span>
          <span className={`tool-activity-state ${isLive ? "running" : "finished"}`}>
            {isLive ? "Calling" : "Completed"}
          </span>
        </div>
        <div className="tool-activity-name-row">
          <span className="tool-activity-dot" />
          <span className="tool-activity-name">{toolName}</span>
        </div>
        <div className="tool-activity-track" aria-hidden="true">
          <span className="tool-activity-wave wave-1" />
          <span className="tool-activity-wave wave-2" />
          <span className="tool-activity-wave wave-3" />
        </div>
        <div className="tool-activity-desc">{content}</div>
      </div>
    );
  }

  if (step.type === "observation") {
    const blocks = parseObservationDisplayBlocks(content);
    return (
      <div className="reasoning-rich">
        {step.attached_context ? (
          <div className="observation-context">
            <div className="observation-context-title">Before this step</div>
            <div className="observation-context-body">
              <StructuredReasoningText content={step.attached_context} variant="thinking" />
            </div>
          </div>
        ) : null}
        {blocks.map((block, idx) => {
          if (block.type === "heading") {
            return (
              <div key={idx} className={`observation-heading level-${block.level || 1}`}>
                {block.text}
              </div>
            );
          }
          if (block.type === "note") {
            return <div key={idx} className="observation-note">{block.text}</div>;
          }
          if (block.type === "table") {
            return <ResultTable key={idx} headers={block.headers} rows={block.rows} />;
          }
          if (block.type === "list") {
            return (
              <ul key={idx} className="result-list observation-list">
                {block.items.map((item, i) => (
                  <li key={i}>{item}</li>
                ))}
              </ul>
            );
          }
          if (block.type === "paragraph") {
            return <div key={idx} className="observation-paragraph">{block.text}</div>;
          }
          return <pre key={idx} className="plain-block observation-block">{block.text}</pre>;
        })}
        <ObservationVisualizationGroup items={step.attached_visualizations || []} onOpenImage={onOpenImage} />
      </div>
    );
  }

  return <pre className="plain-block">{content}</pre>;
}

function ObservationVisualizationGroup({ items, onOpenImage }) {
  if (!Array.isArray(items) || items.length === 0) return null;
  return (
    <div className="observation-visual-grid">
      {items.map((item, idx) => {
        const href = item.image_data_url || (item.download_path ? resolveApiUrl(item.download_path) : "");
        if (!href) return null;
        const caption = String(item.title || item.readableContent || item.content || "Generated figure").trim();
        return (
          <button
            type="button"
            key={`${caption}-${idx}`}
            className="observation-visual-card"
            onClick={() => onOpenImage?.(href, caption)}
            title="Open image preview"
          >
            <img className="observation-visual-image" src={href} alt={caption} />
            <div className="observation-visual-caption">{caption}</div>
          </button>
        );
      })}
    </div>
  );
}

function ImageLightbox({ image, onClose }) {
  useEffect(() => {
    const onKeyDown = (event) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  return (
    <div className="image-lightbox" role="dialog" aria-modal="true" aria-label={image.title} onMouseDown={onClose}>
      <div className="image-lightbox-content" onMouseDown={(event) => event.stopPropagation()}>
        <button type="button" className="image-lightbox-close" onClick={onClose} aria-label="Close image preview" title="Close image preview">
          x
        </button>
        <img className="image-lightbox-image" src={image.src} alt={image.title} />
        <div className="image-lightbox-caption">{image.title}</div>
      </div>
    </div>
  );
}

function StructuredReasoningText({ content, variant = "thinking" }) {
  const blocks = buildNarrativeBlocks(content, { variant });
  return (
    <div className={`structured-reasoning structured-${variant}`}>
      {blocks.map((block, idx) => {
        if (block.type === "list") {
          return (
            <ol key={idx} className="reasoning-list-block">
              {block.items.map((item, itemIdx) => <li key={itemIdx}>{item}</li>)}
            </ol>
          );
        }
        if (block.type === "pre") {
          return <pre key={idx} className="reasoning-pre-block">{block.text}</pre>;
        }
        return <div key={idx} className="reasoning-paragraph">{block.text}</div>;
      })}
    </div>
  );
}

function formatToolDisplayName(toolName) {
  return String(toolName || "MCP Tool")
    .replace(/_/g, " ")
    .replace(/-/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function normalizeForDisplay(raw) {
  const legacyName = ["bio", "mni"].join("");
  const legacyAgentResults = new RegExp(`${legacyName}\\s*agent\\s*results?`, "gi");
  const legacyMisspelledAgentResults = new RegExp(`biommi\\s*agent\\s*results?`, "gi");
  const legacyThinking = new RegExp(
    `${legacyName}\\s*a1\\s*is\\s*analyzing(?:\\s+query\\s+and\\s+input\\s+data)?\\.*`,
    "gi"
  );
  const legacyNameOnly = new RegExp(`\\b${legacyName}\\b`, "gi");
  const text = String(raw ?? "")
    .replace(legacyAgentResults, "Reneta Agent Results")
    .replace(legacyMisspelledAgentResults, "Reneta Agent Results")
    .replace(legacyThinking, "Agent is analyzing...")
    .replace(legacyNameOnly, "Reneta");
  // Split packed XML/HTML-like tags into lines for readability.
  const lineBroken = text.replace(/>\s*</g, ">\n<");
  // Render angle-bracket tokens as markdown-style inline code.
  return lineBroken.replace(/(<\/?[A-Za-z][^>\n]{0,120}>)/g, "`$1`");
}

function buildReasoningDisplaySteps(steps) {
  const displaySteps = [];
  let pendingContext = [];

  for (const step of steps) {
    if (step.type === "thinking") {
      const contextSnippet = extractObservationContextSnippet(step);
      if (contextSnippet) {
        pendingContext.push(contextSnippet);
      }
      displaySteps.push(step);
      continue;
    }

    if (step.type === "tool_use" || step.type === "code" || step.type === "error") {
      displaySteps.push(step);
      continue;
    }

    if (step.type === "observation") {
      displaySteps.push({
        ...step,
        attached_context: joinObservationContext(pendingContext),
        attached_visualizations: [],
      });
      pendingContext = [];
      continue;
    }

    if (step.type === "visualization") {
      const lastIndex = displaySteps.length - 1;
      const last = displaySteps[lastIndex];
      if (last?.type === "observation") {
        displaySteps[lastIndex] = {
          ...last,
          attached_visualizations: [...(last.attached_visualizations || []), step],
        };
      } else {
        displaySteps.push({
          type: "observation",
          content: step.title || step.content || "Generated figure",
          section_label: "Generated Figure",
          attached_context: joinObservationContext(pendingContext),
          attached_visualizations: [step],
        });
        pendingContext = [];
      }
    }
  }

  return displaySteps.filter((step) => step.type !== "result");
}

function extractObservationContextSnippet(step) {
  const content = extractAiNarrative(step.content || "", "thinking");
  if (!content) return "";

  const cleaned = String(content)
    .replace(/^Plan:\s*$/gim, "")
    .replace(/^\*\*Plan:\*\*\s*$/gim, "")
    .trim();

  if (!cleaned) return "";
  if (!/[A-Za-z0-9]/.test(cleaned)) return "";
  return cleaned;
}

function joinObservationContext(items) {
  const unique = [];
  for (const item of items) {
    const normalized = String(item || "").trim();
    if (!normalized) continue;
    if (unique[unique.length - 1] === normalized) continue;
    unique.push(normalized);
  }
  return unique.join("\n\n").trim();
}

function normalizeReasoningSteps(steps) {
  const merged = [];

  for (const step of steps) {
    if (step.type === "thinking") {
      const text = (step.content || "").trim();
      if (!text) continue;

      const sections = splitThinkingSections(text);
      if (sections.length <= 1) {
        const section = sections[0];
        merged.push({
          ...step,
          content: section?.content || text,
          section_label: section?.label || inferThinkingSectionLabel(text),
        });
      } else {
        sections.forEach((section, idx) => {
          merged.push({
            ...step,
            content: section.content,
            section_label: section.label,
            thinking_part: idx + 1,
            thinking_total: sections.length,
          });
        });
      }
      continue;
    }

    if (step.type === "observation") {
      const text = (step.content || "").trim();
      if (!text) continue;

      const sections = splitObservationSections(text);
      if (sections.length <= 1) {
        const section = sections[0];
        merged.push({
          ...step,
          content: section?.content || text,
          section_label: section?.label || inferObservationSectionLabel(text),
        });
      } else {
        sections.forEach((section, idx) => {
          merged.push({
            ...step,
            content: section.content,
            section_label: section.label,
            observation_part: idx + 1,
            observation_total: sections.length,
          });
        });
      }
      continue;
    }

    if (step.type !== "thinking") {
      merged.push(step);
      continue;
    }
  }

  return compactDuplicateReasoningSteps(merged);
}

function splitThinkingSections(text) {
  const expanded = splitCombinedStructuredItems(
    String(text || "")
      .replace(/<solution>/gi, "\n<solution>\n")
      .replace(/<\/solution>/gi, "\n</solution>\n")
      .replace(/<observe>/gi, "\n<observe>\n")
      .replace(/<\/observe>/gi, "\n</observe>\n")
      .replace(/(?<=\.)\s+(?=\d+\.\s+\[)/g, "\n")
      .replace(/(?<=\.)\s+(?=#+\s)/g, "\n")
      .replace(/(?<=\.)\s+(?=Step\s+\d+:)/gi, "\n")
  );
  const lines = expanded.split("\n");
  const sections = [];
  let current = [];
  let label = "";

  const flush = () => {
    const block = current.join("\n").trim();
    if (block) {
      sections.push({
        content: block,
        label: label || inferThinkingSectionLabel(block),
      });
    }
    current = [];
    label = "";
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line || isProcessTagLine(line)) {
      flush();
      continue;
    }

    const boundary = isThinkingBoundaryLine(line);
    const standalone = isStandaloneThinkingLine(line);
    if ((boundary || standalone) && current.length > 0) {
      flush();
    }

    current.push(line);
    if (!label) label = inferThinkingSectionLabel(line);
    if (standalone) flush();
  }
  flush();
  return sections.length ? sections : [{ content: text.trim(), label: inferThinkingSectionLabel(text) }].filter(Boolean);
}

function splitObservationSections(text) {
  const expanded = splitCombinedStructuredItems(
    String(text || "")
      .replace(/<observe>/gi, "\n<observe>\n")
      .replace(/<\/observe>/gi, "\n</observe>\n")
      .replace(/(?<!\n)(===\s*[^=]+?\s*===)/g, "\n$1\n")
      .replace(/(?<!\n)(Updated plan:|Reasoning summary:|Final plan status:|Generated visualizations:|Generated enrichment visualization:|MCP result:|Fallback method:)/gi, "\n$1\n")
  );
  const lines = expanded.split("\n");
  const sections = [];
  let current = [];
  let label = "";

  const flush = () => {
    const block = current.join("\n").trim();
    if (block) {
      sections.push({
        content: block,
        label: label || inferObservationSectionLabel(block),
      });
    }
    current = [];
    label = "";
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line || isProcessTagLine(line)) {
      flush();
      continue;
    }

    const boundary = isObservationBoundaryLine(line);
    const standalone = isStandaloneObservationLine(line);
    if ((boundary || standalone) && current.length > 0) {
      flush();
    }

    current.push(line);
    if (!label) label = inferObservationSectionLabel(line);
    if (standalone) flush();
  }

  flush();
  return sections.length ? sections : [{ content: text.trim(), label: inferObservationSectionLabel(text) }].filter(Boolean);
}

function splitCombinedStructuredItems(text) {
  return String(text || "")
    .replace(/(?<=\.)\s+(?=\d+\.\s+\[[^\]]+\])/g, "\n")
    .replace(/(?<=\.)\s+(?=(?:Updated plan:|Reasoning summary:|Final plan status:|Step\s+\d+:|Because\b|Therefore\b|I will\b|The MCP\b|Running MCP\b|Re-running MCP\b|Found files:|FILE:|Saved\b))/gi, "\n")
    .replace(/(?<!\n)(Updated plan:|Reasoning summary:|Final plan status:)/gi, "\n$1\n")
    .replace(/(?<!\n)(Step\s+\d+:)/gi, "\n$1")
    .replace(/(?<!\n)(===\s*[^=]+?\s*===)/g, "\n$1\n");
}

function isProcessTagLine(line) {
  return /^<\/?(?:solution|observe|observation|execute|output)>$/i.test(String(line || "").trim());
}

function isThinkingBoundaryLine(line) {
  return /^(?:Updated plan:|Reasoning summary:|Final plan status:|Step\s+\d+:|===\s*[^=]+?\s*===)$/i.test(line)
    || /^\d+\.\s+\[[^\]]+\]/.test(line);
}

function isStandaloneThinkingLine(line) {
  return /^\d+\.\s+\[[^\]]+\]/.test(line)
    || /^(?:Because\b|Therefore\b|I will\b|The MCP .* failed because\b|Running MCP\b|Re-running MCP\b)/i.test(line);
}

function isObservationBoundaryLine(line) {
  return /^(?:Found files:|FILE:|Updated plan:|Reasoning summary:|Final plan status:|Generated visualizations:|Generated enrichment visualization:|MCP result:|Fallback method:|Step\s+\d+:|Uploaded DE annotation validation:|===\s*[^=]+?\s*===|##\s+)/i.test(line);
}

function isStandaloneObservationLine(line) {
  return /^(?:Saved\b|MCP .*FAILED\b|No combined .* available to plot\b|Combined .* saved\b|Generated .* visualization\b)/i.test(line);
}

function inferThinkingSectionLabel(text) {
  const source = String(text || "").trim();
  if (!source) return "Reasoning";
  if (/^Updated plan:$/i.test(source) || /^\d+\.\s+\[[^\]]+\]/.test(source)) return "Plan Update";
  if (/^Reasoning summary:/i.test(source)) return "Reasoning Summary";
  if (/^Final plan status:/i.test(source)) return "Completion Status";
  if (/^Step\s+\d+:/i.test(source)) return "Task Step";
  if (/^(?:Because\b|Therefore\b|I will\b|The MCP .* failed because\b)/i.test(source)) return "Decision";
  if (/(inspect uploaded|verify the structure|sample\/count naming|exact differential-expression)/i.test(source)) return "Input Review";
  return "Reasoning";
}

function inferObservationSectionLabel(text) {
  const source = String(text || "").trim();
  const headingMatch = source.match(/^===\s*([^=]+?)\s*===/i);
  if (headingMatch?.[1]) return headingMatch[1].trim();
  if (/^(?:Found files:|FILE:)/i.test(source)) return "Input Inspection";
  if (/^(?:shape:|columns?:|First \d+ rows:|head:)/i.test(source)) return "Table Preview";
  if (/^Updated plan:|^Final plan status:/i.test(source)) return "Progress Update";
  if (/^Reasoning summary:/i.test(source)) return "Run Summary";
  if (/MCP .*FAILED|Error getting the Enrichr libraries|not supported/i.test(source)) return "MCP Failure";
  if (/^(?:Saved\b|Generated .* visualization|Generated visualizations:|Combined .* saved\b)/i.test(source)) return "Output Saved";
  if (/^Step\s+\d+:/i.test(source)) return "Execution Step";
  return "Observation";
}

function compactDuplicateReasoningSteps(steps) {
  const compacted = [];
  let previousKey = "";

  for (const step of steps) {
    if (!["thinking", "observation"].includes(step.type)) {
      compacted.push(step);
      previousKey = "";
      continue;
    }
    const key = `${step.type}:${summarizeReasoningStep(step).replace(/\s+/g, " ").trim().slice(0, 320)}`;
    if (!key) continue;
    if (key === previousKey) continue;
    previousKey = key;
    compacted.push(step);
  }

  return compacted;
}

function parseRichTextSections(content) {
  const lines = content.split("\n");
  const sections = [];
  let i = 0;

  const pushText = (text) => {
    const t = text.trim();
    if (!t) return;
    sections.push({ type: detectSequenceBlock(t) ? "sequence" : "text", text: t });
  };

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    const headingMatch = /^(#{1,4})\s+(.*)$/.exec(trimmed);
    if (headingMatch) {
      sections.push({
        type: "heading",
        level: headingMatch[1].length,
        text: headingMatch[2].trim(),
      });
      i += 1;
      continue;
    }

    if (trimmed.startsWith(">")) {
      const quoteLines = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i += 1;
      }
      sections.push({ type: "quote", text: quoteLines.join("\n") });
      continue;
    }

    if (/^[-*]\s+/.test(trimmed) || /^\d+\.\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length) {
        const t = lines[i].trim();
        if (!(/^[-*]\s+/.test(t) || /^\d+\.\s+/.test(t))) break;
        items.push(t.replace(/^([-*]|\d+\.)\s+/, ""));
        i += 1;
      }
      sections.push({ type: "list", items });
      continue;
    }

    const para = [line];
    i += 1;
    while (i < lines.length) {
      const t = lines[i].trim();
      if (!t) break;
      if (/^(#{1,4})\s+/.test(t)) break;
      if (t.startsWith(">")) break;
      if (/^[-*]\s+/.test(t) || /^\d+\.\s+/.test(t)) break;
      para.push(lines[i]);
      i += 1;
    }
    pushText(para.join("\n"));
  }

  return sections;
}

function detectSequenceBlock(text) {
  const lines = text.split("\n").map((l) => l.trim()).filter(Boolean);
  if (lines.length < 2) return false;
  const dnaLike = lines.filter((l) => /^[ACGTUNacgtun\s]+$/.test(l) && l.replace(/\s/g, "").length >= 20);
  return dnaLike.length >= 2;
}

function getReasoningStats(steps) {
  return steps.reduce(
    (acc, step) => {
      if (step.type === "thinking") acc.thinking += 1;
      if (step.type === "tool_use") acc.tool += 1;
      if (step.type === "code") acc.code += 1;
      if (step.type === "observation") acc.observation += 1;
      if (step.type === "visualization") acc.observation += 1;
      return acc;
    },
    { thinking: 0, tool: 0, code: 0, observation: 0 }
  );
}

function getStepToneClass(stepType) {
  if (stepType === "thinking") return "thinking-card";
  if (stepType === "tool_use") return "tool-card";
  if (stepType === "observation") return "observation-card";
  if (stepType === "visualization") return "observation-card";
  if (stepType === "code") return "code-card";
  return "thinking-card";
}

function getStepMeta(step, index) {
  if (step.type === "thinking") {
    const title = step.section_label || inferThinkingSectionLabel(step.content || "");
    return {
      title: `Step ${index} · ${title}`,
      subtitle: getThinkingSubtitle(title),
      icon: "💭",
    };
  }
  if (step.type === "code") {
    return {
      title: `Step ${index} · Executing Task`,
      subtitle: "Performing an analysis action",
      icon: "🛠️",
    };
  }
  if (step.type === "tool_use") {
    return {
      title: `Step ${index} · Tool Call`,
      subtitle: "Invoking external tool",
      icon: "🧰",
    };
  }
  if (step.type === "visualization") {
    return {
      title: `Step ${index} · Output Progress`,
      subtitle: "Preparing visual outputs",
      icon: "🖼️",
    };
  }
  const title = step.section_label || inferObservationSectionLabel(step.content || "");
  return {
    title: `Observation ${index} · ${title}`,
    subtitle: getObservationSubtitle(title),
    icon: "📊",
  };
}

function getThinkingSubtitle(title) {
  if (title === "Plan Update") return "Task checklist and next actions";
  if (title === "Decision") return "Why the agent is changing course";
  if (title === "Reasoning Summary") return "Intermediate synthesis of findings";
  if (title === "Completion Status") return "Final checklist before the report";
  if (title === "Input Review") return "How the uploaded data will be interpreted";
  if (title === "Task Step") return "A concrete reasoning milestone";
  return "Planning and decomposition of the task";
}

function getObservationSubtitle(title) {
  if (title === "Input Inspection") return "Files discovered in the uploaded workspace";
  if (title === "Table Preview") return "Shape, columns, and representative rows";
  if (title === "Progress Update") return "Runtime status from executed analysis code";
  if (title === "Run Summary") return "Condensed report of what has been completed";
  if (title === "MCP Failure") return "Tool response, failure reason, and fallback context";
  if (title === "Output Saved") return "Generated files and figure artifacts";
  if (title === "Execution Step") return "Execution output and tool response";
  return "Execution output and tool response";
}

function getExecutionStatusLabel(step) {
  if (!step) return "Running analysis workflow in the background";
  if (step.type === "tool_use") return "Calling MCP tools and waiting for outputs";
  if (step.type === "code") return "Executing analysis code and collecting outputs";
  const title = step.section_label || inferThinkingSectionLabel(step.content || "");
  if (title === "Plan Update") return "Updating the run plan before the next observation";
  if (title === "Decision") return "Adjusting the strategy based on intermediate results";
  if (title === "Input Review") return "Inspecting uploaded files and preparing analysis";
  return "Running analysis workflow in the background";
}

function summarizeReasoningStep(step) {
  const compact = extractAiNarrative(step.content || "", step.type);
  if (step.type === "thinking") {
    if (!compact) return "";
    return compact;
  }
  if (step.type === "tool_use") {
    return compact || "Calling analysis tools and retrieving intermediate results.";
  }
  if (step.type === "code") {
    const lang = step.lang ? `${step.lang} code` : "Code";
    const code = String(step.content || "").trim();
    return code ? `${lang}:\n${truncateMultilineText(code, 80, 3000)}` : "Executing analysis code.";
  }
  if (step.type === "observation") {
    if (!compact) return "";
    return compact;
  }
  if (step.type === "visualization") {
    return step.title || step.content || "Generated figure";
  }
  if (step.type === "error") {
    return compact || "The run reported an error.";
  }
  return "";
}

function extractAiNarrative(raw, stepType = "") {
  let text = String(raw || "");
  const hadSolution = /<solution>[\s\S]*?<\/solution>/i.test(text);
  text = text.replace(/<execute>[\s\S]*?<\/execute>/gi, " ");
  if (stepType === "thinking") {
    text = text.replace(/<solution>[\s\S]*?<\/solution>/gi, " ");
    text = text.replace(/<observe>[\s\S]*?<\/observe>/gi, " ");
  }
  text = text.replace(/```[\s\S]*?```/g, " ");
  text = stripObservationTags(text);
  text = stripHumanMessageSections(text);
  text = normalizeForDisplay(text);
  text = text.replace(/=+\s*Ai Message\s*=+/gi, " ");

  if (stepType === "observation") {
    text = text.replace(/<\/?observation>/gi, " ");
  }

  const filteredLines = dedupeSequentialLines(
    text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .filter((line) => !/^={3,}$/.test(line))
  );

  if (stepType === "observation") {
    const compact = filteredLines.join("\n").trim();
    if (!compact) return "";
    return truncateMultilineText(compact, 120, 7000);
  }

  const compact = filteredLines.join("\n").trim();
  if (!compact && hadSolution) {
    return "Final report drafted. The result and generated files are shown in the conversation panel.";
  }
  return truncateMultilineText(compact, 80, 5000);
}

function dedupeSequentialLines(lines) {
  const deduped = [];
  for (const line of lines) {
    if (deduped[deduped.length - 1] !== line) {
      deduped.push(line);
    }
  }
  return deduped;
}

function stripHumanMessageSections(text) {
  return String(text || "")
    .replace(
      /=+\s*Human Message\s*=+[\s\S]*?(?==+\s*(?:Ai|AI)\s*Message\s*=+|$)/gi,
      " "
    )
    .replace(/^Human Message:.*$/gim, " ");
}

function formatObservationText(text) {
  const jsonSummary = formatObservationJson(text);
  if (jsonSummary) {
    return jsonSummary;
  }

  const sectionMatch = text.match(/===\s*([^=]+?)\s*===/i);
  const sectionTitle = sectionMatch ? sectionMatch[1].trim() : "";
  const lines = text.split("\n").map((line) => line.trim()).filter(Boolean);
  const rowLines = lines.filter((line) => /^\d+\s+/.test(line));
  const parsedRows = [];

  for (const line of rowLines) {
    const parts = line.split(/\s{2,}/).map((x) => x.trim()).filter(Boolean);
    if (parts.length < 6) continue;
    const term = parts[2] || "";
    const overlap = parts[3] || "";
    const adjP = parts[5] || "";
    const genes = parts[parts.length - 1] || "";
    if (!term) continue;
    parsedRows.push({ term, overlap, adjP, genes });
  }

  if (!parsedRows.length) {
    return formatObservationNarrative(text);
  }

  const topRows = parsedRows.slice(0, 5);
  const bulletText = topRows
    .map((row, idx) => `${idx + 1}. ${row.term} | Overlap=${row.overlap} | Adj.P=${row.adjP} | Genes=${row.genes}`)
    .join("\n");
  return `${sectionTitle ? `${sectionTitle}\n` : ""}Top enriched terms:\n${bulletText}`;
}

function stripObservationTags(text) {
  return String(text || "")
    .replace(/<\/?observation>/gi, " ")
    .replace(/<\/?observation[^>]*>/gi, " ");
}

function formatObservationNarrative(text) {
  const lines = String(text || "")
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => line.replace(/^["'`]+|["'`]+$/g, "").trim())
    .filter(Boolean);

  if (!lines.length) return "";

  const cleaned = [];
  for (const line of lines) {
    if (cleaned.length === 0 || cleaned[cleaned.length - 1] !== line) {
      cleaned.push(line);
    }
  }

  const formatted = cleaned.map((line) => {
    if (/completed successfully!?$/i.test(line)) {
      return `Completed: ${line.replace(/completed successfully!?$/i, "").trim() || "Step finished successfully"}`;
    }
    if (/running /i.test(line) || /loading /i.test(line) || /processing /i.test(line)) {
      return `In progress: ${line}`;
    }
    return line;
  });

  return formatted.join("\n");
}

function formatObservationJson(text) {
  const source = String(text || "");
  const parsed = extractFirstJsonObject(source);
  if (!parsed) return "";

  const lines = source
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  const fileHint = lines.find((line) => /saved to .*\.json/i.test(line)) || "";

  try {
    const pretty = JSON.stringify(JSON.parse(parsed), null, 2);
    const head = fileHint ? `${fileHint}\n` : "";
    return `${head}JSON summary:\n${truncateMultilineText(pretty, 40, 1700)}`;
  } catch {
    return "";
  }
}

function extractFirstJsonObject(text) {
  const source = String(text || "");
  const start = source.indexOf("{");
  if (start < 0) return "";

  let depth = 0;
  let inString = false;
  let escaped = false;

  for (let i = start; i < source.length; i += 1) {
    const ch = source[i];

    if (inString) {
      if (escaped) {
        escaped = false;
        continue;
      }
      if (ch === "\\") {
        escaped = true;
        continue;
      }
      if (ch === "\"") {
        inString = false;
      }
      continue;
    }

    if (ch === "\"") {
      inString = true;
      continue;
    }
    if (ch === "{") {
      depth += 1;
      continue;
    }
    if (ch === "}") {
      depth -= 1;
      if (depth === 0) {
        return source.slice(start, i + 1);
      }
    }
  }
  return "";
}

function truncateMultilineText(text, maxLines = 40, maxChars = 1800) {
  const lines = String(text || "").split("\n");
  const clippedLines = lines.slice(0, maxLines);
  let clipped = clippedLines.join("\n").trim();

  if (clipped.length > maxChars) {
    clipped = `${clipped.slice(0, maxChars).trimEnd()}\n...`;
  } else if (lines.length > maxLines) {
    clipped = `${clipped}\n...`;
  }
  return clipped;
}

function truncateSingleLineText(text, maxChars = 900) {
  const source = String(text || "").replace(/\s+/g, " ").trim();
  if (source.length <= maxChars) return source;
  return `${source.slice(0, maxChars).trimEnd()}...`;
}

function parseObservationDisplayBlocks(content) {
  const jsonBlocks = parseObservationJsonBlocks(content);
  if (jsonBlocks) return jsonBlocks;
  return parseObservationTextBlocks(content);
}

function parseObservationJsonBlocks(content) {
  const source = String(content || "");
  const jsonText = extractFirstJsonObject(source);
  if (!jsonText) return null;

  try {
    const parsed = JSON.parse(jsonText);
    const lines = source.split("\n").map((line) => line.trim()).filter(Boolean);
    const fileHint = lines.find((line) => /saved to .*\.json/i.test(line)) || "";
    const blocks = [];

    if (fileHint) {
      blocks.push({ type: "note", text: fileHint });
    }
    blocks.push({ type: "heading", text: "JSON Summary", level: 1 });
    blocks.push(...buildJsonDisplayBlocks(parsed));
    return blocks;
  } catch {
    return null;
  }
}

function buildJsonDisplayBlocks(value, title = "", depth = 0) {
  const blocks = [];
  const safeLevel = Math.min(depth + 2, 4);

  if (title) {
    blocks.push({ type: "heading", text: humanizeKey(title), level: safeLevel });
  }

  if (Array.isArray(value)) {
    if (!value.length) {
      blocks.push({ type: "text", text: "No items." });
      return blocks;
    }

    if (value.every(isPrimitiveValue)) {
      blocks.push({
        type: "list",
        items: value.slice(0, 12).map((item) => formatDisplayValue(item)),
      });
      if (value.length > 12) {
        blocks.push({ type: "note", text: `Showing first 12 of ${value.length} items.` });
      }
      return blocks;
    }

    if (value.every((item) => isPlainObject(item) && Object.values(item).every(isPrimitiveValue))) {
      const headers = collectObjectKeys(value);
      const rows = value.slice(0, 10).map((item) => headers.map((key) => formatDisplayValue(item[key])));
      blocks.push({
        type: "table",
        headers: headers.map((key) => humanizeKey(key)),
        rows,
      });
      if (value.length > 10) {
        blocks.push({ type: "note", text: `Showing first 10 of ${value.length} rows.` });
      }
      return blocks;
    }

    value.slice(0, 5).forEach((item, index) => {
      blocks.push(...buildJsonDisplayBlocks(item, `Item ${index + 1}`, depth + 1));
    });
    if (value.length > 5) {
      blocks.push({ type: "note", text: `Showing first 5 of ${value.length} items.` });
    }
    return blocks;
  }

  if (isPlainObject(value)) {
    const entries = Object.entries(value);
    const primitiveEntries = entries.filter(([, v]) => isPrimitiveValue(v));
    const complexEntries = entries.filter(([, v]) => !isPrimitiveValue(v));

    if (primitiveEntries.length) {
      blocks.push({
        type: "table",
        headers: ["Field", "Value"],
        rows: primitiveEntries.map(([key, val]) => [humanizeKey(key), formatDisplayValue(val)]),
      });
    }

    if (
      !primitiveEntries.length &&
      entries.length > 0 &&
      entries.every(([, v]) => isPlainObject(v) && Object.values(v).every(isPrimitiveValue))
    ) {
      const rowHeaders = collectObjectKeys(entries.map(([, v]) => v));
      blocks.push({
        type: "table",
        headers: ["Name", ...rowHeaders.map((key) => humanizeKey(key))],
        rows: entries.map(([name, row]) => [
          humanizeKey(name),
          ...rowHeaders.map((key) => formatDisplayValue(row[key])),
        ]),
      });
      return blocks;
    }

    complexEntries.forEach(([key, val]) => {
      blocks.push(...buildJsonDisplayBlocks(val, key, depth + 1));
    });
    return blocks;
  }

  blocks.push({ type: "text", text: formatDisplayValue(value) });
  return blocks;
}

function parseObservationTextBlocks(content) {
  const lines = String(content || "")
    .split("\n")
    .map((line) => line.replace(/\s+$/g, ""));
  const blocks = [];
  let buffer = [];
  let i = 0;

  const flushBuffer = () => {
    const text = buffer.map((line) => line.trim()).filter(Boolean).join("\n").trim();
    if (text) {
      blocks.push(...buildNarrativeBlocks(text, { variant: "observation" }));
    }
    buffer = [];
  };

  while (i < lines.length) {
    const raw = lines[i];
    const trimmed = raw.trim();

    if (!trimmed) {
      flushBuffer();
      i += 1;
      continue;
    }

    const table = parseWhitespaceTable(lines, i);
    if (table) {
      flushBuffer();
      blocks.push({ type: "table", headers: table.headers, rows: table.rows });
      i = table.nextIndex;
      continue;
    }

    if (isObservationHeading(trimmed)) {
      flushBuffer();
      blocks.push({ type: "heading", text: trimmed, level: 2 });
      i += 1;
      continue;
    }

    if (/saved to .*\.json/i.test(trimmed)) {
      flushBuffer();
      blocks.push({ type: "note", text: trimmed });
      i += 1;
      continue;
    }

    buffer.push(trimmed);
    i += 1;
  }

  flushBuffer();
  return blocks.length ? blocks : [{ type: "paragraph", text: content }];
}

function buildNarrativeBlocks(content, { variant = "thinking" } = {}) {
  const source = String(content || "").trim();
  if (!source) return [];

  const normalized = source
    .replace(/<observe>/gi, "\n<observe>\n")
    .replace(/<\/observe>/gi, "\n</observe>\n")
    .replace(/(?<=\.)\s+(?=\d+\.\s+\[)/g, "\n")
    .replace(/(?<=\.)\s+(?=Step\s+\d+:)/gi, "\n");

  const lines = normalized.split("\n").map((line) => line.trim()).filter(Boolean);
  const blocks = [];
  let paragraph = [];
  let listItems = [];
  let preLines = [];

  const flushParagraph = () => {
    if (!paragraph.length) return;
    const glue = variant === "thinking" || variant === "observation" ? "\n" : " ";
    blocks.push({ type: "paragraph", text: paragraph.join(glue).trim() });
    paragraph = [];
  };

  const flushList = () => {
    if (!listItems.length) return;
    blocks.push({ type: "list", items: [...listItems] });
    listItems = [];
  };

  const flushPre = () => {
    if (!preLines.length) return;
    blocks.push({ type: "pre", text: preLines.join("\n").trim() });
    preLines = [];
  };

  for (const line of lines) {
    const numberedItem = line.match(/^\d+\.\s+(.*)$/);
    const bulletItem = line.match(/^[-*]\s+(.*)$/);
    const shouldPre = /(^FILE:|Columns:|First \d+ rows:|<observe>|<\/observe>|\/app\/|\.csv(?:\.gz)?\b|gene_id\s|```|^#{2,})/i.test(line)
      || line.length > 220;

    if (numberedItem || bulletItem) {
      flushParagraph();
      flushPre();
      listItems.push((numberedItem || bulletItem)[1].trim());
      continue;
    }

    if (shouldPre) {
      flushParagraph();
      flushList();
      preLines.push(line);
      continue;
    }

    flushPre();
    flushList();
    paragraph.push(line);
  }

  flushParagraph();
  flushList();
  flushPre();

  if (variant === "thinking" && blocks.length === 1 && blocks[0].type === "paragraph") {
    return splitLongParagraphBlock(blocks[0].text).map((text) => ({ type: "paragraph", text }));
  }

  return blocks.flatMap((block) => {
    if (block.type === "paragraph") {
      return splitLongParagraphBlock(block.text).map((text) => ({ type: "paragraph", text }));
    }
    return [block];
  });
}

function splitLongParagraphBlock(text) {
  const source = String(text || "").trim();
  if (!source) return [];
  if (source.length < 260) return [source];

  const chunks = source
    .split(/(?<=[.?!])\s+(?=[A-Z[])/)
    .map((part) => part.trim())
    .filter(Boolean);

  if (chunks.length <= 1) return [source];
  return chunks;
}

function parseWhitespaceTable(lines, start) {
  const headerCells = splitObservationColumns(lines[start]);
  if (headerCells.length < 3) return null;

  const rows = [];
  let nextIndex = start + 1;
  let maxCols = headerCells.length;

  while (nextIndex < lines.length) {
    const cells = splitObservationColumns(lines[nextIndex]);
    if (cells.length < 3) break;
    rows.push(cells);
    maxCols = Math.max(maxCols, cells.length);
    nextIndex += 1;
  }

  if (rows.length < 2) return null;

  let headers = [...headerCells];
  if (maxCols === headerCells.length + 1 && /^id$/i.test(headerCells[0] || "")) {
    headers = ["id", "symbol", ...headerCells.slice(1)];
  }
  while (headers.length < maxCols) {
    headers.push(`Column ${headers.length + 1}`);
  }

  const normalizedRows = rows.map((cells) => {
    const next = [...cells];
    while (next.length < headers.length) {
      next.push("");
    }
    return next.slice(0, headers.length);
  });

  return {
    headers: headers.map((cell) => humanizeKey(cell)),
    rows: normalizedRows,
    nextIndex,
  };
}

function splitObservationColumns(line) {
  const trimmed = String(line || "").trim();
  if (!trimmed) return [];
  return trimmed.split(/\s{2,}|\t+/).map((cell) => cell.trim()).filter(Boolean);
}

function isObservationHeading(text) {
  const value = String(text || "").trim();
  if (!value) return false;
  if (/^json summary:?$/i.test(value)) return true;
  return /^[A-Z0-9_/'"()\-\s:]{12,}$/.test(value) && !/[a-z]{3,}/.test(value);
}

function isPlainObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function isPrimitiveValue(value) {
  return value == null || ["string", "number", "boolean"].includes(typeof value);
}

function collectObjectKeys(items) {
  const seen = [];
  for (const item of items) {
    for (const key of Object.keys(item || {})) {
      if (!seen.includes(key)) {
        seen.push(key);
      }
    }
  }
  return seen;
}

function humanizeKey(value) {
  return String(value || "")
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function formatDisplayValue(value) {
  if (value == null) return "";
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return String(value);
    if (Math.abs(value) >= 1000) return value.toLocaleString("en-US", { maximumFractionDigits: 4 });
    if (Math.abs(value) > 0 && Math.abs(value) < 0.001) return value.toExponential(3);
    return Number(value.toFixed(6)).toString();
  }
  if (typeof value === "boolean") {
    return value ? "Yes" : "No";
  }
  return String(value);
}
