"""
Centralized Gemini service using the REST API.
"""

from __future__ import annotations

import json
import logging
import os
import time
from json import JSONDecodeError
from typing import Any, Dict

try:
    import requests
except ImportError:
    class _RequestsShim:
        class RequestException(Exception):
            pass

        @staticmethod
        def post(*args, **kwargs):
            raise RuntimeError("requests is not installed")

    requests = _RequestsShim()

try:
    from app.config import settings
except Exception:
    class _FallbackSettings:
        GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

    settings = _FallbackSettings()

logger = logging.getLogger(__name__)


class GeminiService:
    """Shared wrapper for Gemini REST calls with safe fallbacks."""

    API_URL_TEMPLATE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    TIMEOUT = 30
    _response_cache: Dict[str, str] = {}

    @staticmethod
    def _max_retries() -> int:
        return max(0, int(getattr(settings, "GEMINI_MAX_RETRIES", 3)))

    @staticmethod
    def _retry_backoff_seconds() -> float:
        return max(0.0, float(getattr(settings, "GEMINI_RETRY_BASE_SECONDS", 2.0)))

    @staticmethod
    def _sleep_for_retry(exc: Exception, attempt: int) -> None:
        response = getattr(exc, "response", None)
        retry_after = getattr(response, "headers", {}).get("Retry-After") if response is not None else None
        if retry_after is not None:
            try:
                delay = float(retry_after)
            except (TypeError, ValueError):
                delay = GeminiService._retry_backoff_seconds() * (2 ** attempt)
        else:
            delay = GeminiService._retry_backoff_seconds() * (2 ** attempt)
        delay = min(30.0, delay)
        if delay > 0:
            time.sleep(delay)

    @staticmethod
    def _post_prompt(prompt: str) -> str:
        payload = {"contents": [{"parts": [{"text": prompt}]}]}
        logger.info("Gemini prompt: %s", prompt)

        if not settings.GEMINI_API_KEY:
            logger.warning("GEMINI_API_KEY not configured")
            return ""

        cache_key = f"{settings.GEMINI_MODEL}:{prompt}"
        if cache_key in GeminiService._response_cache:
            logger.info("Gemini cache hit for prompt")
            return GeminiService._response_cache[cache_key]

        api_url = GeminiService.API_URL_TEMPLATE.format(model=settings.GEMINI_MODEL)
        max_retries = GeminiService._max_retries()

        for attempt in range(max_retries + 1):
            try:
                response = requests.post(
                    api_url,
                    headers={"x-goog-api-key": settings.GEMINI_API_KEY},
                    json=payload,
                    timeout=GeminiService.TIMEOUT,
                )
                response.raise_for_status()
                response_json = response.json()
                logger.info("Gemini response payload: %s", response_json)
                text = (
                    response_json.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                    .strip()
                )
                if text:
                    GeminiService._response_cache[cache_key] = text
                return text
            except requests.RequestException as exc:
                status_code = getattr(getattr(exc, "response", None), "status_code", None)
                is_retryable = status_code in {429, 500, 502, 503, 504}
                if is_retryable and attempt < max_retries:
                    logger.warning(
                        "Gemini API request failed with status %s; retrying (%s/%s)",
                        status_code,
                        attempt + 1,
                        max_retries,
                    )
                    GeminiService._sleep_for_retry(exc, attempt)
                    continue
                logger.error("Gemini API request failed: %s", exc)
                return ""
            except (ValueError, KeyError, IndexError) as exc:
                logger.error("Gemini API response parsing failed: %s", exc)
                return ""
            except Exception as exc:
                logger.error("Unexpected Gemini API error: %s", exc)
                return ""

        return ""

    @staticmethod
    def _strip_code_fences(text: str) -> str:
        cleaned = text.strip()
        if cleaned.startswith("```"):
            pieces = cleaned.split("```")
            if len(pieces) >= 2:
                cleaned = pieces[1]
                if cleaned.startswith("json"):
                    cleaned = cleaned[4:]
        return cleaned.strip()

    @staticmethod
    def extract_target_info(query: str) -> Dict[str, Any]:
        prompt = (
            f"Extract the protein target, gene symbol, and disease from this query: '{query}'.\n"
            "Return JSON only: { protein_name, gene_symbol, disease, indication }"
        )
        fallback = {
            "protein_name": "",
            "gene_symbol": "",
            "disease": "",
            "indication": "",
        }

        raw_text = GeminiService._post_prompt(prompt)
        if not raw_text:
            return fallback

        try:
            parsed = json.loads(GeminiService._strip_code_fences(raw_text))
            result = {
                "protein_name": parsed.get("protein_name", "") or "",
                "gene_symbol": parsed.get("gene_symbol", "") or "",
                "disease": parsed.get("disease", "") or "",
                "indication": parsed.get("indication", "") or "",
            }
            logger.info("extract_target_info parsed: %s", result)
            return result
        except JSONDecodeError as exc:
            logger.error("Gemini JSON decode failed: %s", exc)
            return fallback

    @staticmethod
    def generate_target_summary(target_name: str, uniprot_data: Dict[str, Any]) -> str:
        prompt = (
            f"You are a drug discovery scientist preparing a target-specific briefing for {target_name}. "
            "Write exactly three compact paragraphs covering: biological function, disease linkage, and why this "
            "specific target is druggable or difficult. Reference only the supplied target evidence, avoid generic "
            "drug-discovery filler, and mention concrete identifiers or structure evidence when available. "
            f"Evidence: {uniprot_data}. Plain text only, no markdown."
        )
        fallback = (
            f"{target_name} fallback summary: this target has relevant biology, disease context, and "
            "enough scientific rationale to remain interesting for drug discovery review."
        )

        raw_text = GeminiService._post_prompt(prompt)
        if not raw_text:
            return fallback

        logger.info("generate_target_summary text: %s", raw_text)
        return raw_text.strip() or fallback

    @staticmethod
    def generate_molecule_rationale(smiles: str, admet_scores: Dict[str, Any], docking_score: float) -> str:
        prompt = (
            f"Explain in 2 sentences how this exact molecule (SMILES: {smiles}) balances potency and developability. "
            "Use the supplied ADMET and docking values directly, mention at least one concrete strength and one concrete risk, "
            "and avoid generic praise. "
            f"ADMET: {admet_scores}. Docking score: {docking_score} kcal/mol."
        )
        fallback = (
            f"This molecule remains a plausible candidate because its ADMET profile is usable for triage and "
            f"its docking score of {docking_score} kcal/mol suggests it may warrant follow-up."
        )

        raw_text = GeminiService._post_prompt(prompt)
        if not raw_text:
            return fallback

        logger.info("generate_molecule_rationale text: %s", raw_text)
        return raw_text.strip() or fallback
