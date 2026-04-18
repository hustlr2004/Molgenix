"""
Target Enrichment Service

Orchestrates data from multiple sources (Gemini, UniProt, ChEMBL, PDB)
to create enriched drug discovery targets.
"""

import asyncio
import logging
import re
from math import log10
from typing import Any, Dict, Optional
from uuid import UUID

import httpx
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ml.gemini_extractor import get_gemini_extractor
from app.models import Target
from app.schemas import TargetCreate

logger = logging.getLogger(__name__)

UNIPROT_API = "https://rest.uniprot.org/uniprotkb/search"
CHEMBL_API = "https://www.ebi.ac.uk/chembl/api/data/target/search"
PDB_API = "https://search.rcsb.org/rcsbsearch/v2/query"
HTTP_TIMEOUT = 30


class TargetEnrichmentService:
    """Service for enriching drug discovery targets with multi-source data."""

    @staticmethod
    def infer_target_info_from_query(query: str) -> Dict[str, str]:
        """Build a best-effort target extraction when Gemini returns empty fields."""
        normalized = (query or "").strip()
        if not normalized:
            return {"protein_name": "", "gene_symbol": "", "disease": "", "indication": ""}

        disease = ""
        if " in " in normalized.lower():
            split_index = normalized.lower().find(" in ")
            disease = normalized[split_index + 4 :].strip(" .")
            target_fragment = normalized[:split_index].strip()
        else:
            target_fragment = normalized

        tokens = re.findall(r"[A-Za-z0-9\-]+", target_fragment)
        gene_symbol = tokens[0].upper() if tokens else normalized[:64]
        protein_name = target_fragment.strip() or gene_symbol

        return {
            "protein_name": protein_name,
            "gene_symbol": gene_symbol,
            "disease": disease,
            "indication": disease,
        }

    @staticmethod
    async def query_uniprot(gene_symbol: str) -> Dict[str, Any]:
        """Query UniProt API for protein information."""
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
                logger.info("Querying UniProt for %s...", gene_symbol)
                response = await client.get(
                    UNIPROT_API,
                    params={"query": f"gene_exact:{gene_symbol}", "format": "json", "size": 1},
                )
                response.raise_for_status()
                data = response.json()

                if not data.get("results"):
                    logger.warning("No UniProt results for %s", gene_symbol)
                    return {}

                result = data["results"][0]
                entry_name = result.get("uniProtkbId", "")
                organism_name = ""
                function_text = ""
                location_text = ""

                if "organism" in result:
                    organism_name = result["organism"].get("scientificName", "")

                for comment in result.get("comments", []):
                    if comment.get("commentType") == "FUNCTION":
                        texts = comment.get("texts", [])
                        if texts:
                            function_text = texts[0].get("value", "")
                            break

                for feature in result.get("features", []):
                    if feature.get("type") == "SUBCELLULAR_LOCATION":
                        location_text = feature.get("description", "")
                        break

                uniprot_result = {
                    "uniprot_id": entry_name.split("_")[0] if "_" in entry_name else entry_name,
                    "organism": organism_name,
                    "function": function_text,
                    "subcellular_location": location_text,
                }

                logger.info("UniProt query successful: %s", uniprot_result["uniprot_id"])
                return uniprot_result
        except Exception as exc:
            logger.error("UniProt API error: %s", exc)
            return {}

    @staticmethod
    async def query_chembl(gene_symbol: str) -> Dict[str, Any]:
        """Query ChEMBL API for drug target information."""
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
                logger.info("Querying ChEMBL for %s...", gene_symbol)
                response = await client.get(
                    CHEMBL_API,
                    params={"q": gene_symbol, "format": "json"},
                )
                response.raise_for_status()
                data = response.json()

                if not data.get("targets"):
                    logger.warning("No ChEMBL results for %s", gene_symbol)
                    return {}

                target = data["targets"][0]
                chembl_result = {
                    "chembl_id": target.get("chembl_id", ""),
                    "target_type": target.get("target_type", ""),
                    "known_inhibitors": target.get("activities_count", 0),
                }

                logger.info("ChEMBL query successful: %s", chembl_result["chembl_id"])
                return chembl_result
        except Exception as exc:
            logger.error("ChEMBL API error: %s", exc)
            return {}

    @staticmethod
    async def query_pdb(gene_symbol: str) -> Dict[str, Any]:
        """Query PDB/RCSB database for 3D protein structures."""
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
                logger.info("Querying PDB for %s...", gene_symbol)
                payloads = [
                    {
                        "query": {
                            "type": "terminal",
                            "service": "text",
                            "parameters": {
                                "attribute": "rcsb_entity_source_organism.rcsb_gene_name.value",
                                "operator": "exact_match",
                                "value": gene_symbol,
                            },
                        },
                        "return_type": "entry",
                        "request_options": {"paginate": {"start": 0, "rows": 10}},
                    },
                    {
                        "query": {
                            "type": "terminal",
                            "service": "text",
                            "parameters": {
                                "attribute": "struct.title",
                                "operator": "contains_words",
                                "value": gene_symbol,
                            },
                        },
                        "return_type": "entry",
                        "request_options": {"paginate": {"start": 0, "rows": 10}},
                    },
                ]

                data = {}
                for payload in payloads:
                    response = await client.post(PDB_API, json=payload)
                    if response.is_success:
                        data = response.json()
                        break
                    logger.warning("PDB search returned %s for payload %s", response.status_code, payload["query"]["parameters"]["attribute"])
                else:
                    response.raise_for_status()

                result_set = data.get("result_set", [])
                num_found = int(data.get("total_count", len(result_set)))
                pdb_result = {
                    "has_pdb_structure": num_found > 0,
                    "structure_count": num_found,
                    "pdb_id": result_set[0].get("identifier") if result_set else None,
                }

                logger.info("PDB query successful: %s structures found", num_found)
                return pdb_result
        except Exception as exc:
            logger.error("PDB API error: %s", exc)
            return {}

    @staticmethod
    def calculate_druggability_score(
        has_chembl: bool,
        known_inhibitors: int,
        organism: str,
        has_pdb: bool,
        structure_count: int = 0,
        protein_name: str = "",
        gene_symbol: str = "",
    ) -> tuple[float, Dict[str, float]]:
        """Calculate a richer druggability score and expose its component weights."""
        score = 0.0
        breakdown = {
            "chembl_evidence": 0.0,
            "inhibitor_evidence": 0.0,
            "human_relevance": 0.0,
            "structural_evidence": 0.0,
            "target_class_bonus": 0.0,
        }
        if has_chembl:
            breakdown["chembl_evidence"] = 0.25
        if known_inhibitors > 0:
            breakdown["inhibitor_evidence"] = min(0.3, 0.08 + log10(known_inhibitors + 1) * 0.12)
        if organism and "homo sapiens" in organism.lower():
            breakdown["human_relevance"] = 0.15
        if has_pdb:
            breakdown["structural_evidence"] = min(0.2, 0.08 + log10(max(1, structure_count)) * 0.05)
        target_text = f"{protein_name} {gene_symbol}".lower()
        if any(keyword in target_text for keyword in ["kinase", "protease", "receptor", "cyclooxygenase", "secretase"]):
            breakdown["target_class_bonus"] = 0.1
        score = sum(breakdown.values())
        score = min(score, 1.0)
        rounded_breakdown = {key: round(value, 4) for key, value in breakdown.items()}
        logger.info("Calculated druggability score: %s (%s)", score, rounded_breakdown)
        return round(score, 4), rounded_breakdown

    @staticmethod
    async def analyze_target(query: str, db: Session) -> Target:
        """Analyze and enrich a target from a natural language query."""
        logger.info("Starting target analysis for query: %s", query)

        extractor = get_gemini_extractor()
        gemini_data = extractor.extract_target_info(query)
        used_gemini_result = bool(gemini_data.get("gene_symbol") or gemini_data.get("protein_name"))
        if not gemini_data.get("gene_symbol") and not gemini_data.get("protein_name"):
            fallback_data = TargetEnrichmentService.infer_target_info_from_query(query)
            logger.warning("Gemini returned empty target fields, using query fallback: %s", fallback_data)
            gemini_data = fallback_data

        gene_symbol = gemini_data.get("gene_symbol")
        protein_name = gemini_data.get("protein_name", "")
        if not gene_symbol:
            gene_symbol = protein_name or query.strip()
        if not protein_name:
            protein_name = gene_symbol or query.strip()

        logger.info("Extracted gene_symbol=%s, protein_name=%s", gene_symbol, protein_name)

        logger.info("Querying external APIs in parallel...")
        uniprot_result, chembl_result, pdb_result = await asyncio.gather(
            TargetEnrichmentService.query_uniprot(gene_symbol),
            TargetEnrichmentService.query_chembl(gene_symbol),
            TargetEnrichmentService.query_pdb(gene_symbol),
            return_exceptions=True,
        )

        uniprot_result = uniprot_result if isinstance(uniprot_result, dict) else {}
        chembl_result = chembl_result if isinstance(chembl_result, dict) else {}
        pdb_result = pdb_result if isinstance(pdb_result, dict) else {}

        druggability_score, druggability_breakdown = TargetEnrichmentService.calculate_druggability_score(
            has_chembl=bool(chembl_result.get("chembl_id")),
            known_inhibitors=chembl_result.get("known_inhibitors", 0),
            organism=uniprot_result.get("organism", ""),
            has_pdb=pdb_result.get("has_pdb_structure", False),
            structure_count=pdb_result.get("structure_count", 0),
            protein_name=protein_name,
            gene_symbol=gene_symbol,
        )

        logger.info("Saving target to database...")
        candidate_uniprot_id = uniprot_result.get("uniprot_id")
        candidate_name = protein_name or gene_symbol

        existing_target = None
        if candidate_uniprot_id:
            existing_target = db.query(Target).filter(Target.uniprot_id == candidate_uniprot_id).first()
        if existing_target is None and candidate_name:
            existing_target = db.query(Target).filter(Target.name == candidate_name).first()

        if existing_target is not None:
            existing_target.name = candidate_name or existing_target.name
            existing_target.uniprot_id = candidate_uniprot_id or existing_target.uniprot_id
            existing_target.druggability_score = druggability_score
            db.commit()
            db.refresh(existing_target)
            existing_target.chembl_id = chembl_result.get("chembl_id")
            existing_target.known_inhibitors = chembl_result.get("known_inhibitors", 0)
            existing_target.organism = uniprot_result.get("organism", "")
            existing_target.function = uniprot_result.get("function", "")
            existing_target.disease = gemini_data.get("disease", "")
            existing_target.structure_count = pdb_result.get("structure_count", 0)
            existing_target.pdb_id = pdb_result.get("pdb_id")
            existing_target.druggability_breakdown = druggability_breakdown
            existing_target.gemini_source = "gemini" if used_gemini_result else "fallback"
            logger.info("Reused existing target with ID: %s", existing_target.id)
            return existing_target

        target_data = TargetCreate(
            name=candidate_name,
            uniprot_id=candidate_uniprot_id,
            druggability_score=druggability_score,
        )

        db_target = Target(**target_data.dict())
        db.add(db_target)
        try:
            db.commit()
            db.refresh(db_target)
            db_target.chembl_id = chembl_result.get("chembl_id")
            db_target.known_inhibitors = chembl_result.get("known_inhibitors", 0)
            db_target.organism = uniprot_result.get("organism", "")
            db_target.function = uniprot_result.get("function", "")
            db_target.disease = gemini_data.get("disease", "")
            db_target.structure_count = pdb_result.get("structure_count", 0)
            db_target.pdb_id = pdb_result.get("pdb_id")
            db_target.druggability_breakdown = druggability_breakdown
            db_target.gemini_source = "gemini" if used_gemini_result else "fallback"
            logger.info("Target saved with ID: %s", db_target.id)
            return db_target
        except IntegrityError:
            db.rollback()
            fallback_target = None
            if target_data.uniprot_id:
                fallback_target = db.query(Target).filter(Target.uniprot_id == target_data.uniprot_id).first()
            if fallback_target is None:
                fallback_target = db.query(Target).filter(Target.name == target_data.name).first()
            if fallback_target is None:
                raise
            fallback_target.druggability_score = druggability_score
            db.commit()
            db.refresh(fallback_target)
            fallback_target.chembl_id = chembl_result.get("chembl_id")
            fallback_target.known_inhibitors = chembl_result.get("known_inhibitors", 0)
            fallback_target.organism = uniprot_result.get("organism", "")
            fallback_target.function = uniprot_result.get("function", "")
            fallback_target.disease = gemini_data.get("disease", "")
            fallback_target.structure_count = pdb_result.get("structure_count", 0)
            fallback_target.pdb_id = pdb_result.get("pdb_id")
            fallback_target.druggability_breakdown = druggability_breakdown
            fallback_target.gemini_source = "gemini" if used_gemini_result else "fallback"
            logger.info("Recovered existing target after integrity conflict: %s", fallback_target.id)
            return fallback_target

    @staticmethod
    def get_target(target_id: UUID, db: Session) -> Optional[Target]:
        """Retrieve target by ID."""
        return db.query(Target).filter(Target.id == target_id).first()

    @staticmethod
    def list_targets(db: Session, skip: int = 0, limit: int = 100) -> list[Target]:
        """List all targets with pagination."""
        return db.query(Target).offset(skip).limit(limit).all()
