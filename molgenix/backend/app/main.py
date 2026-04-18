from pathlib import Path
import re
from typing import Any, Dict, List

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import logging
from pydantic import BaseModel, Field

from app.config import settings
from app.database import get_db, init_db, engine
from sqlalchemy.orm import Session
from app.routers import targets_router, molecules_router, admet_router, docking_router, optimization_router, reports_router
from app.services.admet_service import ADMETService
from app.services.docking_service import DockingService
from app.services.molecule_service import MoleculeGenerationService
from app.services.optimization_service import OptimizationService
from app.services.report_service import ReportService
from app.services.target_service import TargetEnrichmentService

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


OPENAPI_TAGS = [
    {"name": "targets", "description": "Target discovery and enrichment endpoints."},
    {"name": "molecules", "description": "Molecule generation and retrieval endpoints."},
    {"name": "admet", "description": "ADMET prediction and traffic-light classification endpoints."},
    {"name": "docking", "description": "Docking execution and ranked docking result endpoints."},
    {"name": "optimization", "description": "Lead optimization endpoints for rescoring improved variants."},
    {"name": "reports", "description": "PDF report generation and download endpoints."},
    {"name": "pipeline", "description": "End-to-end orchestration endpoints for the full MolGenix workflow."},
    {"name": "system", "description": "Health and root metadata endpoints."},
]


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan context manager for startup and shutdown events."""
    logger.info("🧬 MolGenix Backend Starting Up...")
    logger.info(f"Database: {settings.DATABASE_URL}")
    logger.info(f"Gemini API configured: {bool(settings.GEMINI_API_KEY)}")
    
    # Initialize database tables
    try:
        init_db()
        logger.info("✅ Database tables initialized")
    except Exception as e:
        logger.error(f"⚠️  Database initialization warning: {e}")
    
    yield
    logger.info("🧬 MolGenix Backend Shutting Down...")


# Initialize FastAPI app
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="AI-Powered Drug Discovery Backend",
    lifespan=lifespan,
    openapi_tags=OPENAPI_TAGS,
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(targets_router)
app.include_router(molecules_router)
app.include_router(admet_router)
app.include_router(docking_router)
app.include_router(optimization_router)
app.include_router(reports_router)


class PipelineRunRequest(BaseModel):
    """Request schema for the full end-to-end discovery pipeline."""

    query: str = Field(..., min_length=1, description="Natural-language target discovery query")
    seed_smiles: str = Field(..., min_length=1, description="Seed molecule SMILES for variant generation")
    n_molecules: int = Field(10, ge=1, le=1000, description="Number of molecules to generate")


TARGET_PDB_HINTS = {
    "bace1": ["2qmg.pdb"],
    "beta-secretase": ["2qmg.pdb"],
    "egfr": ["1iep.pdb"],
    "epidermal growth factor receptor": ["1iep.pdb"],
    "hiv": ["1hvr.pdb"],
    "hiv-1 protease": ["1hvr.pdb"],
    "protease": ["1hvr.pdb"],
    "cox-2": ["1cx2.pdb"],
    "cyclooxygenase": ["1cx2.pdb"],
    "ptgs2": ["1cx2.pdb"],
}


def _normalize_target_text(*parts: str | None) -> str:
    text = " ".join(part for part in parts if part).strip().lower()
    return re.sub(r"[^a-z0-9\-\s]+", " ", text)


def _find_default_pdb_filename(target: Any | None = None, query: str | None = None) -> str | None:
    pdb_dir = Path(settings.PDB_STORAGE_PATH)
    pdb_files = sorted(pdb_dir.glob("*.pdb"))
    if not pdb_files:
        logger.warning("No receptor PDB files found in %s; pipeline will use mock docking scores", pdb_dir)
        return None

    available_by_lower = {path.name.lower(): path.name for path in pdb_files}
    target_text = _normalize_target_text(
        getattr(target, "name", None) if target is not None else None,
        getattr(target, "uniprot_id", None) if target is not None else None,
        query,
    )

    for hint, candidates in TARGET_PDB_HINTS.items():
        if hint in target_text:
            for candidate in candidates:
                if candidate.lower() in available_by_lower:
                    selected = available_by_lower[candidate.lower()]
                    logger.info("Selected receptor %s for target text '%s' using hint '%s'", selected, target_text, hint)
                    return selected

    selected = pdb_files[0].name
    logger.warning(
        "No target-specific receptor mapping found for '%s'; defaulting to %s",
        target_text or "unknown target",
        selected,
    )
    return selected


def _admet_green_count(admet_scores: Dict[str, Any]) -> int:
    return sum(
        [
            admet_scores.get("bbbp_traffic") == "green",
            admet_scores.get("hepatotoxicity_traffic") == "green",
            not admet_scores.get("herg_risk", False),
            admet_scores.get("bioavailability_traffic") == "green",
            admet_scores.get("solubility_traffic") == "green",
            admet_scores.get("clearance_traffic") == "green",
            admet_scores.get("cyp3a4_traffic") == "green",
        ]
    )


def _combined_score(sas_score: float | None, lipinski_pass: bool, admet_scores: Dict[str, Any]) -> float:
    safe_sas = sas_score if sas_score is not None else 10.0
    return round(
        (1 - safe_sas / 10.0) * 0.4
        + float(lipinski_pass) * 0.3
        + (_admet_green_count(admet_scores) / 7.0) * 0.3,
        4,
    )


def _serialize_target(target: Any) -> Dict[str, Any]:
    return {
        "id": str(target.id),
        "name": target.name,
        "uniprot_id": target.uniprot_id,
        "druggability_score": target.druggability_score,
        "chembl_id": getattr(target, "chembl_id", None),
        "disease": getattr(target, "disease", None),
        "known_inhibitors": getattr(target, "known_inhibitors", None),
        "structure_count": getattr(target, "structure_count", None),
        "pdb_id": getattr(target, "pdb_id", None),
        "gemini_source": getattr(target, "gemini_source", None),
        "druggability_breakdown": getattr(target, "druggability_breakdown", None),
        "created_at": target.created_at.isoformat(),
    }


def _serialize_molecule(molecule: Any, admet_scores: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(molecule.id),
        "target_id": str(molecule.target_id),
        "smiles": molecule.smiles,
        "lipinski_pass": molecule.lipinski_pass,
        "sas_score": molecule.sas_score,
        "admet_scores": admet_scores,
        "docking_score": molecule.docking_score,
        "is_optimized": molecule.is_optimized,
        "created_at": molecule.created_at.isoformat(),
        "combined_score": _combined_score(molecule.sas_score, molecule.lipinski_pass, admet_scores),
    }


@app.post(
    "/api/pipeline/run",
    tags=["pipeline"],
    status_code=status.HTTP_200_OK,
    summary="Run the full MolGenix discovery pipeline",
    description=(
        "Analyze a target, generate molecules, predict ADMET, dock the top leads, optimize the best "
        "molecule, and generate a PDF report in a single orchestration call."
    ),
)
async def run_pipeline(
    request: PipelineRunRequest,
    db: Session = Depends(get_db),
):
    try:
        target = await TargetEnrichmentService.analyze_target(request.query, db)
        molecules, _valid_count = await MoleculeGenerationService.generate_molecules_for_target(
            target_id=str(target.id),
            seed_smiles=request.seed_smiles,
            n_molecules=request.n_molecules,
            db=db,
        )
        if not molecules:
            raise ValueError("No molecules generated")

        admet_results = await ADMETService.predict_admet_for_molecules(
            molecule_ids=[str(molecule.id) for molecule in molecules],
            db=db,
        )
        admet_by_id = {result["molecule_id"]: result["admet"] for result in admet_results}

        pdb_filename = _find_default_pdb_filename(target=target, query=request.query)
        top_sas_molecules = sorted(molecules, key=lambda molecule: (molecule.sas_score if molecule.sas_score is not None else 10.0))[:3]
        docking_results: List[Dict[str, Any]] = []
        for molecule in top_sas_molecules:
            if pdb_filename:
                docking_results.append(await DockingService.run_docking(str(molecule.id), pdb_filename, db))
            else:
                fallback_result = DockingService._fallback_result(molecule.smiles, "pdb_missing")
                DockingService._persist_score(db, molecule, fallback_result, "mock")
                docking_results.append(
                    {
                        "molecule_id": str(molecule.id),
                        **fallback_result,
                        "pdb_filename": "mock",
                    }
                )

        best_molecule_id = (
            min(docking_results, key=lambda result: result["docking_score"])["molecule_id"]
            if docking_results
            else str(top_sas_molecules[0].id)
        )
        optimized_result = await OptimizationService.optimize_molecule(best_molecule_id, db)
        report_result = await ReportService.generate_report(
            str(target.id),
            db,
            target_context=target,
            molecule_ids=[str(molecule.id) for molecule in molecules],
        )

        scored_molecules = [
            _serialize_molecule(
                molecule,
                admet_by_id.get(str(molecule.id), molecule.admet_scores or {}),
            )
            for molecule in molecules
        ]
        top_five = sorted(scored_molecules, key=lambda molecule: molecule["combined_score"], reverse=True)[:5]

        return {
            "target": _serialize_target(target),
            "molecules": top_five,
            "admet_results": admet_results,
            "docking_results": docking_results,
            "optimized_lead": optimized_result["optimized"],
            "report_url": report_result["pdf_url"],
        }
    except ValueError as exc:
        logger.error("Pipeline validation failed: %s", exc)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Pipeline execution failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Pipeline execution failed",
        ) from exc


@app.get("/health", tags=["system"], summary="Health check", description="Simple liveness probe for the backend.")
async def health_check():
    """Health check endpoint."""
    return {"status": "ok"}


@app.get("/", tags=["system"], summary="API root", description="Root metadata endpoint for the MolGenix backend.")
async def root():
    """Root endpoint."""
    return {
        "message": "Welcome to MolGenix 🧬",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "docs": "/docs"
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.DEBUG
    )
