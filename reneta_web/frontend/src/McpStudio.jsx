import { useEffect, useMemo, useState } from "react";
import {
  generateMcpByConverter,
  listMcpServers,
  listMetabolomicsTools,
} from "./api";

export default function McpStudio({
  selectedMcpServers = [],
  onSelectedMcpServersChange,
  onOpenChat,
  dispatchState = { status: "idle", message: "" },
}) {
  const [servers, setServers] = useState([]);
  const [catalogServerCount, setCatalogServerCount] = useState(null);
  const [metabolomicsTools, setMetabolomicsTools] = useState([]);
  const [search, setSearch] = useState("");
  const [activeCategory, setActiveCategory] = useState("all");
  const [isLoading, setIsLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [converterToolName, setConverterToolName] = useState("");
  const [converterLlmProvider, setConverterLlmProvider] = useState("deepseek");
  const [converterManualFile, setConverterManualFile] = useState(null);
  const [isConvertingMcp, setIsConvertingMcp] = useState(false);
  const [converterNotice, setConverterNotice] = useState("");
  const [metabolomicsNotice, setMetabolomicsNotice] = useState("");
  const [catalogNotice, setCatalogNotice] = useState("");
  const [apiWarning, setApiWarning] = useState("");

  useEffect(() => {
    refreshAll({ initialLoad: true });
  }, []);

  const refreshAll = async ({ initialLoad = false } = {}) => {
    if (initialLoad) {
      setIsLoading(true);
    } else {
      setIsRefreshing(true);
    }

    try {
      const [serverResult, metabolomicsResult] = await Promise.allSettled([
        listMcpServers(),
        listMetabolomicsTools(),
      ]);

      let warning = "";

      if (serverResult.status === "fulfilled") {
        const nextServers = serverResult.value?.servers || [];
        const nextCatalogCount = Number.isFinite(serverResult.value?.catalog_server_count)
          ? serverResult.value.catalog_server_count
          : null;
        setServers(nextServers);
        setCatalogServerCount(nextCatalogCount);
        setCatalogNotice(
          nextCatalogCount != null
            ? `${nextCatalogCount} MCP servers discovered.`
            : `${nextServers.length} MCP servers currently managed.`
        );
      } else {
        setServers([]);
        setCatalogServerCount(null);
        setCatalogNotice(`Failed to load the MCP catalog: ${String(serverResult.reason)}`);
        warning = "The MCP catalog endpoint did not return successfully.";
      }

      if (metabolomicsResult.status === "fulfilled") {
        const nextMetabolomics = metabolomicsResult.value?.tools || [];
        setMetabolomicsTools(nextMetabolomics);
        if (nextMetabolomics.length > 0) {
          const ready = nextMetabolomics
            .filter((tool) => tool.available)
            .map((tool) => tool.label)
            .join(", ");
          setMetabolomicsNotice(
            ready
              ? `Featured metabolomics tools: ${ready}`
              : "Metabolomics-related tools were detected, but no runnable server files are available yet."
          );
        } else {
          setMetabolomicsNotice("No metabolomics-related MCP servers have been detected yet.");
        }
      } else {
        setMetabolomicsTools([]);
        setMetabolomicsNotice(`Failed to load metabolomics tools: ${String(metabolomicsResult.reason)}`);
        warning = warning
          ? `${warning} The metabolomics tools endpoint also failed.`
          : "The metabolomics tools endpoint did not return successfully.";
      }

      setApiWarning(warning);
    } catch (err) {
      const message = `Failed to load the MCP catalog: ${String(err)}`;
      setCatalogNotice(message);
      setMetabolomicsNotice(message);
      setApiWarning("The backend API is currently unavailable.");
    } finally {
      setIsLoading(false);
      setIsRefreshing(false);
    }
  };

  const categories = useMemo(() => {
    const seen = new Set();
    const result = [{
      slug: "all",
      label: "All",
      count: catalogServerCount ?? servers.length,
      featured: false,
    }];
    servers.forEach((server) => {
      if (seen.has(server.category_slug)) return;
      seen.add(server.category_slug);
      result.push({
        slug: server.category_slug,
        label: server.is_featured
          ? `Featured · ${server.category_label}`
          : server.category_label,
        count: servers.filter((item) => item.category_slug === server.category_slug).length,
        featured: Boolean(server.is_featured),
      });
    });
    return result;
  }, [catalogServerCount, servers]);

  const displayServerCount = catalogServerCount ?? servers.length;

  const filteredServers = useMemo(() => {
    const query = search.trim().toLowerCase();
    return servers.filter((server) => {
      if (activeCategory !== "all" && server.category_slug !== activeCategory) {
        return false;
      }
      if (!query) return true;
      const haystack = [
        server.name,
        server.display_name,
        server.category_label,
        server.source_label,
        server.help_summary,
        server.help_description,
        server.help_command,
        server.help_excerpt,
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(query);
    });
  }, [activeCategory, search, servers]);

  const groupedServers = useMemo(() => {
    const groups = [];
    const byCategory = new Map();
    filteredServers.forEach((server) => {
      const key = server.category_slug;
      if (!byCategory.has(key)) {
        byCategory.set(key, {
          slug: server.category_slug,
          label: server.category_label,
          section: server.category_section,
          featured: Boolean(server.is_featured),
          items: [],
        });
      }
      byCategory.get(key).items.push(server);
    });
    byCategory.forEach((value) => groups.push(value));
    return groups;
  }, [filteredServers]);

  const readyCount = servers.filter((server) => server.status === "ready").length;

  const selectedMcpSet = useMemo(() => new Set(selectedMcpServers), [selectedMcpServers]);
  const selectedServerDetails = useMemo(
    () => servers.filter((server) => selectedMcpSet.has(server.id)),
    [selectedMcpSet, servers]
  );

  const toggleMcpServer = (serverId) => {
    if (!onSelectedMcpServersChange) return;
    onSelectedMcpServersChange((prev) => {
      const next = new Set(prev || []);
      if (next.has(serverId)) {
        next.delete(serverId);
      } else {
        next.add(serverId);
      }
      return [...next];
    });
  };

  const clearSelectedMcpServers = () => {
    onSelectedMcpServersChange?.([]);
  };

  const isDispatching = dispatchState.status === "saving";

  const onConverterFileChange = (e) => {
    setConverterManualFile(e.target.files?.[0] || null);
  };

  const onGenerateByConverter = async () => {
    const name = converterToolName.trim();
    if (!name || isConvertingMcp) return;
    setIsConvertingMcp(true);
    setConverterNotice("Generating MCP server. Please wait...");
    try {
      const res = await generateMcpByConverter({
        toolName: name,
        llmProvider: converterLlmProvider,
        manualPdf: converterManualFile,
      });
      await refreshAll();
      const warningCount = Array.isArray(res.warnings) ? res.warnings.length : 0;
      setConverterNotice(
        `MCP generated successfully: ${res.tool_name}. Output directory: ${res.server_path}${
          warningCount > 0 ? `. ${warningCount} warning(s).` : ""
        }`
      );
    } catch (err) {
      setConverterNotice(`Failed to generate MCP: ${String(err)}`);
    } finally {
      setIsConvertingMcp(false);
    }
  };

  return (
    <div className="studio-page">
      <div className="workspace-header">
        <div>
          <div className="header-title">Available Tool Studio</div>
          <div className="header-subtitle">
            Select the MCP tools dispatched to every workspace in the current project, then browse or generate more tools.
          </div>
        </div>
        <div className="page-actions">
          <button type="button" className="secondary-btn" onClick={() => refreshAll()}>
            {isRefreshing ? "Refreshing..." : "Refresh Catalog"}
          </button>
          <button type="button" className="primary-ghost-btn" onClick={onOpenChat}>
            Back To Chat
          </button>
        </div>
      </div>

      <div className="studio-scroll">
        {apiWarning && (
          <div className="warning-banner">
            {apiWarning} If you recently changed backend code, restart the backend service or rebuild the Docker container.
          </div>
        )}
        <div className="studio-summary-grid">
          <div className="studio-summary-card">
            <div className="summary-label">Available Servers</div>
            <div className="summary-value">{displayServerCount}</div>
            <div className="summary-note">{catalogNotice}</div>
          </div>
          <div className="studio-summary-card">
            <div className="summary-label">Ready To Run</div>
            <div className="summary-value">{catalogServerCount ?? readyCount}</div>
            <div className="summary-note">Only runnable tools are shown, with duplicate copy directories filtered out.</div>
          </div>
          <div className="studio-summary-card featured-summary">
            <div className="summary-label">Selected For Project</div>
            <div className="summary-value">{selectedMcpServers.length}</div>
            <div className="summary-note">
              {selectedMcpServers.length > 0
                ? "These MCP servers will be dispatched to Chatbox and Remote Lab agents in this project on their next run."
                : "Select MCP servers here to dispatch them to this project's workspaces."}
            </div>
          </div>
        </div>

        <div className="studio-action-grid">
          <section className="studio-card">
            <div className="section-title">MCP Converter</div>
            <div className="converter-row">
              <input
                className="converter-input"
                type="text"
                placeholder="Tool name (e.g. scmeta)"
                value={converterToolName}
                onChange={(e) => setConverterToolName(e.target.value)}
                disabled={isConvertingMcp}
              />
              <select
                className="converter-select"
                value={converterLlmProvider}
                onChange={(e) => setConverterLlmProvider(e.target.value)}
                disabled={isConvertingMcp}
              >
                <option value="deepseek">DeepSeek</option>
                <option value="openai">ChatGPT</option>
              </select>
              <button
                type="button"
                className="secondary-btn"
                onClick={onGenerateByConverter}
                disabled={!converterToolName.trim() || isConvertingMcp}
              >
                {isConvertingMcp ? "Converting..." : "Generate MCP"}
              </button>
            </div>
            <div className="converter-row">
              <input
                className="converter-file"
                type="file"
                accept=".pdf,.md,.markdown,.txt,application/pdf,text/markdown,text/plain"
                onChange={onConverterFileChange}
                disabled={isConvertingMcp}
              />
              <span className="file-hint">
                {converterManualFile
                  ? `Manual file: ${converterManualFile.name}`
                  : "Optionally upload .pdf, .md, .markdown, or .txt. If empty, the converter will run <tool> --help by default."}
              </span>
            </div>
            {converterNotice && <div className="panel-notice">{converterNotice}</div>}
          </section>

          <section className="studio-card featured-card">
            <div className="section-title">Featured Metabolomics</div>
            <div className="metabolomics-header">
              <div className="feature-caption">Metabolomics-related tools are highlighted as featured capabilities.</div>
            </div>
            <div className="metabolomics-tools">
              {metabolomicsTools.length === 0 && (
                <span className="file-hint">No metabolomics-related MCP servers found yet.</span>
              )}
              {metabolomicsTools.map((tool) => (
                <div
                  key={tool.name}
                  className={`tool-chip ${tool.available ? "tool-ready" : "tool-missing"}`}
                >
                  <span>{tool.label}</span>
                  <span className="tool-status">
                    {tool.available ? "ready" : "missing server"}
                  </span>
                </div>
              ))}
            </div>
            {metabolomicsNotice && <div className="panel-notice">{metabolomicsNotice}</div>}
          </section>
        </div>


        <section className="studio-card selected-mcp-panel">
          <div className="catalog-toolbar selected-mcp-toolbar">
            <div>
              <div className="section-title">Project MCP Dispatch</div>
              <div className="feature-caption">Available Tool Studio is the single place that dispatches MCP servers to Chatbox and Remote Lab agents.</div>
            </div>
            <div className="page-actions">
              <button type="button" className="secondary-btn" onClick={clearSelectedMcpServers} disabled={selectedMcpServers.length === 0 || isDispatching}>
                Clear Selection
              </button>
              <button type="button" className="primary-ghost-btn" onClick={onOpenChat}>
                Open Chatbox
              </button>
            </div>
          </div>
          {selectedServerDetails.length === 0 ? (
            <div className="empty-hint">No MCP servers selected yet.</div>
          ) : (
            <div className="selected-mcp-list">
              {selectedServerDetails.map((server) => (
                <button
                  key={server.id}
                  type="button"
                  className="selected-mcp-chip"
                  onClick={() => toggleMcpServer(server.id)}
                  title="Remove from project dispatch"
                >
                  <span>{server.display_name}</span>
                  <span>{server.source_label}</span>
                </button>
              ))}
            </div>
          )}
          {dispatchState.message && (
            <div className={`panel-notice ${dispatchState.status === "error" ? "panel-notice-error" : ""}`}>
              {dispatchState.message}
            </div>
          )}
        </section>

        <section className="studio-card">
          <div className="catalog-toolbar">
            <input
              className="catalog-search"
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search tool name, category, or source"
            />
            <div className="category-chip-row">
              {categories.map((category) => (
                <button
                  key={category.slug}
                  type="button"
                  className={`category-chip ${activeCategory === category.slug ? "active-category-chip" : ""} ${
                    category.featured ? "featured-chip" : ""
                  }`}
                  onClick={() => setActiveCategory(category.slug)}
                >
                  {category.label} ({category.count})
                </button>
              ))}
            </div>
          </div>

          {isLoading ? (
            <div className="empty-hint">Loading MCP catalog...</div>
          ) : groupedServers.length === 0 ? (
            <div className="empty-hint">No MCP servers match the current filters.</div>
          ) : (
            <div className="catalog-groups">
              {groupedServers.map((group) => (
                <section key={group.slug} className="catalog-group">
                  <div className="catalog-group-header">
                    <div>
                      <div className="catalog-group-title">
                        {group.featured ? "Featured" : group.section}
                      </div>
                      <div className="catalog-group-subtitle">
                        {group.label} · {group.items.length} servers
                      </div>
                    </div>
                  </div>
                  <div className="catalog-card-grid">
                    {group.items.map((server) => (
                      <article key={server.id} className={`catalog-card ${selectedMcpSet.has(server.id) ? "catalog-card-selected" : ""}`}> 
                        <div className="catalog-card-top">
                          <div>
                            <div className="catalog-card-title">{server.display_name}</div>
                            <div className="catalog-card-subtitle">{server.directory_name}</div>
                          </div>
                          <div className="catalog-badges">
                            <span className={`status-badge status-${server.status}`}>
                              {server.status}
                            </span>
                            <span className="source-badge">{server.source_label}</span>
                          </div>
                        </div>
                        <div className="catalog-card-desc">{server.description}</div>
                        <div className="catalog-meta-list">
                          <div className="catalog-meta-row">
                            <span>Description</span>
                            <div className="catalog-meta-body">
                              {server.help_description ||
                                server.help_summary ||
                                `No additional description is available for ${server.display_name}.`}
                            </div>
                          </div>
                          <div className="catalog-meta-row">
                            <span>Help Command</span>
                            <code>
                              {[
                                server.help_command,
                                server.help_excerpt,
                              ]
                                .filter(Boolean)
                                .join("\n") || "No matching help documentation was found."}
                            </code>
                          </div>
                        </div>
                        <div className="catalog-asset-row">
                          <span className={`asset-pill ${server.has_dockerfile ? "asset-on" : ""}`}>Dockerfile</span>
                          <span className={`asset-pill ${server.has_docker_compose ? "asset-on" : ""}`}>Compose</span>
                          <span className={`asset-pill ${server.has_environment ? "asset-on" : ""}`}>Env</span>
                          <span className={`asset-pill ${server.has_requirements ? "asset-on" : ""}`}>Requirements</span>
                        </div>
                        <div className="catalog-card-actions">
                          <button
                            type="button"
                            className={selectedMcpSet.has(server.id) ? "secondary-btn selected-action" : "primary-ghost-btn"}
                            onClick={() => toggleMcpServer(server.id)}
                            disabled={server.status !== "ready" || !server.has_server_file || isDispatching}
                          >
                            {isDispatching
                              ? "Connecting..."
                              : selectedMcpSet.has(server.id)
                                ? "Connected To Project"
                                : "Connect To Project"}
                          </button>
                        </div>
                        {server.alternate_sources?.length > 0 && (
                          <div className="panel-notice">
                            {server.alternate_sources.length} same-name directorie(s) were also found in other sources.
                          </div>
                        )}
                      </article>
                    ))}
                  </div>
                </section>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
