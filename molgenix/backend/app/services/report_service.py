"""
Report Service - Generate PDF drug discovery reports with ReportLab.
"""

from __future__ import annotations

import asyncio
import io
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List
from uuid import UUID

from app.services.gemini_service import GeminiService

try:
    from rdkit import Chem
    from rdkit.Chem import Draw

    RDKIT_AVAILABLE = True
except ImportError:
    Chem = None
    Draw = None
    RDKIT_AVAILABLE = False

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

logger = logging.getLogger(__name__)


class ReportService:
    """Generate and persist PDF reports for a target and its molecules."""

    REPORTS_DIR = Path(__file__).resolve().parents[2] / "data" / "reports"

    @staticmethod
    def _styles():
        styles = getSampleStyleSheet()
        styles.add(ParagraphStyle(name="MolTitle", fontSize=24, leading=30, spaceAfter=20))
        styles.add(ParagraphStyle(name="MolHeading", fontSize=18, leading=22, spaceAfter=12))
        styles.add(ParagraphStyle(name="MolBody", fontSize=10, leading=14, spaceAfter=8))
        styles.add(ParagraphStyle(name="MolSmall", fontSize=9, leading=12, spaceAfter=6))
        return styles

    @staticmethod
    def _report_path(report_id: str) -> Path:
        ReportService.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        return ReportService.REPORTS_DIR / f"{report_id}.pdf"

    @staticmethod
    def _traffic_color(value: str) -> colors.Color:
        mapping = {
            "green": colors.HexColor("#1b8a3b"),
            "yellow": colors.HexColor("#c99700"),
            "red": colors.HexColor("#c0392b"),
            "unknown": colors.HexColor("#6b7280"),
        }
        return mapping.get(str(value).lower(), colors.HexColor("#6b7280"))

    @staticmethod
    def _generate_target_summary(target_name: str, target_context: Dict[str, Any]) -> str:
        return GeminiService.generate_target_summary(target_name, target_context)

    @staticmethod
    async def _ensure_target_context(target: Any) -> Any:
        """Hydrate report fields that are not persisted on the Target model."""
        required_fields = (
            "disease",
            "chembl_id",
            "known_inhibitors",
            "structure_count",
            "pdb_id",
            "function",
            "druggability_breakdown",
            "gemini_source",
        )
        if all(getattr(target, field, None) not in (None, "") for field in required_fields):
            return target

        from app.services.target_service import TargetEnrichmentService

        inferred = TargetEnrichmentService.infer_target_info_from_query(getattr(target, "name", "") or "")
        gene_symbol = inferred.get("gene_symbol") or getattr(target, "name", "")

        uniprot_result, chembl_result, pdb_result = await asyncio.gather(
            TargetEnrichmentService.query_uniprot(gene_symbol),
            TargetEnrichmentService.query_chembl(gene_symbol),
            TargetEnrichmentService.query_pdb(gene_symbol),
            return_exceptions=True,
        )

        uniprot_result = uniprot_result if isinstance(uniprot_result, dict) else {}
        chembl_result = chembl_result if isinstance(chembl_result, dict) else {}
        pdb_result = pdb_result if isinstance(pdb_result, dict) else {}

        _, breakdown = TargetEnrichmentService.calculate_druggability_score(
            has_chembl=bool(chembl_result.get("chembl_id")),
            known_inhibitors=chembl_result.get("known_inhibitors", 0),
            organism=uniprot_result.get("organism", ""),
            has_pdb=pdb_result.get("has_pdb_structure", False),
            structure_count=pdb_result.get("structure_count", 0),
            protein_name=getattr(target, "name", "") or "",
            gene_symbol=gene_symbol,
        )

        target.disease = getattr(target, "disease", None) or inferred.get("disease") or "N/A"
        target.chembl_id = getattr(target, "chembl_id", None) or chembl_result.get("chembl_id") or "N/A"
        target.known_inhibitors = (
            getattr(target, "known_inhibitors", None)
            if getattr(target, "known_inhibitors", None) is not None
            else chembl_result.get("known_inhibitors", 0)
        )
        target.structure_count = (
            getattr(target, "structure_count", None)
            if getattr(target, "structure_count", None) is not None
            else pdb_result.get("structure_count", 0)
        )
        target.pdb_id = getattr(target, "pdb_id", None) or pdb_result.get("pdb_id") or "N/A"
        target.function = getattr(target, "function", None) or uniprot_result.get("function") or ""
        target.druggability_breakdown = getattr(target, "druggability_breakdown", None) or breakdown
        target.gemini_source = getattr(target, "gemini_source", None) or "report_hydrated"
        return target

    @staticmethod
    def _molecule_image(smiles: str) -> io.BytesIO | None:
        if not RDKIT_AVAILABLE:
            return None

        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            return None

        image = Draw.MolToImage(mol, size=(300, 220))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        buffer.seek(0)
        return buffer

    @staticmethod
    def _admet_table(admet_scores: Dict[str, Any]) -> Table:
        rows = [
            ["Property", "Value", "Traffic"],
            ["BBBP", str(admet_scores.get("bbbp_score", "N/A")), admet_scores.get("bbbp_traffic", "unknown")],
            [
                "Hepatotoxicity",
                str(admet_scores.get("hepatotoxicity_score", "N/A")),
                admet_scores.get("hepatotoxicity_traffic", "unknown"),
            ],
            ["hERG", "risk" if admet_scores.get("herg_risk") else "no risk", "red" if admet_scores.get("herg_risk") else "green"],
            [
                "Bioavailability",
                str(admet_scores.get("bioavailability_score", "N/A")),
                admet_scores.get("bioavailability_traffic", "unknown"),
            ],
            ["Solubility", str(admet_scores.get("solubility_score", "N/A")), admet_scores.get("solubility_traffic", "unknown")],
            ["Clearance", str(admet_scores.get("clearance_score", "N/A")), admet_scores.get("clearance_traffic", "unknown")],
            ["CYP3A4", str(admet_scores.get("cyp3a4_liability", "N/A")), admet_scores.get("cyp3a4_traffic", "unknown")],
        ]
        table = Table(rows, colWidths=[1.8 * inch, 1.4 * inch, 1.2 * inch])
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e5e7eb")),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        for row_index in range(1, len(rows)):
            traffic = str(rows[row_index][2]).lower()
            table.setStyle(
                TableStyle(
                    [
                        ("TEXTCOLOR", (2, row_index), (2, row_index), ReportService._traffic_color(traffic)),
                        ("FONTNAME", (2, row_index), (2, row_index), "Helvetica-Bold"),
                    ]
                )
            )
        return table

    @staticmethod
    def _target_summary_table(target: Any) -> Table:
        gene = getattr(target, "gene_symbol", None) or getattr(target, "gene", None) or target.name
        disease = getattr(target, "disease", None) or "N/A"
        known_inhibitors = getattr(target, "known_inhibitors", None)
        chembl_id = getattr(target, "chembl_id", None) or "N/A"

        rows = [
            ["UniProt ID", target.uniprot_id or "N/A"],
            ["Gene", gene or "N/A"],
            ["Disease", disease],
            ["Known Inhibitors", str(known_inhibitors) if known_inhibitors is not None else "N/A"],
            ["ChEMBL ID", chembl_id],
            ["PDB Structures", str(getattr(target, "structure_count", "N/A") or "N/A")],
            ["Top PDB ID", getattr(target, "pdb_id", None) or "N/A"],
        ]
        table = Table(rows, colWidths=[1.8 * inch, 4.5 * inch])
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f1f5f9")),
                    ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        return table

    @staticmethod
    def _molecule_rows(molecules: List[Any]) -> List[Any]:
        styles = ReportService._styles()
        story: List[Any] = []

        for index, molecule in enumerate(molecules, start=1):
            story.append(Paragraph(f"Molecule {index}", styles["MolHeading"]))
            story.append(Paragraph(f"SMILES: {molecule.smiles}", styles["MolSmall"]))
            story.append(Paragraph(f"Lipinski: {'Pass' if molecule.lipinski_pass else 'Fail'}", styles["MolBody"]))
            story.append(Paragraph(f"SAS Score: {molecule.sas_score}", styles["MolBody"]))
            story.append(Paragraph(f"Docking Score: {molecule.docking_score}", styles["MolBody"]))

            image_buffer = ReportService._molecule_image(molecule.smiles)
            if image_buffer is not None:
                story.append(Image(image_buffer, width=3.0 * inch, height=2.2 * inch))
                story.append(Spacer(1, 0.15 * inch))
            else:
                story.append(Paragraph("2D structure image unavailable in this environment.", styles["MolSmall"]))

            story.append(ReportService._admet_table(molecule.admet_scores or {}))
            docking_meta = (molecule.admet_scores or {}).get("_docking", {})
            model_source = (molecule.admet_scores or {}).get("model_source")
            if model_source:
                story.append(Paragraph(f"ADMET Source: {model_source}", styles["MolSmall"]))
            if docking_meta.get("is_mock"):
                story.append(
                    Paragraph(
                        "* Docking scores estimated via RDKit descriptor model. AutoDock Vina not available in this environment.",
                        styles["MolSmall"],
                    )
                )
            story.append(Spacer(1, 0.25 * inch))

        return story

    @staticmethod
    def _provenance_table(target: Any, molecules: List[Any]) -> Table:
        docking_modes = []
        admet_sources = []
        for molecule in molecules:
            admet = molecule.admet_scores or {}
            docking_meta = admet.get("_docking", {})
            if docking_meta:
                docking_modes.append("fallback" if docking_meta.get("is_mock") else "vina")
            if admet.get("model_source"):
                admet_sources.append(admet["model_source"])

        rows = [
            ["Signal", "Source"],
            ["Target extraction", getattr(target, "gemini_source", None) or "unknown"],
            ["Druggability", "rule_based_breakdown"],
            ["ADMET", ", ".join(sorted(set(admet_sources))) if admet_sources else "unknown"],
            ["Docking", ", ".join(sorted(set(docking_modes))) if docking_modes else "unknown"],
        ]
        table = Table(rows, colWidths=[2.0 * inch, 4.0 * inch])
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e5e7eb")),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ]
            )
        )
        return table

    @staticmethod
    def _methodology_text() -> str:
        return (
            "MolGenix uses RDKit to generate and standardize molecules, compute 2D representations, "
            "and evaluate medicinal chemistry heuristics such as Lipinski compliance and synthetic "
            "accessibility. ADMET screening is performed with DeepChem models when available, with "
            "rule-based fallbacks for local development. Docking scores are produced with AutoDock "
            "Vina against prepared receptor structures, or a deterministic heuristic when docking "
            "binaries are unavailable during development."
        )

    @staticmethod
    def _build_pdf(target: Any, molecules: List[Any], pdf_path: Path) -> None:
        styles = ReportService._styles()
        summary = ReportService._generate_target_summary(
            target.name,
            {
                "target_name": target.name,
                "uniprot_id": target.uniprot_id,
                "disease": getattr(target, "disease", None),
                "chembl_id": getattr(target, "chembl_id", None),
                "known_inhibitors": getattr(target, "known_inhibitors", None),
                "structure_count": getattr(target, "structure_count", None),
                "pdb_id": getattr(target, "pdb_id", None),
                "function": getattr(target, "function", None),
                "druggability_breakdown": getattr(target, "druggability_breakdown", None),
            },
        )

        doc = SimpleDocTemplate(str(pdf_path), pagesize=A4, rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36)
        story: List[Any] = []

        generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        story.extend(
            [
                Spacer(1, 1.4 * inch),
                Paragraph("MolGenix Drug Discovery Report", styles["MolTitle"]),
                Paragraph(f"Target: {target.name}", styles["MolHeading"]),
                Paragraph(f"Generated: {generated_at}", styles["MolBody"]),
                Paragraph(f"Druggability Score: {round(target.druggability_score or 0.0, 2)}/1.0", styles["MolBody"]),
                PageBreak(),
                Paragraph("Target Summary", styles["MolHeading"]),
                ReportService._target_summary_table(target),
                Spacer(1, 0.2 * inch),
                Paragraph(summary.replace("\n", "<br/>"), styles["MolBody"]),
                Spacer(1, 0.2 * inch),
                Paragraph("Model Provenance", styles["MolHeading"]),
                ReportService._provenance_table(target, molecules),
                PageBreak(),
                Paragraph("Top Molecules", styles["MolHeading"]),
            ]
        )

        story.extend(ReportService._molecule_rows(molecules))
        story.append(PageBreak())
        story.append(Paragraph("Methodology", styles["MolHeading"]))
        story.append(Paragraph(ReportService._methodology_text(), styles["MolBody"]))

        doc.build(story)

    @staticmethod
    async def generate_report(
        target_id: str,
        db: Any,
        target_context: Any | None = None,
        molecule_ids: List[str] | None = None,
    ) -> Dict[str, Any]:
        """Generate a PDF report for a target and persist the report record."""
        from app.models.molecule import Molecule
        from app.models.report import Report
        from app.models.target import Target

        target = db.query(Target).filter(Target.id == target_id).first()
        if not target:
            raise ValueError("Target not found")

        molecule_query = db.query(Molecule).filter(Molecule.target_id == target.id)
        if molecule_ids:
            molecule_uuids = [UUID(str(molecule_id)) for molecule_id in molecule_ids]
            molecule_query = molecule_query.filter(Molecule.id.in_(molecule_uuids))

        molecules = molecule_query.order_by(Molecule.docking_score.asc().nullslast(), Molecule.created_at.desc()).limit(5).all()
        if len(molecules) < 1:
            raise ValueError("No molecules found for target")

        report = Report(target_id=target.id, pdf_path="")
        db.add(report)
        db.flush()

        pdf_path = ReportService._report_path(str(report.id))
        report_target = await ReportService._ensure_target_context(target_context or target)
        ReportService._build_pdf(report_target, molecules, pdf_path)
        report.pdf_path = str(pdf_path)

        db.commit()
        db.refresh(report)

        return {
            "report_id": str(report.id),
            "pdf_url": f"/api/reports/download/{report.id}",
            "pdf_path": str(pdf_path),
        }

    @staticmethod
    def get_report_file(report_id: str, db: Any) -> Path:
        """Resolve a report file path from the database."""
        from app.models.report import Report

        report = db.query(Report).filter(Report.id == report_id).first()
        if not report:
            raise ValueError("Report not found")

        pdf_path = Path(report.pdf_path)
        if not pdf_path.exists():
            raise FileNotFoundError("Report PDF file not found")
        return pdf_path
