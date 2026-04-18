"""
Molecule Generation Service - RDKit-based variant generation
"""
import logging
import random
import sys
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session
from rdkit import Chem
from rdkit.Chem import AllChem, Descriptors, rdMolDescriptors
from rdkit.Chem import RDConfig

try:
    import sascorer
    SASCORER_AVAILABLE = True
except ImportError:
    try:
        sys.path.append(f"{RDConfig.RDContribDir}/SA_Score")
        import sascorer

        SASCORER_AVAILABLE = True
    except ImportError:
        sascorer = None
        SASCORER_AVAILABLE = False

from app.models.molecule import Molecule
from app.models.target import Target

logger = logging.getLogger(__name__)

if not SASCORER_AVAILABLE:
    logger.warning("sascorer not available - using heuristic SAS fallback")

# Common drug-like fragments to add
FRAGMENT_LIBRARY = [
    'c1ccccc1',        # Benzene ring
    'C(=O)N',          # Amide
    'S(=O)(=O)N',      # Sulfonamide
    'C(F)(F)F',        # Trifluoromethyl
    'OC',              # Hydroxyl
    'NC(=O)',          # Urea
    'c1cc(C)ccc1',     # Toluene
    'c1ccc(O)cc1',     # Phenol
]

# Atom substitution patterns (original → replacements)
ATOM_SUBSTITUTIONS = {
    'C': ['N', 'O', 'S'],
    'N': ['C', 'O'],
    'O': ['N', 'S'],
}


class MoleculeGenerationService:
    """Generate drug-like molecules from seed SMILES using RDKit."""

    @staticmethod
    def generate_variants(seed_smiles: str, n_molecules: int) -> List[str]:
        """
        Generate N molecular variants from seed SMILES via random mutations.
        
        Strategies:
        1. Random atom substitution (C→N, O→S, etc.)
        2. Fragment addition (add benzene, amide, etc.)
        
        Args:
            seed_smiles: Input SMILES string
            n_molecules: Number of variants to generate
            
        Returns:
            List of unique SMILES strings (valid molecules only)
        """
        # Load seed molecule
        seed_mol = Chem.MolFromSmiles(seed_smiles)
        if seed_mol is None:
            raise ValueError(f"Invalid seed SMILES: {seed_smiles}")
        
        variants = set()
        attempts = 0
        max_attempts = n_molecules * 3  # Allow multiple attempts
        
        while len(variants) < n_molecules and attempts < max_attempts:
            attempts += 1
            
            try:
                # Choose mutation strategy
                if random.random() < 0.6:
                    # Strategy 1: Atom substitution (60% chance)
                    variant_smiles = MoleculeGenerationService._apply_atom_substitution(seed_mol)
                else:
                    # Strategy 2: Fragment addition (40% chance)
                    variant_smiles = MoleculeGenerationService._apply_fragment_addition(seed_mol)
                
                if variant_smiles and variant_smiles != seed_smiles:
                    variants.add(variant_smiles)
                    
            except Exception as e:
                logger.debug(f"Generation attempt {attempts} failed: {e}")
                continue
        
        logger.info(f"Generated {len(variants)} unique variants from {max_attempts} attempts")
        return list(variants)[:n_molecules]
    
    @staticmethod
    def _apply_atom_substitution(mol: Chem.Mol) -> Optional[str]:
        """
        Apply random atom substitution to molecule.
        Replace a random atom with another atom type.
        
        Example: C → N, O → S, etc.
        """
        mol_copy = Chem.RWMol(mol)
        n_atoms = mol_copy.GetNumAtoms()
        
        if n_atoms == 0:
            return None
        
        # Pick random atom
        atom_idx = random.randint(0, n_atoms - 1)
        atom = mol_copy.GetAtomWithIdx(atom_idx)
        
        # Get possible substitutions
        current_symbol = atom.GetSymbol()
        if current_symbol not in ATOM_SUBSTITUTIONS:
            # Try general substitution
            possible_symbols = ['N', 'O', 'S', 'C']
        else:
            possible_symbols = ATOM_SUBSTITUTIONS[current_symbol]
        
        # Pick random substitution
        new_symbol = random.choice(possible_symbols)
        
        # Avoid self-substitution
        if new_symbol == current_symbol:
            return None
        
        try:
            # Perform substitution
            atom.SetAtomicNum(Chem.GetPeriodicTable().GetAtomicNumber(new_symbol))
            
            # Convert to mol and validate
            variant_mol = mol_copy.GetMol()
            
            # Try to embed 3D (validates structure)
            if AllChem.EmbedMolecule(variant_mol, randomSeed=42) >= 0:
                variant_smiles = Chem.MolToSmiles(variant_mol)
                return variant_smiles if variant_smiles else None
        except Exception as e:
            logger.debug(f"Atom substitution failed: {e}")
            return None
        
        return None
    
    @staticmethod
    def _apply_fragment_addition(mol: Chem.Mol) -> Optional[str]:
        """
        Add a random fragment to the molecule.
        
        Example: Add benzene ring, amide group, etc.
        """
        try:
            # Pick random fragment
            fragment_smiles = random.choice(FRAGMENT_LIBRARY)
            fragment = Chem.MolFromSmiles(fragment_smiles)
            
            if fragment is None:
                return None
            
            # Pick random attachment point on original molecule
            n_atoms = mol.GetNumAtoms()
            if n_atoms == 0:
                return None
            
            attach_idx = random.randint(0, n_atoms - 1)
            
            # Combine molecules
            combined = Chem.CombineMols(mol, fragment)
            
            # Add bond between attach_idx and fragment start atom
            edit_mol = Chem.EditableMol(combined)
            fragment_start = mol.GetNumAtoms()
            
            if fragment_start < combined.GetNumAtoms():
                edit_mol.AddBond(attach_idx, fragment_start, Chem.BondType.SINGLE)
                combined = edit_mol.GetMol()
                
                # Try to embed 3D (validates structure)
                if AllChem.EmbedMolecule(combined, randomSeed=42) >= 0:
                    variant_smiles = Chem.MolToSmiles(combined)
                    return variant_smiles if variant_smiles else None
                    
        except Exception as e:
            logger.debug(f"Fragment addition failed: {e}")
            return None
        
        return None
    
    @staticmethod
    def calculate_lipinski_descriptors(mol: Chem.Mol) -> Dict[str, Any]:
        """
        Calculate Lipinski Rule of Five descriptors.
        
        Returns:
            {
                'molecular_weight': float,
                'hbd': int (H-bond donors),
                'hba': int (H-bond acceptors),
                'logp': float (lipophilicity),
                'lipinski_pass': bool
            }
        """
        try:
            mw = rdMolDescriptors.CalcExactMolWt(mol)
            hbd = Descriptors.NumHDonors(mol)
            hba = Descriptors.NumHAcceptors(mol)
            logp = Descriptors.MolLogP(mol)
            
            # Check Lipinski Rule of Five
            lipinski_pass = (
                mw <= 500 and
                hbd <= 5 and
                hba <= 10 and
                logp <= 5
            )
            
            return {
                'molecular_weight': round(mw, 2),
                'hbd': int(hbd),
                'hba': int(hba),
                'logp': round(logp, 2),
                'lipinski_pass': lipinski_pass
            }
        except Exception as e:
            logger.error(f"Error calculating Lipinski descriptors: {e}")
            return {
                'molecular_weight': 0.0,
                'hbd': 0,
                'hba': 0,
                'logp': 0.0,
                'lipinski_pass': False
            }
    
    @staticmethod
    def calculate_sas_score(mol: Chem.Mol) -> float:
        """
        Calculate Synthetic Accessibility Score (SAS).
        
        Range: 1.0 (easy) to 10.0 (hard)
        
        Returns:
            SAS score (float between 1.0 and 10.0)
        """
        try:
            if SASCORER_AVAILABLE:
                score = sascorer.calculateScore(mol)
            else:
                # Heuristic fallback: larger, more aromatic, and more chiral molecules
                # are generally harder to synthesize.
                mw = rdMolDescriptors.CalcExactMolWt(mol)
                aromatic_rings = Descriptors.NumAromaticRings(mol)
                rotatable = Descriptors.NumRotatableBonds(mol)
                hetero_atoms = sum(
                    1 for atom in mol.GetAtoms() if atom.GetAtomicNum() not in (1, 6)
                )
                score = (
                    1.5
                    + min(3.0, mw / 250.0)
                    + min(2.0, aromatic_rings * 0.6)
                    + min(1.5, rotatable * 0.15)
                    + min(2.0, hetero_atoms * 0.12)
                )
            # Clamp to valid range
            return round(max(1.0, min(10.0, score)), 2)
        except Exception as e:
            logger.error(f"Error calculating SAS score: {e}")
            return 5.0  # Default middle score
    
    @staticmethod
    async def generate_molecules_for_target(
        target_id: str,
        seed_smiles: str,
        n_molecules: int,
        db: Session
    ) -> Tuple[List[Molecule], int]:
        """
        Generate and score molecules for a target.
        
        Pipeline:
        1. Generate N variants from seed SMILES
        2. For each variant:
           - Validate SMILES
           - Calculate Lipinski descriptors
           - Calculate SAS score
        3. Save to database
        4. Return created molecules and count
        
        Args:
            target_id: UUID of target
            seed_smiles: Seed SMILES string
            n_molecules: Number of molecules to generate
            db: SQLAlchemy session
            
        Returns:
            Tuple of (list of Molecule objects, count of valid molecules)
        """
        # Validate target exists
        target = db.query(Target).filter(Target.id == target_id).first()
        if not target:
            raise ValueError(f"Target {target_id} not found")
        
        # Generate variants
        try:
            variant_smiles_list = MoleculeGenerationService.generate_variants(
                seed_smiles,
                n_molecules
            )
        except Exception as e:
            logger.error(f"Variant generation failed: {e}")
            raise ValueError(f"Failed to generate variants: {e}")
        
        # Score and validate each molecule
        molecules = []
        valid_count = 0
        
        for smiles in variant_smiles_list:
            try:
                # Parse SMILES
                mol = Chem.MolFromSmiles(smiles)
                if mol is None:
                    logger.warning(f"Invalid SMILES generated: {smiles}")
                    continue
                
                # Calculate Lipinski descriptors
                lipinski_data = MoleculeGenerationService.calculate_lipinski_descriptors(mol)
                
                # Calculate SAS score
                sas = MoleculeGenerationService.calculate_sas_score(mol)
                
                # Create Molecule object
                molecule = Molecule(
                    target_id=target_id,
                    smiles=smiles,
                    lipinski_pass=lipinski_data['lipinski_pass'],
                    sas_score=sas,
                    # Store additional descriptors in admet_scores JSON
                    admet_scores={
                        'molecular_weight': lipinski_data['molecular_weight'],
                        'hbd': lipinski_data['hbd'],
                        'hba': lipinski_data['hba'],
                        'logp': lipinski_data['logp']
                    }
                )
                
                molecules.append(molecule)
                if lipinski_data['lipinski_pass']:
                    valid_count += 1
                    
            except Exception as e:
                logger.warning(f"Error processing SMILES {smiles}: {e}")
                continue
        
        # Save all molecules to database
        for molecule in molecules:
            db.add(molecule)
        
        db.commit()
        logger.info(f"Saved {len(molecules)} molecules to database ({valid_count} passed Lipinski)")
        
        return molecules, valid_count
    
    @staticmethod
    def get_molecules_for_target(
        target_id: str,
        db: Session,
        skip: int = 0,
        limit: int = 100
    ) -> List[Molecule]:
        """
        Retrieve all molecules for a target with pagination.
        
        Args:
            target_id: UUID of target
            db: SQLAlchemy session
            skip: Number of records to skip
            limit: Max records to return
            
        Returns:
            List of Molecule objects
        """
        molecules = db.query(Molecule).filter(
            Molecule.target_id == target_id
        ).offset(skip).limit(limit).all()
        
        return molecules
    
    @staticmethod
    def get_molecules_count(target_id: str, db: Session) -> int:
        """Get total molecule count for a target."""
        count = db.query(Molecule).filter(
            Molecule.target_id == target_id
        ).count()
        return count
