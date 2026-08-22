import { useEffect, useMemo, useRef, useState } from "react";
import EnzymeAgentChat from "./EnzymeAgentChat";
import { createSession, deleteSession, fetchEnzymeStructure, fetchEnzymeVector, listSessions, predictEnzymeStructure, resolveApiUrl, scoreEnzymeCandidates } from "./api";
import {
  Activity,
  ArrowLeft,
  Beaker,
  Box,
  BrainCircuit,
  Cable,
  ChevronRight,
  CircleGauge,
  Clock3,
  Copy,
  Download,
  Dna,
  ExternalLink,
  FileChartColumn,
  FlaskConical,
  FolderKanban,
  Microscope,
  Plus,
  Pipette,
  RefreshCw,
  ScanLine,
  Settings2,
  TestTube2,
  Thermometer,
  Trash2,
  X,
} from "lucide-react";

function LocalStructureViewer({ structureUrl, structureKey }) {
  const hostRef = useRef(null);
  const [viewerError, setViewerError] = useState("");

  useEffect(() => {
    let disposed = false;
    let viewer = null;
    setViewerError("");

    if (!structureUrl || !hostRef.current) return undefined;

    const loadViewer = async () => {
      try {
        const [{ Viewer }] = await Promise.all([
          import("molstar/lib/apps/viewer/app"),
          import("molstar/build/viewer/molstar.css"),
        ]);
        if (disposed) return;
        viewer = await Viewer.create(hostRef.current, {
          layoutIsExpanded: false,
          layoutShowControls: true,
          layoutShowSequence: false,
          layoutShowLog: false,
          layoutShowLeftPanel: false,
          layoutShowRemoteState: false,
          viewportShowExpand: false,
          viewportShowScreenshotControls: true,
          viewportShowSettings: true,
        });
        if (disposed) return;
        await viewer.loadStructureFromUrl(structureUrl, "pdb", false, { label: "Candidate protein" });
      } catch (error) {
        if (!disposed) setViewerError(String(error?.message || error || "Unable to render structure"));
      }
    };

    loadViewer();
    return () => {
      disposed = true;
      viewer?.dispose();
      if (hostRef.current) hostRef.current.replaceChildren();
    };
  }, [structureKey, structureUrl]);

  return (
    <div className="enzyme-local-structure-viewer">
      <div ref={hostRef} className="enzyme-local-structure-host" />
      {viewerError && <div className="enzyme-structure-render-error">3D viewer failed to load: {viewerError}</div>}
    </div>
  );
}

const TOOLBOXES = [
  {
    id: "enzyme-engineering",
    label: "Enzyme Engineering",
    description: "Design, expression, purification, and enzyme characterization workflows.",
    accent: "teal",
    icon: FlaskConical,
    tools: [
      ["Variant design", "protein_design.generate_variants", "Design engine"],
      ["Expression screen", "plate_reader.expression_screen", "Plate Reader"],
      ["Kinetics characterization", "characterization.fit_kinetics", "Analysis engine"],
    ],
  },
  {
    id: "molecular-biology",
    label: "Molecular Biology",
    description: "DNA construction, cloning, verification, and molecular quality control.",
    accent: "blue",
    icon: Dna,
    tools: [
      ["Construct assembly", "liquid_handler.assemble_plasmids", "Liquid Handler"],
      ["PCR setup", "thermocycler.prepare_pcr", "Thermal Cycler"],
      ["Construct verification", "sequencing.verify_construct", "Sequencing service"],
    ],
  },
  {
    id: "cell-engineering",
    label: "Cell Engineering",
    description: "Cell culture, transfection, viability, and phenotype measurement workflows.",
    accent: "green",
    icon: Microscope,
    tools: [
      ["Culture scheduling", "incubator.schedule_culture", "Incubator"],
      ["Cell handling", "liquid_handler.prepare_cells", "Liquid Handler"],
      ["Phenotype readout", "imager.capture_cell_assay", "Imaging system"],
    ],
  },
  {
    id: "analytical-chemistry",
    label: "Analytical Chemistry",
    description: "Reaction monitoring, chromatography, mass analysis, and assay data capture.",
    accent: "amber",
    icon: Beaker,
    tools: [
      ["Reaction setup", "liquid_handler.prepare_reaction", "Liquid Handler"],
      ["Chromatography run", "chromatography.run_method", "Chromatography system"],
      ["Mass analysis", "mass_spec.acquire_sample", "Mass spectrometer"],
    ],
  },
  {
    id: "omics",
    label: "Omics Workflows",
    description: "Sample preparation, sequencing, multi-omics analysis, and report generation.",
    accent: "violet",
    icon: FileChartColumn,
    tools: [
      ["Library preparation", "liquid_handler.prepare_library", "Liquid Handler"],
      ["Sequencing request", "sequencing.submit_run", "Sequencing service"],
      ["Analysis report", "omics.generate_report", "Analysis engine"],
    ],
  },
  {
    id: "lab-automation",
    label: "Lab Automation",
    description: "Cross-lab scheduling, plate movement, inventory, and environmental monitoring.",
    accent: "rose",
    icon: Settings2,
    tools: [
      ["Run scheduler", "orchestrator.schedule_run", "Lab gateway"],
      ["Plate transfer", "robot.transfer_plate", "Plate mover"],
      ["Inventory check", "inventory.check_consumables", "Inventory system"],
    ],
  },
];

const DEVICE_TEMPLATES = [
  { name: "Virtual Lab Gateway", type: "Future instrument orchestration", icon: Cable, toolCount: 0 },
  { name: "Liquid Handler", type: "Sample and reaction setup", icon: Pipette, toolCount: 5 },
  { name: "Thermal Cycler", type: "PCR and incubation", icon: Thermometer, toolCount: 2 },
  { name: "Plate Reader", type: "Absorbance and kinetics", icon: ScanLine, toolCount: 3 },
  { name: "Imaging System", type: "Cell and plate imaging", icon: Microscope, toolCount: 2 },
  { name: "Chromatography System", type: "Protein and reaction analysis", icon: FlaskConical, toolCount: 3 },
];

const ENZYME_PROTOCOL = [
  ["Define sequence design brief", "sequence_design.capture_brief", "Enzyme Engineering Agent", "Design specification", "Ready"],
  ["Discover starting scaffolds", "sequence_search.find_scaffolds", "Protein resource tools", "Traceable scaffold set", "Select in Tool Studio"],
  ["Generate candidate sequences", "protein_design.generate_variants", "Sequence design tools", "Candidate sequence library", "Select in Tool Studio"],
  ["Rank and select candidates", "protein_design.evaluate_candidates", "Sequence scoring tools", "Ranked sequence shortlist", "Select in Tool Studio"],
  ["Prepare codon-optimized gene order", "dna_design.prepare_gene_order", "Gene synthesis service", "Codon-optimized gene order", "Future automation"],
  ["Assemble and verify expression construct", "liquid_handler.assemble_expression_construct", "Liquid handler + sequencing", "Verified expression plasmid", "Awaiting device adapter"],
  ["Build expression strain", "robot.transform_expression_host", "Transformation workstation", "Verified production strain", "Awaiting device adapter"],
  ["Screen protein expression", "plate_reader.screen_expression", "Automated incubator + plate reader", "Expression shortlist", "Awaiting device adapter"],
  ["Purify recombinant enzyme", "chromatography.purify_protein", "Chromatography system", "Purified enzyme fractions", "Awaiting device adapter"],
  ["Characterize enzyme properties", "plate_reader.characterize_enzyme", "Liquid handler + plate reader", "Activity, stability, and kinetics dataset", "Awaiting device adapter"],
];

const ENZYME_PROTOCOL_ICONS = [
  Dna,
  Microscope,
  BrainCircuit,
  BrainCircuit,
  Dna,
  Pipette,
  TestTube2,
  ScanLine,
  FlaskConical,
  Activity,
];

function extractProteinSequences(content) {
  const sequences = [];
  const seen = new Set();
  const addSequence = (value) => {
    const sequence = String(value || "").replace(/\s+/g, "").toUpperCase();
    if (sequence.length < 20 || !/^[ACDEFGHIKLMNPQRSTVWY]+$/.test(sequence) || seen.has(sequence)) return;
    seen.add(sequence);
    sequences.push(sequence);
  };

  let wrappedSequence = "";
  const flushWrappedSequence = () => {
    addSequence(wrappedSequence);
    wrappedSequence = "";
  };

  String(content || "").split(/\r?\n/).forEach((line) => {
    const compactLine = line.trim().replace(/\s+/g, "");
    const residueLine = compactLine.toUpperCase();
    const isUppercaseSequence = compactLine === residueLine;
    if (isUppercaseSequence && residueLine.length >= 10 && /^[ACDEFGHIKLMNPQRSTVWY]+$/.test(residueLine)) {
      wrappedSequence += residueLine;
      return;
    }
    flushWrappedSequence();
    (compactLine.match(/[ACDEFGHIKLMNPQRSTVWY]{20,}/g) || []).forEach(addSequence);
  });
  flushWrappedSequence();
  return sequences;
}

function extractCandidateRankings(content) {
  const rankings = [];
  const seen = new Set();
  const blocks = String(content || "").match(/```(?:json)?\s*([\s\S]*?)```/gi) || [];

  blocks.forEach((block) => {
    const jsonText = block.replace(/^```(?:json)?\s*/i, "").replace(/```\s*$/i, "");
    try {
      const payload = JSON.parse(jsonText);
      const entries = Array.isArray(payload) ? payload : payload?.candidate_rankings;
      if (!Array.isArray(entries)) return;
      entries.forEach((entry) => {
        const rank = Number(entry?.rank);
        const candidateName = String(entry?.candidate_name || entry?.candidate || entry?.name || "").trim();
        const sequence = String(entry?.sequence || "").replace(/\s+/g, "").toUpperCase();
        if (!Number.isInteger(rank) || rank < 1 || (!candidateName && !sequence)) return;
        const key = sequence || candidateName.toLowerCase();
        if (seen.has(key)) return;
        seen.add(key);
        const rawScore = entry?.esm2_score ?? entry?.score;
        const score = Number(rawScore);
        rankings.push({
          candidateName,
          sequence,
          rank,
          score: Number.isFinite(score) ? score : null,
          status: String(entry?.status || "ranked").trim().toLowerCase() === "shortlisted"
            ? "shortlisted"
            : "ranked",
          rationale: String(entry?.rationale || "").trim(),
        });
      });
    } catch {
      // Ranking evidence is only accepted when the Agent returns valid structured data.
    }
  });

  return rankings;
}

function normalizeCandidateName(value) {
  return String(value || "")
    .trim()
    .toLowerCase()
    .replace(/^cand(?:idate)?[\s_-]*/i, "candidate ")
    .replace(/\s+/g, " ");
}

function extractGenbankRecord(content) {
  const text = String(content || "");
  const start = text.search(/^LOCUS\s+/im);
  if (start < 0) return "";
  const end = text.indexOf("\n//", start);
  if (end < 0) return "";
  return text.slice(start, end + 3).trim();
}

const DRAFT_CODONS = {
  A: "GCT", C: "TGC", D: "GAT", E: "GAA", F: "TTC", G: "GGC", H: "CAC",
  I: "ATC", K: "AAG", L: "CTG", M: "ATG", N: "AAC", P: "CCG", Q: "CAG",
  R: "CGT", S: "TCC", T: "ACC", V: "GTG", W: "TGG", Y: "TAC",
};

function buildDraftGenbank(candidate) {
  if (!candidate?.sequence) return "";
  const safeName = String(candidate.name || "PETase").replace(/[^A-Za-z0-9_]+/g, "_");
  const dna = [...candidate.sequence].map((residue) => DRAFT_CODONS[residue] || "NNN").join("");
  const formatSequence = (sequence) => {
    const lines = [];
    for (let index = 0; index < sequence.length; index += 60) {
      const groups = sequence.slice(index, index + 60).toLowerCase().match(/.{1,10}/g) || [];
      lines.push(`${String(index + 1).padStart(9)} ${groups.join(" ")}`);
    }
    return lines.join("\n");
  };
  return [
    `LOCUS       ${safeName.slice(0, 16).padEnd(16)} ${dna.length} bp    DNA     linear   SYN 18-AUG-2026`,
    `DEFINITION  Draft enzyme coding insert for ${candidate.name}.`,
    `ACCESSION   DRAFT_${safeName.toUpperCase()}`,
    "KEYWORDS    draft; insert-only; codon-mapping placeholder.",
    "SOURCE      Enzyme engineering design hypothesis",
    "  ORGANISM  synthetic DNA construct",
    "            other sequences; artificial sequences; vectors.",
    "FEATURES             Location/Qualifiers",
    `     source          1..${dna.length}`,
    '                     /organism="synthetic DNA construct"',
    '                     /note="Draft insert only; no vector backbone included"',
    `     CDS             1..${dna.length}`,
    `                     /gene="${safeName}"`,
    '                     /codon_start=1',
    `                     /translation="${candidate.sequence}"`,
    '                     /note="Codons are deterministic placeholders, not vendor-optimized DNA"',
    "ORIGIN",
    formatSequence(dna),
    "//",
  ].join("\n");
}

const INITIAL_ENZYME_PROJECTS = [
  {
    id: "enzyme-project-01",
    title: "PETase Stability Optimization",
    status: "Brief ready",
    sessionId: null,
    workflowStep: 3,
    candidates: [],
    sequenceBrief: {
      targetReaction: "Hydrolysis of PET ester bonds",
      substrateProduct: "Low-crystallinity PET to soluble terephthalate products",
      startingPoint: "Ideonella sakaiensis PETase (IsPETase) scaffold",
      objectives: "Improve stability at 50 C while retaining activity and soluble E. coli expression",
    },
  },
  {
    id: "enzyme-project-02",
    title: "LCC PET Hydrolysis - Group 02",
    status: "Brief ready",
    sessionId: null,
    workflowStep: 3,
    candidates: [],
    sequenceBrief: {
      targetReaction: "Hydrolysis of PET ester bonds",
      substrateProduct: "Semi-crystalline PET to MHET and terephthalate products",
      startingPoint: "Leaf-branch compost cutinase (LCC), UniProt G9BY57",
      objectives: "Prioritize activity near 65 C, soluble E. coli expression, and retained activity after heat exposure",
      scaffoldRecord: {
        accession: "UniProt G9BY57",
        name: "Leaf-branch compost cutinase (LCC)",
        sequence: "MDGVLWRVRTAALMAALLALAAWALVWASPSVEAQSNPYQRGPNPTRSALTADGPFSVATYTVSRLSVSGFGGGVIYYPTGTSLTFGGIAMSPGYTADASSLAWLGRRLASHGFVVLVINTNSRFDYPDSRASQLSAALNYLRTSSPSAVRARLDANRLAVAGHSMGGGGTLRIAEQNPSLKAAVPLTPWHTDKTFNTSVPVLIVGAEADTVAPVSQHAIPFYQNLPSTTPKVYVELDNASHFAPNSNNAAISVYTISWMKLWVDNDTRYRQFLCNVNDPALSDFRTNNRHCQ",
      },
    },
  },
];

const ENZYME_PROJECTS_STORAGE_KEY = "reneta.enzyme-projects.v3";
const ENZYME_ACTIVE_PROJECT_STORAGE_KEY = "reneta.enzyme-active-project.v3";

function candidateRecord(candidate, extra = {}) {
  return { ...candidate, ...extra };
}

function restoreEnzymeProjects() {
  if (typeof window === "undefined") return INITIAL_ENZYME_PROJECTS;
  try {
    const stored = JSON.parse(window.localStorage.getItem(ENZYME_PROJECTS_STORAGE_KEY) || "[]");
    if (!Array.isArray(stored) || stored.length === 0) return INITIAL_ENZYME_PROJECTS;
    const restoreProject = (project) => ({
      ...project,
      candidates: (project.candidates || []).map((candidate) => {
        if (Number.isInteger(candidate?.rank)) return candidateRecord(candidate);
        const { rankingStatus, esm2Score, rankingRationale, rank, ...unrankedCandidate } = candidate || {};
        return unrankedCandidate;
      }),
    });
    const restoredTemplates = INITIAL_ENZYME_PROJECTS.map((template) => {
      const previous = stored.find((project) => project?.id === template.id);
      return previous
        ? restoreProject({ ...template, ...previous, sequenceBrief: { ...template.sequenceBrief, ...(previous.sequenceBrief || {}) } })
        : template;
    });
    const templateIds = new Set(INITIAL_ENZYME_PROJECTS.map((project) => project.id));
    return [...restoredTemplates, ...stored.filter((project) => project?.id && !templateIds.has(project.id)).map(restoreProject)];
  } catch {
    return INITIAL_ENZYME_PROJECTS;
  }
}

const ENZYME_AGENT = {
  title: "Enzyme Engineering Agent",
  subtitle: "Research brief, protein sequence design, and protocol planning",
  placeholder: "Continue from the sequence design brief, ask for a candidate strategy, or add a computational or experimental result to analyze",
  emptyTitle: "Start an enzyme engineering workspace",
  emptyDescription: "Define the enzyme objective first, then use the same Agent to coordinate sequence design and the experimental workflow.",
  startLabel: "Start enzyme engineering agent",
};

function EnzymeEngineeringWorkspace({
  project,
  onBack,
  enzymeProjects,
  setEnzymeProjects,
  activeEnzymeProjectId,
  setActiveEnzymeProjectId,
  selectedMcpServers,
}) {
  const activeEnzymeProject = enzymeProjects.find((item) => item.id === activeEnzymeProjectId) || enzymeProjects[0];
  const [isStartingAgent, setIsStartingAgent] = useState(false);
  const [agentError, setAgentError] = useState("");
  const [editingEnzymeProjectId, setEditingEnzymeProjectId] = useState(null);
  const [editingEnzymeProjectName, setEditingEnzymeProjectName] = useState("");
  const [selectedCandidateId, setSelectedCandidateId] = useState(null);
  const [candidateView, setCandidateView] = useState("all");
  const [genbankDraft, setGenbankDraft] = useState("");
  const [genbankCopyStatus, setGenbankCopyStatus] = useState("");
  const [vectorFetchStatus, setVectorFetchStatus] = useState("");
  const [structureAccession, setStructureAccession] = useState("");
  const [structureData, setStructureData] = useState(null);
  const [structureStatus, setStructureStatus] = useState("");
  const [automationRequest, setAutomationRequest] = useState(null);
  const [orchestrationStatus, setOrchestrationStatus] = useState("Waiting for candidate evidence.");
  const candidateRankingRequestRef = useRef("");
  const activeAgent = ENZYME_AGENT;
  const activeSessionId = activeEnzymeProject?.sessionId;
  const projectCandidates = activeEnzymeProject?.candidates || [];
  const rankedCandidateCount = projectCandidates.filter((candidate) => Number.isInteger(candidate.rank)).length;
  const shortlistedCandidateCount = projectCandidates.filter((candidate) => candidate.rankingStatus === "shortlisted").length;
  const visibleCandidates = candidateView === "shortlist"
    ? projectCandidates.filter((candidate) => candidate.rankingStatus === "shortlisted")
    : projectCandidates;
  const selectedCandidate = visibleCandidates.find((candidate) => candidate.id === selectedCandidateId)
    || visibleCandidates[0]
    || null;
  const structurePdbUrl = structureData?.pdb_url
    ? (structureData.pdb_url.startsWith("http") ? structureData.pdb_url : resolveApiUrl(structureData.pdb_url))
    : "";
  useEffect(() => {
    if (structureData?.candidate_id && structureData.candidate_id !== selectedCandidate?.id) {
      setStructureData(null);
      setStructureStatus("Select Predict selected candidate to generate a structure for the active sequence.");
    }
  }, [selectedCandidate?.id, structureData?.candidate_id]);
  const sequenceBrief = activeEnzymeProject?.sequenceBrief || {};
  const vectorBackbone = activeEnzymeProject?.vectorBackbone || {};
  const vectorRecord = String(vectorBackbone.genbank || "").trim();
  const vectorReady = /^LOCUS\s+/im.test(vectorRecord);
  const sequenceBriefReady = [
    sequenceBrief.targetReaction,
    sequenceBrief.substrateProduct,
    sequenceBrief.startingPoint,
    sequenceBrief.objectives,
  ].every((value) => value?.trim());
  const currentWorkflowStep = Math.max(
    1,
    Math.min(
      ENZYME_PROTOCOL.length + 1,
      Math.max(activeEnzymeProject?.workflowStep || 1, sequenceBriefReady ? 2 : 1),
    ),
  );
  const completedWorkflowSteps = Math.max(0, currentWorkflowStep - 1);
  const nextWorkflowActions = [
    "Complete the sequence design brief.",
    "Run scaffold discovery with selected protein resource tools.",
    "Generate a candidate sequence library with selected design tools.",
    "Rank the candidate set with selected scoring tools.",
    "Review the shortlisted protein sequences. Construct planning is paused for now.",
    "Bind a virtual liquid-handler and sequencing adapter for construct assembly.",
    "Bind a transformation workstation before creating the expression strain.",
    "Bind incubation and plate-reader adapters for automated expression screening.",
    "Bind a chromatography adapter for recombinant enzyme purification.",
    "Bind liquid handling and plate-reader adapters for enzyme characterization.",
  ];
  const nextWorkflowAction = nextWorkflowActions[currentWorkflowStep - 1] || "Workflow completed. Review the validated results before starting another design round.";
  const initialAgentPrompt = [
    "I am starting an enzyme engineering project. Use the following sequence design brief as the project context.",
    `Target reaction: ${sequenceBrief.targetReaction || "Not specified"}`,
    `Substrate and product: ${sequenceBrief.substrateProduct || "Not specified"}`,
    `Starting scaffold: ${sequenceBrief.startingPoint || "Not specified"}`,
    `Optimization objective: ${sequenceBrief.objectives || "Not specified"}`,
    sequenceBrief.scaffoldRecord
      ? `Confirmed scaffold record: ${sequenceBrief.scaffoldRecord.name}, ${sequenceBrief.scaffoldRecord.accession}. Full amino-acid sequence: ${sequenceBrief.scaffoldRecord.sequence}. Treat this as the sole supplied starting sequence. Do not query external databases or verify the sequence again.`
      : "",
    "First-run scope: complete candidate-sequence generation only. Do not inspect environments, install packages, test MCP servers, benchmark known mutations, or run ESM-2 before a candidate library exists. Do not emit executable code.",
    "Use the named starting scaffold only when you can provide a traceable full amino-acid sequence. Return a small candidate library as uppercase amino-acid sequences, one sequence per line, and label each as a design hypothesis rather than a validated enzyme. If the source sequence is unavailable, stop at scaffold discovery and clearly request it instead of inventing sequences.",
    "Do not fabricate specialist-model results, validated sequences, or wet-lab outcomes. When a workflow stage is complete with evidence from the selected tools, end with: Workflow update: completed step N.",
  ].join("\n");

  const createEnzymeProject = () => {
    const nextNumber = enzymeProjects.length + 1;
    const nextProject = {
      id: `enzyme-project-${Date.now()}`,
      title: `Enzyme Project ${String(nextNumber).padStart(2, "0")}`,
      status: "Draft",
      sessionId: null,
      sequenceBrief: {},
    };
    setEnzymeProjects((current) => [nextProject, ...current]);
    setActiveEnzymeProjectId(nextProject.id);
  };

  const removeEnzymeProject = async (projectId) => {
    if (enzymeProjects.length === 1) return;
    const removedProject = enzymeProjects.find((item) => item.id === projectId);
    const remaining = enzymeProjects.filter((item) => item.id !== projectId);
    setEnzymeProjects(remaining);
    if (activeEnzymeProjectId === projectId) setActiveEnzymeProjectId(remaining[0].id);
    if (removedProject?.sessionId) {
      try {
        await deleteSession(removedProject.sessionId);
      } catch (error) {
        console.warn("Failed to delete enzyme project session:", error);
      }
    }
  };

  const startAgentSession = async () => {
    if (!activeEnzymeProject || activeSessionId || isStartingAgent) return;
    setIsStartingAgent(true);
    setAgentError("");
    try {
      const sessionId = await createSession(
        "deepseek",
        project?.id || "default",
        "protein-sequence-design",
        "enzyme-engineering",
      );
      setEnzymeProjects((current) => current.map((item) => (
        item.id === activeEnzymeProject.id
          ? { ...item, sessionId, workflowStep: Math.max(item.workflowStep || 1, 2) }
          : item
      )));
    } catch (error) {
      setAgentError(error instanceof Error ? error.message : String(error));
    } finally {
      setIsStartingAgent(false);
    }
  };

  const updateSequenceBrief = (field, value) => {
    if (!activeEnzymeProject) return;
    setEnzymeProjects((current) => current.map((item) => (
      item.id === activeEnzymeProject.id
        ? { ...item, sequenceBrief: { ...(item.sequenceBrief || {}), [field]: value } }
        : item
    )));
  };

  const updateVectorBackbone = (field, value) => {
    if (!activeEnzymeProject) return;
    setEnzymeProjects((current) => current.map((item) => (
      item.id === activeEnzymeProject.id
        ? { ...item, vectorBackbone: { ...(item.vectorBackbone || {}), [field]: value } }
        : item
    )));
  };

  const fetchVectorRecord = async () => {
    const accession = String(vectorBackbone.accession || "").trim();
    if (!activeSessionId || !accession) return;
    setVectorFetchStatus("Fetching GenBank record from NCBI...");
    try {
      const result = await fetchEnzymeVector(activeSessionId, accession);
      updateVectorBackbone("accession", result.accession || accession);
      updateVectorBackbone("source", result.source || "NCBI GenBank");
      updateVectorBackbone("locus", result.locus || accession);
      updateVectorBackbone("genbank", result.genbank || "");
      setVectorFetchStatus(`Loaded ${result.locus || result.accession || accession} from NCBI GenBank.`);
    } catch (error) {
      setVectorFetchStatus(`Vector retrieval failed: ${String(error.message || error)}`);
    }
  };

  const fetchStructureRecord = async () => {
    const accession = structureAccession.trim();
    if (!activeSessionId || !accession) return;
    setStructureStatus("Loading AlphaFold DB prediction...");
    try {
      const result = await fetchEnzymeStructure(activeSessionId, accession);
      setStructureData(result);
      setStructureAccession(result.accession || accession);
      setStructureStatus(`Loaded ${result.model_id || result.accession} from AlphaFold DB.`);
    } catch (error) {
      setStructureData(null);
      setStructureStatus(`Structure lookup failed: ${String(error.message || error)}`);
    }
  };

  const predictSelectedCandidateStructure = async () => {
    if (!activeSessionId || !selectedCandidate) return;
    setStructureStatus("Predicting " + selectedCandidate.name + " with ESMFold...");
    try {
      const result = await predictEnzymeStructure(activeSessionId, selectedCandidate);
      setStructureData(result);
      setStructureStatus("Loaded " + result.model_id + " prediction for " + result.candidate_name + ".");
    } catch (error) {
      setStructureData(null);
      setStructureStatus("Structure prediction failed: " + String(error.message || error));
    }
  };

  useEffect(() => {
    const scaffoldAccession = String(sequenceBrief.scaffoldRecord?.accession || "")
      .replace(/^UniProt\s+/i, "")
      .trim();
    if (!structureAccession && scaffoldAccession) setStructureAccession(scaffoldAccession);
  }, [sequenceBrief.scaffoldRecord?.accession, structureAccession]);

  const renewWorkflowProgress = () => {
    if (!activeEnzymeProject) return;
    setEnzymeProjects((current) => current.map((item) => (
      item.id === activeEnzymeProject.id
        ? {
          ...item,
          workflowStep: sequenceBriefReady ? 2 : 1,
        }
        : item
    )));
  };

  const queueWorkflowTask = (stage, message) => {
    setAutomationRequest({
      id: `${activeEnzymeProject?.id || "enzyme"}-${stage}-${Date.now()}`,
      projectId: activeEnzymeProject?.id || "",
      stage,
      message,
    });
    setOrchestrationStatus(stage === "candidate-ranking"
      ? "Ranking candidates with ESM-2."
      : "Preparing gene and expression-construct plan.");
  };

  const rankCandidatesWithEsm2 = async (candidates) => {
    if (!activeEnzymeProject || !activeSessionId || candidates.length === 0) return;
    // Keep the request id stable when the UI reorders candidates after ranking.
    const requestSignature = `${activeSessionId}:${candidates.map((candidate) => candidate.sequence).sort().join(":")}`;
    if (candidateRankingRequestRef.current === requestSignature) return;
    candidateRankingRequestRef.current = requestSignature;
    setOrchestrationStatus("Ranking candidates with the dispatched ESM-2 service.");

    try {
      const result = await scoreEnzymeCandidates(activeSessionId, candidates);
      const rankingBySequence = new Map((result.rankings || []).map((ranking) => [ranking.sequence, ranking]));
      setEnzymeProjects((current) => current.map((item) => {
        if (item.id !== activeEnzymeProject.id) return item;
        const rankedCandidates = (item.candidates || []).map((candidate) => {
          const ranking = rankingBySequence.get(candidate.sequence);
          if (!ranking) return candidate;
          return candidateRecord(candidate, {
            rank: ranking.rank,
            esm2Score: ranking.esm2_score,
            rankingStatus: ranking.status || (ranking.rank <= 3 ? "shortlisted" : "ranked"),
            rankingRationale: ranking.rationale,
          });
        }).sort((left, right) => (left.rank || Number.MAX_SAFE_INTEGER) - (right.rank || Number.MAX_SAFE_INTEGER));
        return { ...item, candidates: rankedCandidates, workflowStep: Math.max(item.workflowStep || 1, 5) };
      }));
      setCandidateView("shortlist");
      setOrchestrationStatus("ESM-2 ranking complete. Shortlist protein sequences are ready; construct planning is paused.");
    } catch (error) {
      candidateRankingRequestRef.current = "";
      setOrchestrationStatus(`ESM-2 ranking failed: ${String(error.message || error)}`);
    }
  };

  const registerAgentCandidates = ({ content, fromHistory = false }) => {
    const sequences = extractProteinSequences(content);
    const candidateRankings = extractCandidateRankings(content);
    const genbankRecord = extractGenbankRecord(content);
    const completedStepMatch = String(content || "").match(/workflow\s+update\s*:\s*completed\s+step\s*(\d+)/i);
    const completedStep = Number(completedStepMatch?.[1] || 0);
    if (!activeEnzymeProject || (sequences.length === 0 && candidateRankings.length === 0 && !completedStep)) return;
    if (genbankRecord) setGenbankDraft(genbankRecord);
    setEnzymeProjects((current) => current.map((item) => {
      if (item.id !== activeEnzymeProject.id) return item;
      const existingCandidates = item.candidates || [];
      const existingSequences = new Set(existingCandidates.map((candidate) => candidate.sequence));
      const newCandidates = sequences
        .filter((sequence) => !existingSequences.has(sequence))
        .map((sequence, index) => candidateRecord({
          id: `${item.id}-${Date.now()}-${index}`,
          name: `Candidate ${String(existingCandidates.length + index + 1).padStart(2, "0")}`,
          sequence,
        }));
      const candidates = [...existingCandidates, ...newCandidates].map((candidate) => candidateRecord(candidate));
      const rankingsByCandidate = new Map();
      candidateRankings.forEach((ranking) => {
        const nameKey = normalizeCandidateName(ranking.candidateName);
        if (ranking.sequence) rankingsByCandidate.set(ranking.sequence, ranking);
        if (nameKey) rankingsByCandidate.set(nameKey, ranking);
      });
      const rankedCandidates = candidates.map((candidate) => {
        const ranking = rankingsByCandidate.get(candidate.sequence)
          || rankingsByCandidate.get(normalizeCandidateName(candidate.name));
        if (!ranking) return candidate;
        return candidateRecord(candidate, {
          rank: ranking.rank,
          esm2Score: ranking.score,
          rankingStatus: ranking.status || (ranking.rank <= 3 ? "shortlisted" : "ranked"),
          rankingRationale: ranking.rationale,
        });
      }).sort((a, b) => {
        const leftRank = Number.isInteger(a.rank) ? a.rank : Number.MAX_SAFE_INTEGER;
        const rightRank = Number.isInteger(b.rank) ? b.rank : Number.MAX_SAFE_INTEGER;
        return leftRank - rightRank;
      });
      const nextWorkflowStep = Math.min(
        ENZYME_PROTOCOL.length + 1,
        Math.max(
          item.workflowStep || 1,
          completedStep > 0 ? completedStep + 1 : 1,
          rankedCandidates.length > 0 ? 4 : 1,
        ),
      );
      return { ...item, candidates: rankedCandidates, workflowStep: nextWorkflowStep };
    }));

    const existingSequences = new Set(projectCandidates.map((candidate) => candidate.sequence));
    const candidatesForRanking = [
      ...projectCandidates,
      ...sequences
        .filter((sequence) => !existingSequences.has(sequence))
        .map((sequence, index) => ({
          id: `${activeEnzymeProject.id}-pending-${index}`,
          name: `Candidate ${String(projectCandidates.length + index + 1).padStart(2, "0")}`,
          sequence,
        })),
    ];
    if (sequences.length > 0) setCandidateView("all");
    if (!fromHistory && sequences.length > 0) {
      rankCandidatesWithEsm2(candidatesForRanking);
    }
  };

  const copyGenbankDraft = async () => {
    if (!genbankDraft.trim()) return;
    try {
      await navigator.clipboard.writeText(genbankDraft);
      setGenbankCopyStatus("Copied");
    } catch {
      setGenbankCopyStatus("Copy failed");
    }
    window.setTimeout(() => setGenbankCopyStatus(""), 1800);
  };

  const generateGenbankDraft = () => {
    const draft = buildDraftGenbank(selectedCandidate);
    if (draft) setGenbankDraft(draft);
  };

  const downloadGenbankDraft = () => {
    if (!genbankDraft.trim()) return;
    const blob = new Blob([genbankDraft], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${String(selectedCandidate?.name || "enzyme_construct").replace(/[^A-Za-z0-9_-]+/g, "_")}.gb`;
    link.click();
    URL.revokeObjectURL(url);
  };

  useEffect(() => {
    if (!activeEnzymeProject || !activeSessionId || projectCandidates.length === 0) return;
    const hasUnrankedCandidates = projectCandidates.some((candidate) => !Number.isInteger(candidate.rank));
    if (hasUnrankedCandidates) {
      setOrchestrationStatus("Candidate library detected. Checking the dispatched ESM-2 service and starting ranking automatically.");
      rankCandidatesWithEsm2(projectCandidates);
    }
  }, [
    activeEnzymeProject,
    activeSessionId,
    automationRequest,
    currentWorkflowStep,
    rankedCandidateCount,
    projectCandidates.length,
    projectCandidates,
    selectedMcpServers,
  ]);

  const beginRenameEnzymeProject = (enzymeProject) => {
    setEditingEnzymeProjectId(enzymeProject.id);
    setEditingEnzymeProjectName(enzymeProject.title);
  };

  const finishRenameEnzymeProject = () => {
    if (!editingEnzymeProjectId) return;
    const nextTitle = editingEnzymeProjectName.trim();
    if (nextTitle) {
      setEnzymeProjects((current) => current.map((item) => (
        item.id === editingEnzymeProjectId ? { ...item, title: nextTitle.slice(0, 80) } : item
      )));
    }
    setEditingEnzymeProjectId(null);
    setEditingEnzymeProjectName("");
  };

  return (
    <main className="remote-lab-workspace enzyme-lab-workspace">
      <header className="remote-lab-header enzyme-lab-header">
        <div className="enzyme-lab-heading">
          <button type="button" className="remote-lab-icon-btn" onClick={onBack} title="Back to Remote Lab" aria-label="Back to Remote Lab"><ArrowLeft size={16} aria-hidden="true" /></button>
          <div>
            <div className="remote-lab-kicker">Remote Lab / Tool package</div>
            <h1>Enzyme Engineering</h1>
            <p>{project?.name ? `${project.name} / ${activeEnzymeProject?.title || "Project"}` : activeEnzymeProject?.title}</p>
          </div>
        </div>
        <div className="remote-lab-gateway-status"><span /> Gateway not configured</div>
      </header>

      <div className="remote-lab-scroll">
        <div className="enzyme-lab-project-shell">
          <aside className="enzyme-project-sidebar" aria-label="Enzyme engineering projects">
            <div className="enzyme-project-sidebar-header">
              <span>Projects</span>
              <button type="button" className="remote-lab-icon-btn" onClick={createEnzymeProject} title="Create enzyme project" aria-label="Create enzyme project"><Plus size={15} aria-hidden="true" /></button>
            </div>
            <div className="enzyme-project-list">
              {enzymeProjects.map((enzymeProject) => (
                <div className={`enzyme-project-item ${activeEnzymeProjectId === enzymeProject.id ? "enzyme-project-item-active" : ""}`} key={enzymeProject.id}>
                  {editingEnzymeProjectId === enzymeProject.id ? (
                    <input
                      className="enzyme-project-rename-input"
                      value={editingEnzymeProjectName}
                      onChange={(event) => setEditingEnzymeProjectName(event.target.value)}
                      onBlur={finishRenameEnzymeProject}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") finishRenameEnzymeProject();
                        if (event.key === "Escape") {
                          setEditingEnzymeProjectId(null);
                          setEditingEnzymeProjectName("");
                        }
                      }}
                      autoFocus
                      aria-label={`Rename ${enzymeProject.title}`}
                    />
                  ) : (
                    <button type="button" className="enzyme-project-select" onClick={() => setActiveEnzymeProjectId(enzymeProject.id)} title={enzymeProject.title}>
                      <FolderKanban size={15} aria-hidden="true" />
                      <span><strong>{enzymeProject.title}</strong><small>{enzymeProject.status} / 0 runs</small></span>
                    </button>
                  )}
                  <button type="button" className="enzyme-project-settings" onClick={() => beginRenameEnzymeProject(enzymeProject)} title="Rename enzyme project" aria-label={`Rename ${enzymeProject.title}`}><Settings2 size={13} aria-hidden="true" /></button>
                  <button type="button" className="enzyme-project-delete" onClick={() => removeEnzymeProject(enzymeProject.id)} disabled={enzymeProjects.length === 1} title="Delete enzyme project" aria-label={`Delete ${enzymeProject.title}`}><Trash2 size={14} aria-hidden="true" /></button>
                </div>
              ))}
            </div>
          </aside>

          <div className="enzyme-lab-project-content">
            <section className="remote-lab-panel enzyme-sequence-brief" aria-label="Protein sequence design brief">
              <div className="remote-lab-panel-header compact">
                <div>
                  <h2><span className="enzyme-step-index">1</span> Sequence design brief</h2>
                  <p>Start with the protein you need. The Agent will turn this brief into a specialist-model workflow.</p>
                </div>
                <span className="remote-lab-draft-badge">Draft</span>
              </div>
              <div className="enzyme-sequence-brief-grid">
                <label>
                  <span>Target reaction</span>
                  <input value={activeEnzymeProject?.sequenceBrief?.targetReaction || ""} onChange={(event) => updateSequenceBrief("targetReaction", event.target.value)} placeholder="e.g. asymmetric reduction of a ketone" />
                </label>
                <label>
                  <span>Substrate → product</span>
                  <input value={activeEnzymeProject?.sequenceBrief?.substrateProduct || ""} onChange={(event) => updateSequenceBrief("substrateProduct", event.target.value)} placeholder="Molecule, class, or transformation" />
                </label>
                <label>
                  <span>Starting point</span>
                  <input value={activeEnzymeProject?.sequenceBrief?.startingPoint || ""} onChange={(event) => updateSequenceBrief("startingPoint", event.target.value)} placeholder="Known sequence, family, or de novo" />
                </label>
                <label>
                  <span>Optimization objective</span>
                  <input value={activeEnzymeProject?.sequenceBrief?.objectives || ""} onChange={(event) => updateSequenceBrief("objectives", event.target.value)} placeholder="Activity, selectivity, stability, expression..." />
                </label>
              </div>
            </section>

            <div className="enzyme-lab-agent-surface">
              {activeSessionId ? (
                <EnzymeAgentChat
                  key={activeSessionId}
                  sessionId={activeSessionId}
                  selectedMcpServers={selectedMcpServers}
                  initialInput={initialAgentPrompt}
                  onFinalResult={registerAgentCandidates}
                  autoRunRequest={automationRequest?.projectId === activeEnzymeProject?.id ? automationRequest : null}
                  onTitleChange={(title) => {
                    if (!title || !/^Enzyme Project \d+$/.test(activeEnzymeProject.title)) return;
                    setEnzymeProjects((current) => current.map((item) => (
                      item.id === activeEnzymeProject.id ? { ...item, title } : item
                    )));
                  }}
                />
              ) : (
                <div className="enzyme-lab-agent-empty">
                  <div className="enzyme-lab-agent-empty-icon"><FlaskConical size={20} aria-hidden="true" /></div>
                  <strong>{activeAgent.emptyTitle}</strong>
                  <span>{activeAgent.emptyDescription}</span>
                  {agentError && <span className="enzyme-lab-agent-error">{agentError}</span>}
                  <button type="button" className="remote-lab-primary-btn icon-text-btn" onClick={startAgentSession} disabled={isStartingAgent}>
                    <Activity size={14} aria-hidden="true" /> {isStartingAgent ? "Starting agent..." : activeAgent.startLabel}
                  </button>
                </div>
              )}
            </div>

            <div className="enzyme-lab-layout">
              <section className="remote-lab-panel enzyme-candidate-panel">
              <div className="remote-lab-panel-header compact">
                <div><h2>Candidate sequences</h2><p>{rankedCandidateCount > 0 ? `${rankedCandidateCount} ESM-2 ranked / ${shortlistedCandidateCount} shortlisted` : "Captured from Enzyme Engineering Agent outputs."}</p></div>
                <span className="remote-lab-count-badge">{projectCandidates.length}</span>
              </div>
              <div className="enzyme-candidate-tabs" role="tablist" aria-label="Candidate sequence views">
                <button
                  type="button"
                  role="tab"
                  aria-selected={candidateView === "all"}
                  className={candidateView === "all" ? "enzyme-candidate-tab enzyme-candidate-tab-active" : "enzyme-candidate-tab"}
                  onClick={() => setCandidateView("all")}
                >
                  Candidate sequences <span>{projectCandidates.length}</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={candidateView === "shortlist"}
                  className={candidateView === "shortlist" ? "enzyme-candidate-tab enzyme-candidate-tab-active" : "enzyme-candidate-tab"}
                  onClick={() => setCandidateView("shortlist")}
                >
                  Shortlist <span>{shortlistedCandidateCount}</span>
                </button>
              </div>
              {projectCandidates.length === 0 ? (
                <div className="enzyme-candidate-empty"><Dna size={16} aria-hidden="true" /><span>Candidate protein sequences will appear after the Agent returns them.</span></div>
              ) : visibleCandidates.length === 0 ? (
                <div className="enzyme-candidate-empty"><Dna size={16} aria-hidden="true" /><span>ESM-2 is ranking the candidate protein sequences. The shortlist will appear automatically when ranking completes.</span></div>
              ) : (
                <>
                  <div className="enzyme-candidate-list" aria-label="Candidate sequence selector">
                    {visibleCandidates.map((candidate) => (
                    <button
                      type="button"
                      className={`enzyme-candidate-item ${selectedCandidate?.id === candidate.id ? "enzyme-candidate-item-selected" : ""}`}
                      key={candidate.id}
                      onClick={() => setSelectedCandidateId(candidate.id)}
                    >
                      <div className="enzyme-candidate-item-heading">
                        <div><strong>{candidate.name}</strong><small>{candidate.sequence.length} aa</small></div>
                        {(Number.isInteger(candidate.rank) || candidate.rankingStatus === "shortlisted") && (
                          <div className="enzyme-candidate-rank-meta">
                            {Number.isInteger(candidate.rank) && <span className="enzyme-candidate-rank">#{candidate.rank}</span>}
                            {candidate.esm2Score != null && <span>ESM-2 {candidate.esm2Score.toFixed(3)}</span>}
                            {candidate.rankingStatus === "shortlisted" && <span className="enzyme-candidate-shortlist">Shortlisted</span>}
                          </div>
                        )}
                      </div>
                      <code>{candidate.sequence.slice(0, 72)}{candidate.sequence.length > 72 ? "..." : ""}</code>
                    </button>
                    ))}
                  </div>
                  {selectedCandidate && (
                    <div className="enzyme-candidate-preview">
                      <div><strong>{selectedCandidate.name}{Number.isInteger(selectedCandidate.rank) ? ` / Rank #${selectedCandidate.rank}` : ""}</strong><small>{selectedCandidate.sequence.length} aa</small></div>
                      <code>{selectedCandidate.sequence}</code>
                    </div>
                  )}
                </>
              )}
                <div className="enzyme-candidate-note">{candidateView === "shortlist" ? "Shortlist contains the top computationally ranked protein sequences. These are hypotheses and still require experimental validation." : "Agent-proposed protein sequences are shown here before ESM-2 ranking; no plasmid or vector is required at this stage."}</div>
              </section>

              <aside className="enzyme-lab-sidebar">
                <section className="remote-lab-panel enzyme-lab-progress-panel">
                  <div className="remote-lab-panel-header compact">
                    <div><h2>Workflow progress</h2><p>Current project stage and prerequisites.</p></div>
                    <div className="enzyme-lab-progress-header-actions">
                      <button type="button" className="remote-lab-icon-btn" onClick={renewWorkflowProgress} title="Renew workflow progress" aria-label="Renew workflow progress"><RefreshCw size={14} aria-hidden="true" /></button>
                      <span className="remote-lab-count-badge">{completedWorkflowSteps}/{ENZYME_PROTOCOL.length}</span>
                    </div>
                  </div>
                  <div className="enzyme-lab-progress-summary"><CircleGauge size={15} aria-hidden="true" /><span>{nextWorkflowAction}</span></div>
                  <div className="enzyme-lab-orchestration-status"><Activity size={13} aria-hidden="true" /><span>{orchestrationStatus}</span></div>
                  <div className="enzyme-lab-progress-list">
                    {ENZYME_PROTOCOL.map(([name, , , , availability], index) => {
                      const stepNumber = index + 1;
                      const state = stepNumber < currentWorkflowStep
                        ? "complete"
                        : stepNumber === currentWorkflowStep
                          ? "current"
                          : availability === "Awaiting device adapter" || availability === "Future automation"
                            ? "automation"
                            : availability === "Awaiting model"
                            ? "blocked"
                            : "waiting";
                      const label = state === "complete"
                        ? "Complete"
                        : state === "current"
                          ? "In progress"
                          : state === "automation"
                            ? "Automation pending"
                          : state === "blocked"
                            ? "Blocked"
                            : "Waiting";
                      return <div className={`enzyme-lab-progress-step enzyme-lab-progress-${state}`} key={name}><span>{stepNumber}</span><strong>{name}</strong><small>{label}</small></div>;
                    })}
                  </div>
                </section>
              </aside>
              <section className="remote-lab-panel enzyme-structure-panel" aria-label="Protein structure viewer">
                <div className="remote-lab-panel-header compact">
                  <div>
                    <h2><Box size={15} aria-hidden="true" /> Candidate protein structure</h2>
                    <p>Predict the selected candidate sequence, or load an existing AlphaFold DB scaffold model.</p>
                  </div>
                  <span className={`remote-lab-draft-badge ${structureData ? "enzyme-structure-ready" : ""}`}>{structureData ? structureData.model_id || "Model loaded" : "ESMFold / AlphaFold DB"}</span>
                </div>
                <div className="enzyme-structure-toolbar">
                  <button type="button" className="primary-ghost-btn icon-text-btn" onClick={predictSelectedCandidateStructure} disabled={!activeSessionId || !selectedCandidate}>
                    <Box size={13} aria-hidden="true" /> Predict selected candidate
                  </button>
                  <label className="enzyme-structure-accession">
                    <span>UniProt accession</span>
                    <input
                      value={structureAccession}
                      onChange={(event) => setStructureAccession(event.target.value)}
                      placeholder="e.g. G9BY57"
                      aria-label="UniProt accession for AlphaFold structure"
                    />
                  </label>
                  <button type="button" className="secondary-btn icon-text-btn" onClick={fetchStructureRecord} disabled={!activeSessionId || !structureAccession.trim()}>
                    <Box size={13} aria-hidden="true" /> Load structure
                  </button>
                  {structureData?.entry_url && <a className="enzyme-vector-link" href={structureData.entry_url} target="_blank" rel="noreferrer" title="Open the structure in AlphaFold DB"><ExternalLink size={13} aria-hidden="true" /> AlphaFold DB</a>}
                </div>
                {structurePdbUrl ? (
                  <LocalStructureViewer
                    structureUrl={structurePdbUrl}
                    structureKey={`${structureData.candidate_id || structureData.accession || "structure"}:${structurePdbUrl}`}
                  />
                ) : (
                  <div className="enzyme-structure-empty"><Box size={18} aria-hidden="true" /><span>{structureStatus || "Select a candidate and run structure prediction, or enter a UniProt accession for an AlphaFold DB scaffold model."}</span></div>
                )}
                <div className="enzyme-structure-footer">
                  <span>{structureStatus || (structureData ? `${structureData.sequence_length || "?"} aa / ${structureData.model_id || "structure model"}${structureData.mean_plddt != null ? ` / mean pLDDT ${structureData.mean_plddt}` : ""}` : "Candidate prediction uses ESMFold; AlphaFold DB is available for deposited UniProt scaffolds.")}</span>
                  {structurePdbUrl && <a href={structurePdbUrl} target="_blank" rel="noreferrer">Download PDB</a>}
                </div>
              </section>
              <section className="remote-lab-panel enzyme-vector-panel" aria-label="Vector backbone">
                <div className="remote-lab-panel-header compact">
                  <div>
                    <h2>Vector backbone <code>plasmid DNA</code></h2>
                    <p>Bring the real backbone into the workflow before assembling a complete plasmid GenBank record.</p>
                  </div>
                  <span className={`remote-lab-draft-badge ${vectorReady ? "enzyme-vector-ready" : ""}`}>{vectorReady ? "Backbone loaded" : "Required"}</span>
                </div>
                <div className="enzyme-vector-toolbar">
                  <label className="enzyme-vector-accession">
                    <span>NCBI nucleotide accession</span>
                    <input
                      value={vectorBackbone.accession || ""}
                      onChange={(event) => updateVectorBackbone("accession", event.target.value)}
                      placeholder="e.g. NC_001416.1 or your plasmid accession"
                      aria-label="NCBI nucleotide accession"
                    />
                  </label>
                  <button type="button" className="primary-ghost-btn icon-text-btn" onClick={fetchVectorRecord} disabled={!activeSessionId || !String(vectorBackbone.accession || "").trim()}>
                    <Download size={13} aria-hidden="true" /> Fetch GenBank
                  </button>
                  <a className="enzyme-vector-link" href={vectorBackbone.accession ? `https://www.ncbi.nlm.nih.gov/nuccore/${encodeURIComponent(vectorBackbone.accession)}` : "https://www.ncbi.nlm.nih.gov/nuccore/"} target="_blank" rel="noreferrer" title="Open this accession in NCBI">
                    <ExternalLink size={13} aria-hidden="true" /> NCBI
                  </a>
                  <a className="enzyme-vector-link" href="https://www.addgene.org/search/catalog/plasmids/" target="_blank" rel="noreferrer" title="Search plasmids at Addgene">
                    <ExternalLink size={13} aria-hidden="true" /> Addgene
                  </a>
                </div>
                <textarea
                  className="enzyme-vector-textarea"
                  value={vectorRecord}
                  onChange={(event) => updateVectorBackbone("genbank", event.target.value)}
                  placeholder="Paste the plasmid GenBank record from Addgene, NCBI, or SnapGene here..."
                  spellCheck="false"
                  aria-label="Vector GenBank record"
                />
                <div className="enzyme-vector-footer">
                  <span>{vectorFetchStatus || (vectorReady ? `${vectorBackbone.source || "Manual GenBank"} / ${vectorBackbone.locus || vectorBackbone.accession || "record"}` : "No vector record loaded. The shortlist is protein-only until a backbone is supplied.")}</span>
                  <button type="button" className="secondary-btn" onClick={() => { updateVectorBackbone("genbank", ""); setVectorFetchStatus(""); }} disabled={!vectorRecord}>
                    Clear backbone
                  </button>
                </div>
              </section>
              <section className="remote-lab-panel enzyme-genbank-panel" aria-label="GenBank output">
                <div className="remote-lab-panel-header compact">
                  <div>
                    <h2>GenBank output <code>.gb</code></h2>
                    <p>Final output is a plasmid DNA record; the current generator remains an insert-only draft until backbone assembly settings are confirmed.</p>
                  </div>
                  <span className="remote-lab-draft-badge">Draft</span>
                </div>
                <textarea
                  className="enzyme-genbank-textarea"
                  value={genbankDraft}
                  onChange={(event) => setGenbankDraft(event.target.value)}
                  placeholder="LOCUS ...\nFEATURES ...\nORIGIN ...\n//"
                  spellCheck="false"
                  aria-label="GenBank record"
                />
                <div className="enzyme-genbank-footer">
                  <span>{genbankDraft.trim() ? "Record present. Backbone and codon-optimization fields must still be verified." : "No GenBank record captured yet. You can paste one from the Agent conversation."}</span>
                  <div className="page-actions">
                    <button type="button" className="primary-ghost-btn icon-text-btn" onClick={generateGenbankDraft} disabled={!selectedCandidate}>
                      <Download size={13} aria-hidden="true" /> Generate insert draft .gb
                    </button>
                    <button type="button" className="secondary-btn" onClick={() => setGenbankDraft("")} disabled={!genbankDraft}>
                      Clear
                    </button>
                    <button type="button" className="primary-ghost-btn icon-text-btn" onClick={copyGenbankDraft} disabled={!genbankDraft.trim()}>
                      <Copy size={13} aria-hidden="true" /> {genbankCopyStatus || "Copy .gb"}
                    </button>
                    <button type="button" className="secondary-btn icon-text-btn" onClick={downloadGenbankDraft} disabled={!genbankDraft.trim()}>
                      <Download size={13} aria-hidden="true" /> Download .gb
                    </button>
                  </div>
                </div>
              </section>
            </div>
            <section className="remote-lab-panel enzyme-lab-protocol-panel">
              <div className="remote-lab-panel-header"><div><h2>Protocol blueprint</h2><p>Ten stages with their required tools, future devices, and expected outputs.</p></div></div>
              <div className="enzyme-lab-phase-list">
                {ENZYME_PROTOCOL.map(([name, tool, device, output, status], index) => (
                  <div className="enzyme-lab-phase" key={tool}>
                    <span className="enzyme-lab-phase-number">{index + 1}</span>
                    <span className="enzyme-lab-phase-icon">{(() => {
                      const ProtocolIcon = ENZYME_PROTOCOL_ICONS[index] || FlaskConical;
                      return <ProtocolIcon size={16} aria-hidden="true" />;
                    })()}</span>
                    <div><strong>{name}</strong><code>{tool}</code></div>
                    <span className="enzyme-lab-device-name">{device}</span>
                    <span className={`remote-lab-stage-status ${status === "Connected" ? "remote-lab-stage-connected" : ""}`}>{status}</span>
                    <ChevronRight size={15} aria-hidden="true" />
                    <small>{output}</small>
                  </div>
                ))}
              </div>
            </section>
          </div>
        </div>
      </div>
    </main>
  );
}

export default function RemoteLab({ project, selectedMcpServers = [] }) {
  const [selectedToolboxId, setSelectedToolboxId] = useState(TOOLBOXES[0].id);
  const [activeWorkspace, setActiveWorkspace] = useState(null);
  const [enzymeProjects, setEnzymeProjects] = useState(restoreEnzymeProjects);
  const [activeEnzymeProjectId, setActiveEnzymeProjectId] = useState(() => {
    if (typeof window === "undefined") return INITIAL_ENZYME_PROJECTS[0].id;
    return window.localStorage.getItem(ENZYME_ACTIVE_PROJECT_STORAGE_KEY) || INITIAL_ENZYME_PROJECTS[0].id;
  });
  const [isDeviceConnectionOpen, setIsDeviceConnectionOpen] = useState(false);
  const [deviceName, setDeviceName] = useState("");
  const [connectionType, setConnectionType] = useState("Lab gateway");
  const [gatewayEndpoint, setGatewayEndpoint] = useState("");
  const [draftAdapters, setDraftAdapters] = useState([]);
  const selectedToolbox = useMemo(
    () => TOOLBOXES.find((toolbox) => toolbox.id === selectedToolboxId) || TOOLBOXES[0],
    [selectedToolboxId]
  );
  const SelectedIcon = selectedToolbox.icon;

  useEffect(() => {
    window.localStorage.setItem(ENZYME_PROJECTS_STORAGE_KEY, JSON.stringify(enzymeProjects));
  }, [enzymeProjects]);

  useEffect(() => {
    window.localStorage.setItem(ENZYME_ACTIVE_PROJECT_STORAGE_KEY, activeEnzymeProjectId);
  }, [activeEnzymeProjectId]);

  useEffect(() => {
    let active = true;
    listSessions("enzyme-engineering")
      .then(({ sessions = [] }) => {
        if (!active || sessions.length === 0) return;
        const latestFirst = [...sessions].sort((left, right) => String(right.updated_at).localeCompare(String(left.updated_at)));
        setEnzymeProjects((current) => {
          const liveSessionIds = new Set(latestFirst.map((session) => session.session_id));
          const attachedIds = new Set(current.map((item) => item.sessionId).filter((sessionId) => liveSessionIds.has(sessionId)));
          const availableSessions = latestFirst.filter((session) => !attachedIds.has(session.session_id));
          if (availableSessions.length === 0) return current;
          let sessionIndex = 0;
          return current.map((item) => {
            if (item.sessionId && liveSessionIds.has(item.sessionId)) return item;
            if (sessionIndex >= availableSessions.length) return { ...item, sessionId: null };
            const session = availableSessions[sessionIndex++];
            return { ...item, sessionId: session.session_id, workflowStep: Math.max(item.workflowStep || 1, 3) };
          });
        });
      })
      .catch((error) => console.warn("Failed to restore Enzyme Engineering sessions:", error));
    return () => {
      active = false;
    };
  }, []);

  const addAdapter = (event) => {
    event.preventDefault();
    const name = deviceName.trim();
    const endpoint = gatewayEndpoint.trim();
    if (!name || !endpoint) return;
    setDraftAdapters((current) => [...current, {
      id: `${Date.now()}-${name}`,
      name,
      connectionType,
      endpoint,
    }]);
    setDeviceName("");
    setConnectionType("Lab gateway");
    setGatewayEndpoint("");
    setIsDeviceConnectionOpen(false);
  };

  if (activeWorkspace === "enzyme-engineering") {
    return (
      <EnzymeEngineeringWorkspace
        project={project}
        onBack={() => setActiveWorkspace(null)}
        enzymeProjects={enzymeProjects}
        setEnzymeProjects={setEnzymeProjects}
        activeEnzymeProjectId={activeEnzymeProjectId}
        setActiveEnzymeProjectId={setActiveEnzymeProjectId}
        selectedMcpServers={selectedMcpServers}
      />
    );
  }

  return (
    <main className="remote-lab-workspace">
      <header className="remote-lab-header">
        <div>
          <div className="remote-lab-kicker">Lab operations</div>
          <h1>Remote Lab</h1>
          <p>{project?.name ? `${project.name} / Tool workspace` : "Multi-package tool workspace"}</p>
        </div>
        <div className="remote-lab-gateway-status"><span /> Gateway not configured</div>
      </header>

      <div className="remote-lab-scroll">
        <section className="remote-lab-context-strip" aria-label="Remote lab context">
          <div><span>Tool packages</span><strong>{TOOLBOXES.length} planned workspaces</strong></div>
          <div><span>Device adapters</span><strong>{DEVICE_TEMPLATES.length + draftAdapters.length} planned</strong></div>
          <div><span>Connected instruments</span><strong>0</strong></div>
        </section>

        <div className="remote-lab-content-grid">
          <div className="remote-lab-primary-column">
            <section className="remote-lab-panel remote-lab-toolboxes-panel">
              <div className="remote-lab-panel-header">
                <div><h2>Tool packages</h2><p>Select a lab domain to view its planned tool bindings.</p></div>
              </div>
              <div className="remote-lab-toolbox-grid">
                {TOOLBOXES.map((toolbox) => {
                  const Icon = toolbox.icon;
                  return (
                    <button
                      key={toolbox.id}
                      type="button"
                      className={`remote-lab-toolbox-card remote-lab-accent-${toolbox.accent} ${selectedToolbox.id === toolbox.id ? "remote-lab-toolbox-selected" : ""}`}
                      onClick={() => setSelectedToolboxId(toolbox.id)}
                      onDoubleClick={() => {
                        if (toolbox.id === "enzyme-engineering") setActiveWorkspace(toolbox.id);
                      }}
                    >
                      <span className="remote-lab-toolbox-icon"><Icon size={18} aria-hidden="true" /></span>
                      <span className="remote-lab-toolbox-copy"><strong>{toolbox.label}</strong><small>{toolbox.description}</small></span>
                      <span className="remote-lab-tool-count">{toolbox.tools.length} tools</span>
                    </button>
                  );
                })}
              </div>
            </section>

            <section className="remote-lab-panel remote-lab-tool-detail-panel">
              <div className="remote-lab-detail-head">
                <div className={`remote-lab-detail-icon remote-lab-accent-${selectedToolbox.accent}`}><SelectedIcon size={19} aria-hidden="true" /></div>
                <div><h2>{selectedToolbox.label}</h2><p>{selectedToolbox.description}</p></div>
                <span className="remote-lab-stage-status">Not connected</span>
              </div>
              <div className="remote-lab-tool-list">
                {selectedToolbox.tools.map(([name, toolId, device]) => (
                  <div className="remote-lab-tool-row" key={toolId}>
                    <span className="remote-lab-tool-row-icon"><SelectedIcon size={15} aria-hidden="true" /></span>
                    <div><strong>{name}</strong><code>{toolId}</code></div>
                    <span>{device}</span>
                    <span className="remote-lab-stage-status">Awaiting adapter</span>
                  </div>
                ))}
              </div>
            </section>

            <div className="remote-lab-bottom-grid">
              <section className="remote-lab-panel remote-lab-queue-panel">
                <div className="remote-lab-panel-header compact"><div><h2>Run queue</h2><p>Approved instrument operations will appear here.</p></div><span className="remote-lab-count-badge">0</span></div>
                <div className="remote-lab-empty-panel"><Clock3 size={18} aria-hidden="true" /><strong>No runs queued</strong><span>Connect a device gateway before scheduling operations.</span></div>
              </section>
              <section className="remote-lab-panel remote-lab-artifact-panel">
                <div className="remote-lab-panel-header compact"><div><h2>Artifacts</h2><p>Tool outputs are retained with their source run.</p></div><span className="remote-lab-count-badge">0</span></div>
                <div className="remote-lab-empty-panel"><FileChartColumn size={18} aria-hidden="true" /><strong>No artifacts yet</strong><span>Measurements and reports will appear after a connected run.</span></div>
              </section>
            </div>
          </div>

          <aside className="remote-lab-sidebar-column">
            <section className="remote-lab-panel remote-lab-equipment-panel">
              <div className="remote-lab-panel-header compact">
                <div><h2>Device adapters</h2><p>Shared resources across all tool packages.</p></div>
                <button type="button" className="remote-lab-secondary-btn icon-text-btn" onClick={() => setIsDeviceConnectionOpen(true)}><Cable size={14} aria-hidden="true" /> Connect device</button>
              </div>
              <div className="remote-lab-device-list">
                {DEVICE_TEMPLATES.map((device) => {
                  const Icon = device.icon;
                  return <div className="remote-lab-device-row" key={device.name}><span className="remote-lab-device-icon"><Icon size={15} aria-hidden="true" /></span><span className="remote-lab-device-copy"><strong>{device.name}</strong><small>{device.type}</small></span><span className="remote-lab-device-tools">{device.toolCount}</span></div>;
                })}
                {draftAdapters.map((device) => <div className="remote-lab-device-row remote-lab-draft-row" key={device.id}><span className="remote-lab-device-icon"><Cable size={15} aria-hidden="true" /></span><span className="remote-lab-device-copy"><strong>{device.name}</strong><small>{device.connectionType} / {device.endpoint}</small></span><span className="remote-lab-draft-badge">Draft</span></div>)}
              </div>
            </section>

            <section className="remote-lab-panel remote-lab-coverage-panel">
              <div className="remote-lab-panel-header compact"><div><h2>Tool coverage</h2><p>Shared capabilities required by the selected package.</p></div></div>
              <div className="remote-lab-coverage-list">
                {selectedToolbox.tools.map(([, toolId, device]) => <div key={toolId}><span>{device}</span><code>{toolId}</code></div>)}
              </div>
            </section>

            <section className="remote-lab-panel remote-lab-log-panel">
              <div className="remote-lab-panel-header compact"><div><h2>Activity log</h2><p>Gateway, tool, and run events are recorded here.</p></div></div>
              <div className="remote-lab-log-list"><div className="remote-lab-log-row"><time>--:--:--</time><span>No activity recorded.</span></div></div>
            </section>
          </aside>
        </div>
      </div>
      {isDeviceConnectionOpen && (
        <div className="remote-lab-connect-backdrop" role="dialog" aria-modal="true" aria-label="Connect a device">
          <form className="remote-lab-connect-window" onSubmit={addAdapter}>
            <div className="remote-lab-connect-header">
              <div><h2>Connect device</h2><p>Save a device gateway configuration for Remote Lab.</p></div>
              <button type="button" className="remote-lab-icon-btn" onClick={() => setIsDeviceConnectionOpen(false)} title="Close device connection" aria-label="Close device connection"><X size={16} aria-hidden="true" /></button>
            </div>
            <div className="remote-lab-connect-fields">
              <label><span>Device name</span><input value={deviceName} onChange={(event) => setDeviceName(event.target.value)} placeholder="e.g. Lab liquid handler" maxLength={80} autoFocus required /></label>
              <label><span>Connection type</span><select value={connectionType} onChange={(event) => setConnectionType(event.target.value)}><option>Lab gateway</option><option>REST adapter</option><option>Local control service</option><option>MCP server</option></select></label>
              <label className="remote-lab-connect-field-full"><span>Gateway endpoint</span><input value={gatewayEndpoint} onChange={(event) => setGatewayEndpoint(event.target.value)} placeholder="e.g. http://lab-gateway.local:8080" spellCheck="false" required /></label>
            </div>
            <div className="remote-lab-connect-note">The configuration is saved as a draft. No instrument command is sent until a device gateway is connected and an operation is approved.</div>
            <div className="remote-lab-connect-actions"><button type="button" className="remote-lab-secondary-btn" onClick={() => setIsDeviceConnectionOpen(false)}>Cancel</button><button type="submit" className="remote-lab-primary-btn icon-text-btn"><Cable size={14} aria-hidden="true" /> Save connection</button></div>
          </form>
        </div>
      )}
    </main>
  );
}
