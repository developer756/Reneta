import { useEffect, useRef, useState } from "react";
import {
  attachProjectFiles,
  getSessionHistory,
  listProjectFiles,
  uploadProjectFiles,
} from "./api";

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const value = bytes / (1024 ** index);
  return `${value >= 10 || index === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[index]}`;
}

function formatModifiedAt(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Unknown" : date.toLocaleString();
}

export default function ProjectData({ project, sessionId, onCreateConversation }) {
  const [files, setFiles] = useState([]);
  const [selectedPaths, setSelectedPaths] = useState(() => new Set());
  const [attachedPaths, setAttachedPaths] = useState(() => new Set());
  const [isLoading, setIsLoading] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [isAttaching, setIsAttaching] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const fileInputRef = useRef(null);

  const refreshFiles = async () => {
    if (!project?.id) return;
    setIsLoading(true);
    setError("");
    try {
      const payload = await listProjectFiles(project.id);
      setFiles(payload.files || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    let active = true;
    const load = async () => {
      if (!project?.id) return;
      setIsLoading(true);
      setError("");
      try {
        const [filePayload, history] = await Promise.all([
          listProjectFiles(project.id),
          sessionId ? getSessionHistory(sessionId) : Promise.resolve(null),
        ]);
        if (!active) return;
        const nextFiles = filePayload.files || [];
        const nextAttached = new Set(history?.uploaded_files || []);
        setFiles(nextFiles);
        setAttachedPaths(nextAttached);
        setSelectedPaths(new Set([...nextAttached].filter((path) => nextFiles.some((file) => file.relative_path === path))));
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : String(err));
      } finally {
        if (active) setIsLoading(false);
      }
    };
    load();
    return () => { active = false; };
  }, [project?.id, sessionId]);

  const toggleFile = (relativePath) => {
    setSelectedPaths((previous) => {
      const next = new Set(previous);
      if (next.has(relativePath)) next.delete(relativePath);
      else next.add(relativePath);
      return next;
    });
  };

  const toggleAll = () => {
    setSelectedPaths((previous) => (
      previous.size === files.length ? new Set() : new Set(files.map((file) => file.relative_path))
    ));
  };

  const handleUpload = async (event) => {
    const uploadFiles = Array.from(event.target.files || []);
    event.target.value = "";
    if (!uploadFiles.length || !project?.id) return;
    setIsUploading(true);
    setError("");
    setNotice("");
    try {
      const result = await uploadProjectFiles(project.id, uploadFiles);
      const uploadedPaths = (result.files || []).map((file) => file.relative_path);
      await refreshFiles();
      setSelectedPaths((previous) => new Set([...previous, ...uploadedPaths]));
      setNotice(`${result.uploaded_count || uploadedPaths.length} file(s) added to Project data.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsUploading(false);
    }
  };

  const attachSelectedFiles = async () => {
    if (!sessionId || selectedPaths.size === 0) return;
    setIsAttaching(true);
    setError("");
    setNotice("");
    try {
      const result = await attachProjectFiles(sessionId, [...selectedPaths]);
      const attached = result.attached_paths || [];
      setAttachedPaths((previous) => new Set([...previous, ...selectedPaths]));
      setNotice(attached.length ? `${attached.length} file(s) attached to this conversation.` : "Selected files are already attached to this conversation.");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsAttaching(false);
    }
  };

  const allSelected = files.length > 0 && selectedPaths.size === files.length;
  const selectedUnattached = [...selectedPaths].filter((path) => !attachedPaths.has(path)).length;

  return (
    <main className="project-data-workspace">
      <header className="project-data-header">
        <div>
          <div className="project-data-kicker">Project Data</div>
          <h1>{project?.name || "Project"}</h1>
          <p>Original files are stored in this Project and can be attached to an individual conversation.</p>
        </div>
        <div className="project-data-header-actions">
          <input ref={fileInputRef} className="upload-hidden" type="file" multiple onChange={handleUpload} />
          <button type="button" className="data-secondary-btn" onClick={refreshFiles} disabled={isLoading || isUploading}>
            Refresh
          </button>
          <button type="button" className="data-primary-btn" onClick={() => fileInputRef.current?.click()} disabled={isUploading}>
            {isUploading ? "Uploading..." : "Upload files"}
          </button>
        </div>
      </header>

      <section className="project-data-toolbar" aria-label="Selected project files">
        <div>
          <strong>{files.length} files</strong>
          <span>{selectedPaths.size} selected</span>
        </div>
        {sessionId ? (
          <button
            type="button"
            className="data-primary-btn"
            onClick={attachSelectedFiles}
            disabled={selectedPaths.size === 0 || isAttaching || selectedUnattached === 0}
          >
            {isAttaching ? "Adding..." : selectedUnattached ? `Add ${selectedUnattached} to conversation` : "Added to conversation"}
          </button>
        ) : (
          <button type="button" className="data-primary-btn" onClick={onCreateConversation}>
            New conversation to use data
          </button>
        )}
      </section>

      {(notice || error) && (
        <div className={`project-data-notice ${error ? "project-data-error" : ""}`} role={error ? "alert" : "status"}>
          {error || notice}
        </div>
      )}

      <section className="project-file-table-wrap" aria-busy={isLoading}>
        <table className="project-file-table">
          <thead>
            <tr>
              <th className="project-file-check"><input type="checkbox" checked={allSelected} onChange={toggleAll} aria-label="Select all project files" /></th>
              <th>File</th>
              <th>Size</th>
              <th>Modified</th>
              <th>Conversation</th>
            </tr>
          </thead>
          <tbody>
            {files.map((file) => {
              const isSelected = selectedPaths.has(file.relative_path);
              const isAttached = attachedPaths.has(file.relative_path);
              return (
                <tr key={file.relative_path} className={isSelected ? "project-file-row-selected" : ""}>
                  <td className="project-file-check"><input type="checkbox" checked={isSelected} onChange={() => toggleFile(file.relative_path)} aria-label={`Select ${file.filename}`} /></td>
                  <td><div className="project-file-name" title={file.stored_name}>{file.filename}</div></td>
                  <td>{formatBytes(file.size)}</td>
                  <td>{formatModifiedAt(file.modified_at)}</td>
                  <td><span className={`project-file-status ${isAttached ? "project-file-status-attached" : ""}`}>{isAttached ? "Attached" : "Not added"}</span></td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!isLoading && files.length === 0 && <div className="project-data-empty">No original data in this Project yet.</div>}
      </section>
    </main>
  );
}
