"""
Reports Router - PDF report generation and download endpoints.
"""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.report_service import ReportService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/reports", tags=["reports"])


class GenerateReportRequest(BaseModel):
    """Request schema for generating a report."""

    target_id: UUID = Field(..., description="UUID of the target")


class GenerateReportResponse(BaseModel):
    """Response schema for report generation."""

    report_id: UUID
    pdf_url: str


@router.post("/generate", response_model=GenerateReportResponse, status_code=status.HTTP_200_OK)
async def generate_report(
    request: GenerateReportRequest,
    db: Session = Depends(get_db),
) -> GenerateReportResponse:
    """Generate and persist a PDF report for a target."""
    try:
        result = await ReportService.generate_report(str(request.target_id), db)
        return GenerateReportResponse(report_id=result["report_id"], pdf_url=result["pdf_url"])
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Report generation failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Report generation failed",
        ) from exc


@router.get("/download/{report_id}", status_code=status.HTTP_200_OK)
async def download_report(
    report_id: UUID,
    db: Session = Depends(get_db),
):
    """Stream a generated report PDF."""
    try:
        pdf_path = ReportService.get_report_file(str(report_id), db)
        return FileResponse(
            path=str(pdf_path),
            media_type="application/pdf",
            filename=pdf_path.name,
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Report download failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Report download failed",
        ) from exc
