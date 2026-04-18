"""
Molecules Router - FastAPI endpoints for molecule generation and retrieval
"""
import logging
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field
from uuid import UUID

from app.database import get_db
from app.services.molecule_service import MoleculeGenerationService
from app.schemas.molecule import MoleculeResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/molecules", tags=["molecules"])


class GenerateMoleculesRequest(BaseModel):
    """Request schema for molecule generation."""
    target_id: UUID = Field(..., description="UUID of target")
    seed_smiles: str = Field(..., max_length=2048, description="Seed SMILES string")
    n_molecules: int = Field(20, ge=1, le=1000, description="Number of molecules to generate")


class GenerateMoleculesResponse(BaseModel):
    """Response schema for molecule generation."""
    count: int = Field(..., description="Total molecules generated")
    valid_count: int = Field(..., description="Molecules passing Lipinski")
    target_id: UUID
    molecules: List[MoleculeResponse]


class ListMoleculesResponse(BaseModel):
    """Response schema for listing molecules."""
    count: int
    target_id: UUID
    skip: int
    limit: int
    molecules: List[MoleculeResponse]


@router.post("/generate", response_model=GenerateMoleculesResponse, status_code=status.HTTP_201_CREATED)
async def generate_molecules(
    request: GenerateMoleculesRequest,
    db: Session = Depends(get_db)
) -> GenerateMoleculesResponse:
    """
    Generate molecular variants for a target.
    
    Pipeline:
    1. Generate N variants from seed SMILES using RDKit
    2. Validate with Lipinski Rule of Five
    3. Calculate Synthetic Accessibility (SAS) score
    4. Save to database
    5. Return created molecules
    
    Args:
        request: GenerateMoleculesRequest with target_id, seed_smiles, n_molecules
        db: Database session
        
    Returns:
        GenerateMoleculesResponse with list of molecules
        
    Raises:
        HTTPException: If target not found or generation fails
    """
    try:
        # Generate and score molecules
        molecules, valid_count = await MoleculeGenerationService.generate_molecules_for_target(
            target_id=str(request.target_id),
            seed_smiles=request.seed_smiles,
            n_molecules=request.n_molecules,
            db=db
        )
        
        logger.info(f"Generated {len(molecules)} molecules for target {request.target_id}")
        
        # Convert to response schema
        molecule_responses = [
            MoleculeResponse(
                id=mol.id,
                target_id=mol.target_id,
                smiles=mol.smiles,
                lipinski_pass=mol.lipinski_pass,
                sas_score=mol.sas_score,
                admet_scores=mol.admet_scores,
                docking_score=mol.docking_score,
                is_optimized=mol.is_optimized,
                created_at=mol.created_at
            )
            for mol in molecules
        ]
        
        return GenerateMoleculesResponse(
            count=len(molecules),
            valid_count=valid_count,
            target_id=request.target_id,
            molecules=molecule_responses
        )
        
    except ValueError as e:
        logger.error(f"Validation error: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"Molecule generation failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Molecule generation failed"
        )


@router.get("/{target_id}", response_model=ListMoleculesResponse)
async def get_molecules_for_target(
    target_id: UUID,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db)
) -> ListMoleculesResponse:
    """
    Get all molecules for a target.
    
    Args:
        target_id: UUID of target
        skip: Number of records to skip (pagination)
        limit: Max records to return (pagination)
        db: Database session
        
    Returns:
        ListMoleculesResponse with paginated molecules
        
    Raises:
        HTTPException: If invalid pagination parameters
    """
    try:
        if skip < 0 or limit < 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid pagination parameters"
            )
        
        # Get molecules
        molecules = MoleculeGenerationService.get_molecules_for_target(
            target_id=str(target_id),
            db=db,
            skip=skip,
            limit=limit
        )
        
        # Get total count
        total_count = MoleculeGenerationService.get_molecules_count(
            target_id=str(target_id),
            db=db
        )
        
        # Convert to response schema
        molecule_responses = [
            MoleculeResponse(
                id=mol.id,
                target_id=mol.target_id,
                smiles=mol.smiles,
                lipinski_pass=mol.lipinski_pass,
                sas_score=mol.sas_score,
                admet_scores=mol.admet_scores,
                docking_score=mol.docking_score,
                is_optimized=mol.is_optimized,
                created_at=mol.created_at
            )
            for mol in molecules
        ]
        
        return ListMoleculesResponse(
            count=total_count,
            target_id=target_id,
            skip=skip,
            limit=limit,
            molecules=molecule_responses
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to retrieve molecules: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve molecules"
        )
