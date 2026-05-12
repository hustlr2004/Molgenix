<div align="center">

<img src="https://img.shields.io/badge/MolGenix-Drug%20Discovery%20AI-1a3a5c?style=for-the-badge&logo=molecule&logoColor=white" />

# 🧬 MolGenix

### *From disease target to drug candidate — in minutes, not years.*

[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![React](https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react&logoColor=black)](https://reactjs.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.100+-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)
[![Status](https://img.shields.io/badge/Status-Active-brightgreen?style=flat-square)]()
[![Hackathon](https://img.shields.io/badge/Hackathon-2nd%20Place%20🥈-silver?style=flat-square)]()

<br/>

**MolGenix** is an end-to-end AI-powered drug discovery pipeline that automates target intelligence, molecule generation, safety screening, molecular docking, and research report generation — all from a single plain-English prompt.

> **"This is not a GPT wrapper. Every output is constrained by hard chemistry, physics simulation, and FDA-trained safety models."**

<br/>

[🚀 Live Demo](#demo) · [📖 Documentation](#documentation) · [🔧 Installation](#installation) · [🤝 Contributing](#contributing)

---

</div>

## 📌 Table of Contents

- [The Problem](#-the-problem)
- [What MolGenix Does](#-what-molgenix-does)
- [Architecture](#-architecture)
- [The 5-Module Pipeline](#-the-5-module-pipeline)
- [Tech Stack](#-tech-stack)
- [Installation](#-installation)
- [Usage](#-usage)
- [Demo](#-demo)
- [Why Not Just Use an LLM?](#-why-not-just-use-an-llm)
- [Roadmap](#-roadmap)
- [Team](#-team)
- [License](#-license)

---

## 💊 The Problem

Drug discovery is broken.

| Metric | Reality |
|--------|---------|
| 💰 Average cost per approved drug | **$2.6 Billion** |
| ⏳ Average time to approval | **12 Years** |
| ❌ Candidate failure rate | **90%** |
| 🖥️ Best-in-class software (Schrödinger) | **$50,000+ per seat** |

The bottleneck is the **early stage** — target identification, molecule design, safety screening, and docking simulation are done manually by four different specialist roles over months of sequential work.

**MolGenix compresses all of this into a single 5-minute automated pipeline.**

---

## ✨ What MolGenix Does

```
You type:   "BACE1 inhibitor for Alzheimer's disease"

MolGenix:   → Identifies the target protein (UniProt + PDB)
            → Generates 100 novel drug-like molecules (VAE)
            → Filters by chemistry laws (RDKit / Lipinski)
            → Scores safety via FDA-trained models (DeepChem)
            → Simulates binding physics (AutoDock Vina)
            → Produces a ranked PDF report (ReportLab + Gemini)

You get:    A ranked shortlist of validated drug candidates
            with binding scores, safety profiles, and 3D visualisations
            — in under 5 minutes.
```

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        CLIENT LAYER                             │
│                   React 18 Web Application                      │
└───────────────────────────┬─────────────────────────────────────┘
                            │ API Request
                            ▼
┌─────────────────────────────────────────────────────────────────┐
│                    ORCHESTRATION LAYER                          │
│         FastAPI Backend   │   PostgreSQL DB   │   Redis Cache   │
└──────┬──────────┬─────────┴──────────┬────────┴────────────────┘
       │          │                    │
       ▼          ▼                    ▼
┌──────────┐ ┌──────────┐      ┌──────────────────────────────────┐
│    M1    │ │    M2    │      │         EXTERNAL APIs            │
│ Target   │ │Generate  │      │  UniProt · RCSB PDB              │
│ Intel    │ │Molecules │      │  ChEMBL  · PubChem               │
└──────────┘ └──────────┘      └──────────────────────────────────┘
       │          │
       ▼          ▼
┌──────────┐ ┌──────────┐ ┌──────────┐
│    M3    │ │    M4    │ │    M5    │
│  ADMET   │ │ Docking  │ │ Report  │
│ Predict  │ │  & Sim   │ │   Gen   │
└──────────┘ └──────────┘ └──────────┘
```

---

## 🔬 The 5-Module Pipeline

<details>
<summary><b>M1 — Target Intelligence Engine</b></summary>

- **Gemini 1.5 Flash** parses your plain-English prompt via NLP
- Queries **UniProt** for protein sequence and functional data
- Queries **STRING DB** for protein-protein interaction networks
- Resolves a **PDB ID** — the 3D structure identifier for the target protein
- Outputs structured target metadata to downstream modules

</details>

<details>
<summary><b>M2 — Generative Molecule Designer</b></summary>

- A **SELFIES VAE** (Variational Autoencoder) generates 100+ novel molecules as SMILES strings
- **RDKit** applies hard chemistry validation filters:
  - ✅ **Lipinski's Rule of Five** — oral bioavailability
  - ✅ **Synthetic Accessibility Score (SAS)** — can it actually be made?
  - ✅ **Valence checks** — is it chemically real?
- Output: chemically valid, drug-like molecular candidates

</details>

<details>
<summary><b>M3 — ADMET Safety Predictor</b></summary>

- **DeepChem** neural networks run on molecular fingerprints (Morgan/ECFP)
- Trained on **FDA-standard benchmark datasets**:
  - 🔴 **Toxicity** — Tox21 dataset (12,000+ compounds, 12 endpoints)
  - 🧠 **Blood-Brain Barrier Penetration (BBBP)** — critical for CNS drugs
  - 💊 **Bioavailability** — oral absorption probability
- Each molecule gets a safety score with per-property probability values

</details>

<details>
<summary><b>M4 — Molecular Docking & Optimisation</b></summary>

- Fetches the target protein's 3D structure from **RCSB PDB**
- Runs **AutoDock Vina** — the gold-standard docking engine (6,000+ citations)
- Performs **atomic-level energy minimisation** over 3D coordinate space
- Calculates **binding affinity in kcal/mol** — lower = stronger binding
- Performs **lead optimisation** — re-ranks and refines the best candidates

</details>

<details>
<summary><b>M5 — Research Report Generator</b></summary>

- **3Dmol.js** renders interactive 3D binding pose visualisations
- **Gemini 1.5 Flash** writes natural language explanations for each result
- **ReportLab** generates a structured, downloadable **PDF report** containing:
  - Ranked candidate molecules with scores
  - ADMET safety tables
  - 3D molecular visualisations
  - AI-written interpretation and methodology

</details>

---

## 🛠️ Tech Stack

| Category | Technology | Purpose |
|----------|-----------|---------|
| **Frontend** | React 18 | Web UI |
| **Backend** | FastAPI | API orchestration |
| **NLP / LLM** | Gemini 1.5 Flash | Target parsing + report writing |
| **Cheminformatics** | RDKit | Chemistry validation (used by Pfizer) |
| **Generative Model** | SELFIES VAE | Novel molecule generation |
| **Safety ML** | DeepChem | ADMET prediction (FDA datasets) |
| **Docking** | AutoDock Vina | Physics-based binding simulation |
| **3D Viz** | 3Dmol.js | Interactive molecular rendering |
| **PDF** | ReportLab | Report generation |
| **Protein DB** | UniProt + RCSB PDB | Target & structure data |
| **Chem DB** | ChEMBL + PubChem | Molecular reference data |
| **Database** | PostgreSQL | Persistence |
| **Cache** | Redis | Performance caching |

---

## 🚀 Installation

### Prerequisites

- Python 3.10+
- Node.js 18+
- Docker (recommended)
- A Google Gemini API key

### Clone the Repository

```bash
git clone https://github.com/hustlr2004/Molgenix.git
cd Molgenix
```

### Backend Setup

```bash
cd backend

# Create virtual environment
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Set environment variables
cp .env.example .env
# Edit .env and add your GEMINI_API_KEY

# Start the backend
uvicorn main:app --reload --port 8000
```

### Frontend Setup

```bash
cd frontend

# Install dependencies
npm install

# Start the development server
npm run dev
```

### Using Docker (Recommended)

```bash
# Copy and configure environment
cp .env.example .env
# Add your GEMINI_API_KEY to .env

# Build and run all services
docker-compose up --build
```

The app will be available at `http://localhost:3000`

---

## 🎯 Usage

1. **Open** the MolGenix web app in your browser
2. **Type** a plain-English description of your biological target

```
Examples:
  "BACE1 inhibitor for Alzheimer's disease"
  "ACE2 receptor blocker for COVID-19"
  "EGFR inhibitor for non-small cell lung cancer"
  "VEGFR2 antagonist for anti-angiogenic therapy"
```

3. **Click Run** — the pipeline executes automatically across all 5 modules
4. **View** results in the interactive dashboard with 3D molecular visualisations
5. **Download** your ranked PDF research report

---

## 🎬 Demo

> **Validated Demo Target:** BACE1 inhibitor for Alzheimer's disease

The live demo runs the full M1 → M5 pipeline and produces a real docking-scored, safety-screened shortlist of candidate molecules in under 5 minutes.

*Demo GIF / screenshots coming soon*

---

## 🤔 Why Not Just Use an LLM?

This is the most important question.

```
❌ Other AI tools:    Prompt → LLM → Response
                      (No chemistry validation. No safety check.
                       No physics. Just plausible-sounding text.)

✅ MolGenix:          Prompt → AI generates
                           → RDKit enforces chemistry laws
                           → DeepChem scores safety (FDA data)
                           → AutoDock Vina runs real physics
                           → Only validated candidates reach you
```

**Every score in MolGenix is traceable:**
- Binding affinity: calculated from real atomic coordinates
- Safety score: inference from an FDA-benchmark-trained neural network
- Drug-likeness: enforced by RDKit, the same library Pfizer uses

No hallucinations. No guesses. Hard science at every layer.

---

## 🗺️ Roadmap

- [x] 5-module pipeline (M1–M5) — MVP complete
- [x] BACE1 Alzheimer's demo validated
- [x] Prompt-to-PDF in under 5 minutes
- [ ] Custom generative model trained on ChEMBL
- [ ] Multi-target support (dual-target inhibitors)
- [ ] Beta REST API with Swagger docs
- [ ] GNINA deep learning docking (second opinion)
- [ ] SaaS subscription tiers for labs
- [ ] GROMACS molecular dynamics for top candidates
- [ ] Wet-lab validation partnerships
- [ ] Patent similarity check (PubChem API)
- [ ] FDA pre-submission report format
- [ ] Proprietary enterprise model

---

## 👥 Team

**Team NCINC** — Built at Hackathon 2025 🥈 2nd Place

---

## 📄 License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.

---

## 🙏 Acknowledgements

- [AutoDock Vina](https://vina.scripps.edu/) — Trott & Olson, Scripps Research Institute
- [RDKit](https://www.rdkit.org/) — Greg Landrum et al.
- [DeepChem](https://deepchem.io/) — Bharath Ramsundar et al.
- [3Dmol.js](https://3dmol.csb.pitt.edu/) — University of Pittsburgh
- [UniProt](https://www.uniprot.org/) — UniProt Consortium
- [RCSB PDB](https://www.rcsb.org/) — Research Collaboratory for Structural Bioinformatics

---

<div align="center">

**MolGenix** · Built by Team NCINC

*Democratising computational drug discovery — one prompt at a time.*

</div>
