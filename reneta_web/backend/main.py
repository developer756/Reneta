"""FastAPI backend for Reneta."""
import asyncio
import importlib.util
import json
import logging
import os
import queue
import re
import shutil
import sys
import threading
import traceback
import uuid
import time
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncGenerator
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from llm_providers import (
    DEFAULT_LLM_PROVIDER,
    default_model_for_provider,
    infer_llm_provider_from_model,
    normalize_llm_provider,
    normalize_model_name,
)
from mcp_registry import discover_mcp_servers
from session import SessionManager
from streaming import StreamingCallback
from metabolomics_tools import generate_scmeta_mcp, list_metabolomics_tools
from tool2mcp import (
    build_docker_image,
    convert_mcptool,
    generate_environment_yaml,
    generate_requirements_with_pipreqs,
)

STRATA_LOG_PREFIX = "[STRATA-BIO]"


class _PrefixedStream:
    def __init__(self, wrapped: Any, prefix: str):
        self._wrapped = wrapped
        self._prefix = prefix
        self._at_line_start = True

    def write(self, data: str) -> int:
        if not data:
            return 0
        chunks: list[str] = []
        for part in data.splitlines(keepends=True):
            if self._at_line_start and part and not part.startswith(f"{self._prefix} "):
                chunks.append(f"{self._prefix} ")
            chunks.append(part)
            self._at_line_start = part.endswith("\n")
        if data and not data.endswith("\n"):
            self._at_line_start = False
        payload = "".join(chunks)
        self._wrapped.write(payload)
        return len(data)

    def flush(self) -> None:
        self._wrapped.flush()

    def isatty(self) -> bool:
        return bool(getattr(self._wrapped, "isatty", lambda: False)())

    def __getattr__(self, name: str) -> Any:
        return getattr(self._wrapped, name)


if not isinstance(sys.stdout, _PrefixedStream):
    sys.stdout = _PrefixedStream(sys.stdout, STRATA_LOG_PREFIX)
if not isinstance(sys.stderr, _PrefixedStream):
    sys.stderr = _PrefixedStream(sys.stderr, STRATA_LOG_PREFIX)


class _StrataPrefixFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        rendered = super().format(record)
        if rendered.startswith(f"{STRATA_LOG_PREFIX} "):
            return rendered
        return f"{STRATA_LOG_PREFIX} {rendered}"


def _configure_logging_prefix() -> None:
    formatter = _StrataPrefixFormatter("%(message)s")
    for logger_name in ("", "uvicorn", "uvicorn.error", "uvicorn.access", "fastapi"):
        logger = logging.getLogger(logger_name)
        for handler in logger.handlers:
            handler.setFormatter(formatter)


_configure_logging_prefix()

# ── 全局 session 管理器（启动时初始化一次）────────────────────────
session_manager = SessionManager()
ESM2_SERVER_PATH = (
    Path(__file__).resolve().parent
    / "data"
    / "mcp_generated"
    / "mcp_esm2_sequence_scoring"
    / "app"
    / "esm2_sequence_scoring_server.py"
)
_esm2_module: Any | None = None
_esm2_module_lock = threading.Lock()


def _get_esm2_scoring_module() -> Any:
    global _esm2_module
    with _esm2_module_lock:
        if _esm2_module is not None:
            return _esm2_module
        if not ESM2_SERVER_PATH.is_file():
            raise RuntimeError("The ESM-2 MCP server file is not available")
        spec = importlib.util.spec_from_file_location("reneta_esm2_scoring", ESM2_SERVER_PATH)
        if spec is None or spec.loader is None:
            raise RuntimeError("Unable to load the ESM-2 MCP server")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _esm2_module = module
        return module


def _score_esm2_variant_positions(scorer: Any, candidates: list["EnzymeCandidateScoreInput"]) -> tuple[list[dict[str, Any]], list[int]]:
    """Score only positions that differ across a candidate library for responsive interactive ranking."""
    sequences = [scorer._normalize_sequence(candidate.sequence) for candidate in candidates]
    if len({len(sequence) for sequence in sequences}) != 1:
        raise ValueError("All candidates must have the same sequence length for variant-site ranking")
    variable_positions = [
        index + 1
        for index, residues in enumerate(zip(*sequences))
        if len(set(residues)) > 1
    ]
    if not variable_positions:
        variable_positions = [1]

    tokenizer, model, device = scorer._model_runtime()
    torch = scorer.torch
    scored: list[dict[str, Any]] = []
    for candidate, sequence in zip(candidates, sequences):
        encoded = tokenizer(sequence, return_tensors="pt")
        input_ids = encoded["input_ids"].to(device)
        attention_mask = encoded.get("attention_mask")
        if attention_mask is not None:
            attention_mask = attention_mask.to(device)
        log_probability_sum = 0.0
        for start in range(0, len(variable_positions), 24):
            positions = variable_positions[start:start + 24]
            position_tensor = torch.tensor(positions, device=device)
            masked_ids = input_ids.repeat(len(positions), 1)
            row_indices = torch.arange(len(positions), device=device)
            masked_ids[row_indices, position_tensor] = tokenizer.mask_token_id
            batch_mask = attention_mask.repeat(len(positions), 1) if attention_mask is not None else None
            with torch.inference_mode():
                logits = model(input_ids=masked_ids, attention_mask=batch_mask).logits
                selected_logits = logits[row_indices, position_tensor]
                selected_log_probabilities = torch.log_softmax(selected_logits, dim=-1)
                residue_token_ids = input_ids[0, position_tensor]
                log_probability_sum += float(
                    selected_log_probabilities.gather(1, residue_token_ids.unsqueeze(1)).sum().item()
                )
        scored.append({
            "id": candidate.id,
            "name": candidate.name,
            "sequence": candidate.sequence,
            "esm2_score": round(log_probability_sum / len(variable_positions), 5),
            "model": scorer.MODEL_ID,
            "device": str(device),
        })
    return scored, variable_positions


def _artifact_root_dir(session_id: str, root: str) -> Path:
    if root == "session":
        return session_manager.get_session_workspace(session_id)
    if root == "report":
        return session_manager.get_session_workspace(session_id) / "reports"
    raise HTTPException(status_code=400, detail=f"Unsupported artifact root: {root}")


def _resolve_artifact_file(session_id: str, root: str, relative_path: str) -> Path:
    root_dir = _artifact_root_dir(session_id, root)
    candidate = (root_dir / relative_path).resolve()
    if not str(candidate).startswith(str(root_dir)):
        raise HTTPException(status_code=400, detail="Invalid artifact path")
    if not candidate.exists() or not candidate.is_file():
        raise HTTPException(status_code=404, detail="Artifact not found")
    return candidate

@asynccontextmanager
async def lifespan(_: FastAPI):
    print("Reneta backend starting...")
    rscript_path = shutil.which("Rscript")
    if rscript_path:
        print(f"Rscript available at {rscript_path}")
    else:
        print("Rscript not found on PATH")
    yield
    session_manager.cleanup_all()

app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=(
        r"https://reneta-frontend-[a-z0-9-]+\.run\.app|"
        r"https://molstar\.org|"
        r"http://localhost:\d+|"
        r"http://127\.0\.0\.1:\d+"
    ),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── 数据模型 ─────────────────────────────────────────────────────
class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None  # None = 新建 session

class CreateSessionRequest(BaseModel):
    llm_provider: str = DEFAULT_LLM_PROVIDER
    project_id: str = "default"
    agent_profile: str = "general"
    workspace_scope: str = "chatbox"

class NewSessionResponse(BaseModel):
    session_id: str


class SessionListResponse(BaseModel):
    sessions: list[dict[str, Any]]


class ProjectListResponse(BaseModel):
    projects: list[dict[str, Any]]


class CreateProjectRequest(BaseModel):
    name: str


class ProjectMcpDispatchRequest(BaseModel):
    selected_mcp_servers: list[str] = []


class EnzymeCandidateScoreInput(BaseModel):
    id: str
    name: str
    sequence: str


class EnzymeCandidateScoreRequest(BaseModel):
    session_id: str
    candidates: list[EnzymeCandidateScoreInput]


class EnzymeVectorFetchRequest(BaseModel):
    session_id: str
    accession: str


class EnzymeStructureRequest(BaseModel):
    session_id: str
    accession: str


class EnzymeStructurePredictionRequest(BaseModel):
    session_id: str
    candidate_id: str
    candidate_name: str = "Candidate protein"
    sequence: str


def _normalize_esmfold_pdb_confidence(pdb_text: str) -> tuple[str, float | None]:
    """Normalize ESMFold's 0-1 B-factor confidence to MolStar's 0-100 pLDDT scale."""
    atom_lines = [line for line in pdb_text.splitlines() if line.startswith(("ATOM  ", "HETATM"))]
    values: list[float] = []
    for line in atom_lines:
        try:
            values.append(float(line[60:66].strip()))
        except (ValueError, IndexError):
            continue
    if not values:
        return pdb_text, None

    scale = 100.0 if max(values) <= 1.5 else 1.0
    normalized_values = [value * scale for value in values]
    normalized_lines: list[str] = []
    atom_index = 0
    for line in pdb_text.splitlines():
        if line.startswith(("ATOM  ", "HETATM")):
            confidence = normalized_values[atom_index]
            atom_index += 1
            line = f"{line[:60]}{confidence:6.2f}{line[66:]}"
        normalized_lines.append(line)
    mean_confidence = sum(normalized_values) / len(normalized_values)
    return "\n".join(normalized_lines) + ("\n" if pdb_text.endswith("\n") else ""), round(mean_confidence, 2)

class RuntimeConfigRequest(BaseModel):
    llm_provider: str | None = None
    model_name: str
    api_key: str | None = None

class RuntimeConfigResponse(BaseModel):
    ok: bool
    llm_provider: str
    model_name: str
    using_custom_api_key: bool

class UploadResponse(BaseModel):
    files: list[dict[str, str]]
    uploaded_count: int


class ProjectFileListResponse(BaseModel):
    files: list[dict[str, Any]]


class ProjectFileSelectionRequest(BaseModel):
    relative_paths: list[str]

class MetabolomicsToolListResponse(BaseModel):
    tools: list[dict[str, Any]]


class McpServerListResponse(BaseModel):
    servers: list[dict[str, Any]]
    catalog_server_count: int | None = None


class ConverterGenerateResponse(BaseModel):
    ok: bool
    tool_name: str
    llm_provider: str
    run_help_command: bool
    server_path: str
    files: dict[str, str]
    warnings: list[str] = []

# ── 接口 ─────────────────────────────────────────────────────────
@app.post("/session/new", response_model=NewSessionResponse)
async def new_session(payload: CreateSessionRequest | None = None):
    """创建新的 session，返回 session_id"""
    try:
        sid = session_manager.create_session(
            llm_provider=normalize_llm_provider(payload.llm_provider if payload else DEFAULT_LLM_PROVIDER),
            project_id=payload.project_id if payload else "default",
            agent_profile=payload.agent_profile if payload else "general",
            workspace_scope=payload.workspace_scope if payload else "chatbox",
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return NewSessionResponse(session_id=sid)


@app.get("/projects", response_model=ProjectListResponse)
async def list_projects():
    return ProjectListResponse(projects=session_manager.list_projects())


@app.get("/projects/{project_id}/files", response_model=ProjectFileListResponse)
async def list_project_files(project_id: str):
    try:
        return ProjectFileListResponse(files=session_manager.list_project_files(project_id))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/projects/{project_id}/upload", response_model=UploadResponse)
async def upload_file_to_project(
    project_id: str,
    file: UploadFile | None = File(default=None),
    files: list[UploadFile] | None = File(default=None),
):
    incoming_files = list(files or [])
    if file is not None:
        incoming_files.append(file)
    if not incoming_files:
        raise HTTPException(status_code=400, detail="No file is provided")
    try:
        raw_data_dir = session_manager.get_project_raw_data_dir_by_id(project_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    uploaded_items: list[dict[str, str]] = []
    for upload in incoming_files:
        if not upload.filename:
            raise HTTPException(status_code=400, detail="Filename is empty")
        safe_name = Path(upload.filename).name
        save_path = raw_data_dir / f"{uuid.uuid4()}_{safe_name}"
        with open(save_path, "wb") as output_file:
            shutil.copyfileobj(upload.file, output_file, length=1024 * 1024)
        data_root = (Path(__file__).resolve().parent / "data").resolve()
        uploaded_items.append({
            "filename": safe_name,
            "relative_path": str(save_path.relative_to(data_root)),
        })
    return UploadResponse(files=uploaded_items, uploaded_count=len(uploaded_items))


@app.post("/projects")
async def create_project(payload: CreateProjectRequest):
    try:
        return session_manager.create_project(payload.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/projects/{project_id}/mcp-dispatch")
async def set_project_mcp_dispatch(project_id: str, payload: ProjectMcpDispatchRequest):
    try:
        selected = session_manager.set_project_mcp_servers(project_id, payload.selected_mcp_servers)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True, "project_id": project_id, "selected_mcp_servers": selected}


@app.post("/enzyme-engineering/score-candidates")
def score_enzyme_candidates(payload: EnzymeCandidateScoreRequest):
    """Rank an existing candidate library with the ESM-2 server selected in Tool Studio."""
    if not session_manager.has_session(payload.session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    session = session_manager.get_history(payload.session_id)
    if session.get("workspace_scope") != "enzyme-engineering":
        raise HTTPException(status_code=400, detail="ESM-2 candidate ranking is only available for Enzyme Engineering sessions")
    if "mcp_esm2_sequence_scoring" not in session.get("selected_mcp_servers", []):
        raise HTTPException(status_code=400, detail="Select ESM-2 Sequence Scoring in Available Tool Studio before ranking candidates")
    if not payload.candidates:
        raise HTTPException(status_code=400, detail="No candidate sequences were supplied")
    if len(payload.candidates) > 40:
        raise HTTPException(status_code=400, detail="A maximum of 40 candidates can be ranked in one request")

    try:
        scorer = _get_esm2_scoring_module()
        scored, variable_positions = _score_esm2_variant_positions(scorer, payload.candidates)
    except (RuntimeError, ValueError, OSError) as exc:
        raise HTTPException(status_code=500, detail=f"ESM-2 scoring failed: {exc}") from exc

    ranked = sorted(scored, key=lambda item: item["esm2_score"], reverse=True)
    shortlist_size = min(3, len(ranked))
    for index, item in enumerate(ranked, start=1):
        item["rank"] = index
        item["status"] = "shortlisted" if index <= shortlist_size else "ranked"
        item["rationale"] = "Ranked by ESM-2 masked-language-model sequence plausibility."
    return {
        "rankings": ranked,
        "shortlist_size": shortlist_size,
        "scored_positions": variable_positions,
        "limitations": "Scores are ESM-2 plausibility at positions varying across this candidate set only; they do not establish enzyme activity, thermostability, or expression.",
    }


@app.post("/enzyme-engineering/fetch-vector")
def fetch_enzyme_vector(payload: EnzymeVectorFetchRequest):
    """Fetch a public nucleotide record from NCBI as GenBank text for vector review."""
    if not session_manager.has_session(payload.session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    session = session_manager.get_history(payload.session_id)
    if session.get("workspace_scope") != "enzyme-engineering":
        raise HTTPException(status_code=400, detail="Vector retrieval is only available for Enzyme Engineering sessions")

    accession = payload.accession.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,64}", accession):
        raise HTTPException(status_code=400, detail="Enter a valid NCBI nucleotide accession, for example NC_001416.1")

    query = urlencode({"db": "nuccore", "id": accession, "rettype": "gbwithparts", "retmode": "text"})
    request = Request(
        f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?{query}",
        headers={"User-Agent": "Reneta-RemoteLab/1.0 (vector-review)"},
    )
    try:
        with urlopen(request, timeout=20) as response:
            genbank = response.read().decode("utf-8", errors="replace").strip()
    except HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"NCBI returned HTTP {exc.code} while retrieving {accession}") from exc
    except URLError as exc:
        raise HTTPException(status_code=502, detail="Unable to reach NCBI GenBank") from exc

    if not genbank.startswith("LOCUS"):
        raise HTTPException(status_code=404, detail=f"NCBI did not return a GenBank record for {accession}")
    locus = next((line.split()[1] for line in genbank.splitlines() if line.startswith("LOCUS")), accession)
    return {"accession": accession, "locus": locus, "genbank": genbank, "source": "NCBI GenBank"}


@app.post("/enzyme-engineering/fetch-structure")
def fetch_enzyme_structure(payload: EnzymeStructureRequest):
    """Resolve a UniProt accession through the AlphaFold DB prediction API."""
    if not session_manager.has_session(payload.session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    session = session_manager.get_history(payload.session_id)
    if session.get("workspace_scope") != "enzyme-engineering":
        raise HTTPException(status_code=400, detail="Structure retrieval is only available for Enzyme Engineering sessions")

    accession = payload.accession.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,63}", accession):
        raise HTTPException(status_code=400, detail="Enter a valid UniProt accession, for example G9BY57")

    request = Request(
        f"https://alphafold.ebi.ac.uk/api/prediction/{accession}",
        headers={"User-Agent": "Reneta-RemoteLab/1.0 (AlphaFold structure lookup)"},
    )
    try:
        with urlopen(request, timeout=20) as response:
            payload_data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 404:
            raise HTTPException(status_code=404, detail=f"AlphaFold DB has no prediction for {accession}") from exc
        raise HTTPException(status_code=502, detail=f"AlphaFold DB returned HTTP {exc.code}") from exc
    except (URLError, TimeoutError) as exc:
        raise HTTPException(status_code=502, detail="Unable to reach AlphaFold DB") from exc
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="AlphaFold DB returned an invalid response") from exc

    records = payload_data if isinstance(payload_data, list) else [payload_data]
    record = next((item for item in records if isinstance(item, dict) and item.get("pdbUrl")), None)
    if record is None:
        raise HTTPException(status_code=404, detail=f"AlphaFold DB has no usable structure for {accession}")

    resolved_accession = str(record.get("uniprotAccession") or accession)
    return {
        "accession": resolved_accession,
        "entry_url": f"https://alphafold.ebi.ac.uk/entry/{resolved_accession}",
        "model_id": record.get("modelEntityId"),
        "pdb_url": record.get("pdbUrl"),
        "cif_url": record.get("cifUrl"),
        "pae_image_url": record.get("paeImageUrl"),
        "global_metric_value": record.get("globalMetricValue"),
        "fraction_plddt_very_high": record.get("fractionPlddtVeryHigh"),
        "sequence_length": len(str(record.get("sequence") or "")) or None,
        "source": "AlphaFold DB",
    }


@app.post("/enzyme-engineering/predict-structure")
def predict_enzyme_structure(payload: EnzymeStructurePredictionRequest):
    """Predict a structure for an arbitrary candidate sequence with ESMFold."""
    if not session_manager.has_session(payload.session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    session = session_manager.get_history(payload.session_id)
    if session.get("workspace_scope") != "enzyme-engineering":
        raise HTTPException(status_code=400, detail="Structure prediction is only available for Enzyme Engineering sessions")

    sequence = re.sub(r"\s+", "", payload.sequence or "").upper()
    if len(sequence) < 20 or len(sequence) > 2000 or not re.fullmatch(r"[ACDEFGHIKLMNPQRSTVWY]+", sequence):
        raise HTTPException(status_code=400, detail="Candidate sequence must contain 20-2000 standard amino-acid residues")

    pdb_text = ""
    last_error: Exception | None = None
    for attempt in range(3):
        request = Request(
            "https://api.esmatlas.com/foldSequence/v1/pdb/",
            data=sequence.encode("ascii"),
            headers={
                "Content-Type": "text/plain",
                "User-Agent": "Reneta-RemoteLab/1.0 (candidate structure prediction)",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=180) as response:
                pdb_text = response.read().decode("utf-8", errors="replace")
            if "ATOM" in pdb_text:
                break
            last_error = RuntimeError("ESMFold returned no atomic coordinates")
        except HTTPError as exc:
            last_error = exc
            if exc.code < 500 and exc.code != 429:
                break
        except (URLError, TimeoutError) as exc:
            last_error = exc
        if attempt < 2:
            time.sleep(2 * (attempt + 1))

    if "ATOM" not in pdb_text:
        if isinstance(last_error, HTTPError) and last_error.code >= 500:
            raise HTTPException(status_code=502, detail=f"ESMFold returned HTTP {last_error.code} after retries") from last_error
        if isinstance(last_error, (URLError, TimeoutError)):
            raise HTTPException(status_code=504, detail="Candidate structure prediction timed out after retries") from last_error
        raise HTTPException(status_code=502, detail="ESMFold returned no atomic coordinates after retries")

    pdb_text, mean_plddt = _normalize_esmfold_pdb_confidence(pdb_text)

    structure_dir = session_manager.get_session_workspace(payload.session_id) / "structures"
    structure_dir.mkdir(parents=True, exist_ok=True)
    safe_candidate_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", payload.candidate_id).strip("._-") or "candidate"
    structure_path = structure_dir / f"{safe_candidate_id}_esmfold.pdb"
    structure_path.write_text(pdb_text, encoding="utf-8")
    relative_path = structure_path.relative_to(session_manager.get_session_workspace(payload.session_id)).as_posix()

    return {
        "candidate_id": payload.candidate_id,
        "candidate_name": payload.candidate_name,
        "model_id": "ESMFold v1",
        "source": "ESMFold sequence prediction service",
        "sequence_length": len(sequence),
        "mean_plddt": mean_plddt,
        "confidence_scale": "pLDDT 0-100",
        "pdb_url": f"/session/{payload.session_id}/artifacts/download?root=session&path={quote(relative_path, safe='/')}",
        "relative_path": relative_path,
    }


@app.delete("/projects/{project_id}")
async def delete_project(project_id: str):
    try:
        moved_session_ids = session_manager.delete_project(project_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "moved_session_ids": moved_session_ids, "destination_project_id": "default"}


@app.get("/sessions", response_model=SessionListResponse)
async def list_sessions(workspace_scope: str | None = None):
    """Return persisted conversation summaries so the browser can restore its sidebar."""
    return SessionListResponse(sessions=session_manager.list_sessions(workspace_scope=workspace_scope))


@app.get("/session/{session_id}/history")
async def get_session_history(session_id: str):
    if not session_manager.has_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    return session_manager.get_history(session_id)


@app.post("/session/{session_id}/project-files")
async def attach_project_files_to_session(session_id: str, payload: ProjectFileSelectionRequest):
    if not session_manager.has_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        attached_paths = session_manager.attach_project_files(session_id, payload.relative_paths)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "attached_paths": attached_paths}

@app.post("/session/{session_id}/runtime-config", response_model=RuntimeConfigResponse)
async def set_runtime_config(session_id: str, payload: RuntimeConfigRequest):
    if not session_manager.has_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found")

    normalized_model = normalize_model_name(payload.model_name)
    normalized_provider = normalize_llm_provider(
        payload.llm_provider or infer_llm_provider_from_model(normalized_model)
    )
    session_manager.set_runtime_config(
        session_id,
        llm_provider=normalized_provider,
        model_name=normalized_model,
        api_key=payload.api_key,
    )
    return RuntimeConfigResponse(
        ok=True,
        llm_provider=normalized_provider,
        model_name=normalized_model,
        using_custom_api_key=bool((payload.api_key or "").strip()),
    )


@app.get("/")
async def root_status():
    return {
        "ok": True,
        "service": "Reneta backend",
        "docs": "/docs",
        "health": "/healthz",
    }


@app.get("/healthz")
async def healthz():
    return {"ok": True}

@app.post("/session/{session_id}/upload", response_model=UploadResponse)
async def upload_file_to_session(
    session_id: str,
    file: UploadFile | None = File(default=None),
    files: list[UploadFile] | None = File(default=None),
):
    """上传单个或多个文件并挂到 session，对话时将基于上传文件处理。"""
    if not session_manager.has_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found")

    incoming_files: list[UploadFile] = []
    if files:
        incoming_files.extend(files)
    if file is not None:
        incoming_files.append(file)
    if not incoming_files:
        raise HTTPException(status_code=400, detail="No file is provided")

    raw_data_dir = session_manager.get_project_raw_data_dir(session_id)

    uploaded_items: list[dict[str, str]] = []
    for upload in incoming_files:
        if not upload.filename:
            raise HTTPException(status_code=400, detail="Filename is empty")

        safe_name = Path(upload.filename).name
        stored_name = f"{uuid.uuid4()}_{safe_name}"
        save_path = raw_data_dir / stored_name
        with open(save_path, "wb") as f:
            shutil.copyfileobj(upload.file, f, length=1024 * 1024)

        data_root = (Path(__file__).resolve().parent / "data").resolve()
        relative_path = str(save_path.relative_to(data_root))
        session_manager.add_uploaded_file(session_id, relative_path)
        uploaded_items.append({
            "filename": safe_name,
            "relative_path": relative_path,
        })

    return UploadResponse(files=uploaded_items, uploaded_count=len(uploaded_items))

@app.get("/metabolomics/tools", response_model=MetabolomicsToolListResponse)
async def get_metabolomics_tools():
    return MetabolomicsToolListResponse(tools=list_metabolomics_tools())


@app.get("/mcp/servers", response_model=McpServerListResponse)
async def get_mcp_servers():
    servers = discover_mcp_servers()
    return McpServerListResponse(
        servers=servers,
        catalog_server_count=len(servers),
    )

@app.post("/metabolomics/scmeta/generate")
async def generate_scmeta():
    result = generate_scmeta_mcp()
    if not result.get("ok"):
        raise HTTPException(
            status_code=500,
            detail={
                "message": "Failed to generate scmeta MCP server",
                "stderr": result.get("stderr", ""),
                "stdout": result.get("stdout", ""),
            },
        )
    return result


@app.post("/mcp/converter/generate", response_model=ConverterGenerateResponse)
async def converter_generate(
    tool_name: str = Form(...),
    llm_provider: str = Form("deepseek"),
    manual_pdf: UploadFile | None = File(default=None),
):
    safe_tool_name = re.sub(r"[^a-zA-Z0-9_\-]", "", tool_name).strip()
    if not safe_tool_name:
        raise HTTPException(status_code=400, detail="Invalid tool name")

    output_root = Path("./data/mcp_generated").resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    server_path = output_root / f"mcp_{safe_tool_name}"
    app_path = server_path / "app"
    app_path.mkdir(parents=True, exist_ok=True)

    run_help_command = manual_pdf is None
    manual = "--help"

    if manual_pdf is not None:
        if not manual_pdf.filename:
            raise HTTPException(status_code=400, detail="manual_pdf filename is empty")
        allowed_exts = (".pdf", ".md", ".markdown", ".txt")
        lower_name = manual_pdf.filename.lower()
        if not lower_name.endswith(allowed_exts):
            raise HTTPException(
                status_code=400,
                detail="manual_pdf must be one of: .pdf, .md, .markdown, .txt",
            )
        manual_dir = Path("./data/uploads/converter_manuals").resolve()
        manual_dir.mkdir(parents=True, exist_ok=True)
        manual_path = manual_dir / f"{uuid.uuid4()}_{Path(manual_pdf.filename).name}"
        content = await manual_pdf.read()
        manual_path.write_bytes(content)
        manual = str(manual_path)

    try:
        normalized_provider = normalize_llm_provider(llm_provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    warnings: list[str] = []
    try:
        convert_mcptool(
            safe_tool_name,
            manual=manual,
            run_help_command=run_help_command,
            server_path=server_path,
            llm_provider=normalized_provider,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"convert_mcptool failed: {exc}",
        ) from exc

    req_path = server_path / "requirements.txt"
    try:
        req_path = generate_requirements_with_pipreqs(safe_tool_name, server_path)
    except Exception as exc:
        warnings.append(f"generate requirements.txt failed: {exc}")

    env_path = generate_environment_yaml(safe_tool_name, server_path)
    try:
        build_status = build_docker_image(safe_tool_name, server_path, output_root, is_pipeline=False)
        if not build_status:
            warnings.append("build_docker_image returned failed status")
    except Exception as exc:
        warnings.append(f"build_docker_image failed: {exc}")

    return ConverterGenerateResponse(
        ok=True,
        tool_name=safe_tool_name,
        llm_provider=normalized_provider,
        run_help_command=run_help_command,
        server_path=str(server_path),
        files={
            "server": str(app_path / f"{safe_tool_name}_server.py"),
            "requirements": str(req_path),
            "environment": str(env_path),
            "dockerfile": str(server_path / "Dockerfile"),
            "docker_compose": str(server_path / "docker-compose.yml"),
        },
        warnings=warnings,
    )

@app.get("/chat/stream")
async def chat_stream(
    message: str,
    session_id: str,
    selected_mcp_servers: str = "",
    llm_provider: str | None = None,
    model_name: str | None = None,
):
    """
    主接口：接收用户消息，返回 SSE 流
    
    SSE 事件格式：
      data: {"type": "thinking", "content": "..."}
      data: {"type": "code", "lang": "python", "content": "..."}
      data: {"type": "tool_use", "tool": "admet_prediction", "content": "..."}
      data: {"type": "result", "content": "..."}
      data: {"type": "error", "content": "..."}
      data: {"type": "done"}
    """
    if not session_manager.has_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    if llm_provider is not None or model_name is not None:
        resolved_model_name = model_name or default_model_for_provider(llm_provider or DEFAULT_LLM_PROVIDER)
        try:
            session_manager.set_runtime_config(
                session_id,
                llm_provider=llm_provider,
                model_name=resolved_model_name,
                api_key=None,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    selected_servers = [x.strip() for x in selected_mcp_servers.split(",") if x.strip()]
    session_manager.set_selected_mcp_servers(session_id, selected_servers)

    return StreamingResponse(
        _stream_agent_response(message, session_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # 关闭 nginx 缓冲
        },
    )

@app.delete("/session/{session_id}")
async def delete_session(session_id: str):
    session_manager.delete_session(session_id)
    return {"ok": True}

@app.post("/session/{session_id}/stop")
async def stop_session_run(session_id: str):
    if not session_manager.has_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    session_manager.request_stop(session_id)
    return {"ok": True}


@app.get("/session/{session_id}/artifacts/download")
async def download_session_artifact(session_id: str, root: str, path: str):
    if not session_manager.has_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    artifact_path = _resolve_artifact_file(session_id, root, path)
    media_type = "chemical/x-pdb" if artifact_path.suffix.lower() == ".pdb" else None
    return FileResponse(path=artifact_path, filename=artifact_path.name, media_type=media_type)

# ── 核心：同步 agent 转异步 SSE ───────────────────────────────────
def _create_run_log_file(session_id: str) -> tuple[Path, Any]:
    log_dir = session_manager.get_session_workspace(session_id) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    log_path = log_dir / f"run_{ts}.log"
    return log_path, open(log_path, "a", encoding="utf-8")


def _append_run_log(log_file: Any, record_type: str, payload: dict):
    row = {
        "prefix": STRATA_LOG_PREFIX,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "type": record_type,
        "payload": payload,
    }
    log_file.write(json.dumps(row, ensure_ascii=False) + "\n")
    log_file.flush()


def _append_run_log_if_open(log_file: Any, record_type: str, payload: dict) -> None:
    """The client may disconnect while the background worker is still running."""
    try:
        _append_run_log(log_file, record_type, payload)
    except (OSError, ValueError):
        pass


async def _stream_agent_response(
    message: str, session_id: str
) -> AsyncGenerator[str, None]:
    """
    关键流程：
    1. 从 session 取出 agent 实例
    2. 创建一个线程安全的 Queue
    3. 在子线程中运行 agent（优先走 stream_events）
       并把中间步骤放进 Queue
    4. 主线程（asyncio event loop）从 Queue 取数据 yield 给客户端
    """
    usage = session_manager.begin_run(session_id, message)
    if usage is None:
        error_event = {"type": "error", "content": "This session already has a run in progress."}
        yield f"data: {json.dumps(error_event, ensure_ascii=False)}\n\n"
        yield "data: {\"type\": \"done\"}\n\n"
        return

    loop = asyncio.get_event_loop()
    event_queue: queue.Queue = queue.Queue()
    callback = StreamingCallback(event_queue)
    log_path, log_file = _create_run_log_file(session_id)
    _append_run_log(log_file, "run_start", {"session_id": session_id, "message": message})

    init_event = {
        "type": "thinking",
        "content": "Preparing Reneta runtime and selected tools...",
    }
    _append_run_log(log_file, "event", init_event)
    yield f"data: {json.dumps(init_event, ensure_ascii=False)}\n\n"
    yield f"data: {json.dumps({'type': 'usage', 'usage': usage}, ensure_ascii=False)}\n\n"

    agent_future = loop.run_in_executor(None, lambda: session_manager.get_agent(session_id))
    last_init_notice = time.monotonic()
    while not agent_future.done():
        if session_manager.is_stop_requested(session_id):
            error_event = {"type": "error", "content": "Run cancelled by user."}
            session_manager.record_event(session_id, error_event)
            session_manager.finish_run(session_id)
            yield f"data: {json.dumps(error_event, ensure_ascii=False)}\n\n"
            yield "data: {\"type\": \"done\"}\n\n"
            log_file.close()
            return
        now = time.monotonic()
        if now - last_init_notice >= 15:
            progress_event = {
                "type": "thinking",
                "content": "Still preparing the runtime. Large tool environments can take a little longer on cold start.",
            }
            _append_run_log(log_file, "event", progress_event)
            yield f"data: {json.dumps(progress_event, ensure_ascii=False)}\n\n"
            last_init_notice = now
        else:
            yield "data: {\"type\": \"heartbeat\"}\n\n"
        await asyncio.sleep(1)

    try:
        agent = await agent_future
    except Exception as exc:
        payload = {"type": "error", "content": str(exc)}
        session_manager.record_event(session_id, payload)
        session_manager.finish_run(session_id)
        _append_run_log(log_file, "agent_init_error", payload)
        yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
        yield "data: {\"type\": \"done\"}\n\n"
        log_file.close()
        return

    ready_event = {
        "type": "thinking",
        "content": "Runtime is ready. Starting the analysis now.",
    }
    _append_run_log(log_file, "event", ready_event)
    yield f"data: {json.dumps(ready_event, ensure_ascii=False)}\n\n"

    def run_agent():
        """在独立线程运行，防止阻塞 event loop"""
        try:
            if hasattr(agent, "clear_cancel_request"):
                agent.clear_cancel_request()
            if hasattr(agent, "stream_events"):
                for event in agent.stream_events(message):
                    if session_manager.is_stop_requested(session_id):
                        if hasattr(agent, "request_cancel"):
                            agent.request_cancel()
                        event = {"type": "error", "content": "Run cancelled by user."}
                        usage_update = session_manager.record_event(session_id, event)
                        event_queue.put(event)
                        if usage_update:
                            event_queue.put({"type": "usage", "usage": usage_update})
                        break
                    if event.get("type") == "usage" and event.get("usage_source") == "provider":
                        usage_update = session_manager.record_provider_usage(session_id, event.get("usage") or {})
                        event_queue.put({"type": "usage", "usage": usage_update})
                        continue
                    usage_update = session_manager.record_event(session_id, event)
                    event_queue.put(event)
                    if usage_update:
                        event_queue.put({"type": "usage", "usage": usage_update})
            else:
                # 兼容旧实现：通过 stdout 拦截转事件
                callback.attach(agent)
                agent.go(message)
            event_queue.put({"type": "done"})
        except Exception:
            _append_run_log_if_open(
                log_file,
                "agent_exception",
                {"traceback": traceback.format_exc()},
            )
            error_event = {
                "type": "error",
                "content": traceback.format_exc()
            }
            usage_update = session_manager.record_event(session_id, error_event)
            event_queue.put(error_event)
            if usage_update:
                event_queue.put({"type": "usage", "usage": usage_update})
            event_queue.put({"type": "done"})
        finally:
            if not hasattr(agent, "stream_events"):
                callback.detach(agent)
            session_manager.finish_run(session_id)

    # 在线程运行 agent（不阻塞 asyncio）
    thread = threading.Thread(target=run_agent, daemon=True)
    thread.start()

    # 持续从 Queue 取事件并 yield
    last_visible_status = time.monotonic()
    try:
        while True:
            if session_manager.is_stop_requested(session_id):
                error_event = {"type": "error", "content": "Run cancelled by user."}
                yield f"data: {json.dumps(error_event, ensure_ascii=False)}\n\n"
                yield "data: {\"type\": \"done\"}\n\n"
                break
            try:
                # 非阻塞轮询，让出控制权给 event loop
                event = await loop.run_in_executor(
                    None, lambda: event_queue.get(timeout=0.1)
                )
            except queue.Empty:
                now = time.monotonic()
                if now - last_visible_status >= 20:
                    status_event = {
                        "type": "thinking",
                        "content": "Analysis is still running. Waiting for the next tool output...",
                    }
                    last_visible_status = now
                    _append_run_log(log_file, "event", status_event)
                    yield f"data: {json.dumps(status_event, ensure_ascii=False)}\n\n"
                else:
                    # 心跳，防止连接超时
                    yield "data: {\"type\": \"heartbeat\"}\n\n"
                continue

            _append_run_log(log_file, "event", event)
            if event.get("type") != "heartbeat":
                last_visible_status = time.monotonic()
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

            if event.get("type") == "done":
                break
    finally:
        _append_run_log(log_file, "run_end", {"log_path": str(log_path)})
        log_file.close()
