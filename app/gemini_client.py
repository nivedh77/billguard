"""Official Google GenAI SDK integration for BillGuard.

Uses Gemini Flash multimodal vision/document extraction with strict Pydantic
structured outputs. All arithmetic and discrepancy math are explicitly delegated
to app.audit_engine (Python Decimal).
"""

from __future__ import annotations

import json
import time
from typing import Sequence

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.config import Settings
from app.schemas import (
    AuditFinding,
    AuditKpis,
    DisputeMessages,
    DocumentAnalysisExtraction,
    ExtractedInvoice,
    ReferenceType,
)


class GeminiConfigurationError(RuntimeError):
    """Raised when the Gemini API key or configuration is missing."""


class GeminiServiceError(RuntimeError):
    """Raised when live Gemini API processing fails."""


EXTRACTION_SYSTEM_INSTRUCTION = """You are a forensic procurement document extraction engine for MSMEs.
Your ONLY job is to accurately extract printed facts from a supplier invoice (and optional reference document) and propose semantic item matches.

CRITICAL SAFETY RULES:
1. NEVER perform arithmetic corrections or calculate missing totals. Extract numbers strictly as printed on the document.
2. NEVER invent unit conversions (for example, never assume 1 Box = 10 Pcs or 1 Kg = 1000g). If the invoice unit differs from the reference unit, set unit_match_status="different_units" and needs_human_verification=true.
3. Whenever a reference document is provided, you MUST populate semantic_matches with one entry per invoice line_item, matching invoice_line_index to the exact line_index and matched_ref_index to the exact ref_index. Actively match synonymous or abbreviated vendor product names (e.g. "Cu-Tube 10mm" <-> "10mm Copper Pipe", "SMPS Driver 24W" <-> "LED Driver 24W").
4. If a semantic product match between the invoice and reference document is ambiguous or partial, set match_confidence="medium" or "low" and needs_human_verification=true.
5. When a PO/rate card states "Authorized Additional Charges: None" or lists no approved surcharges, set authorized_additional_charges=[].
6. For every extracted line item and additional charge, include a concise verbatim source_evidence snippet from the document.
7. Do NOT duplicate the same surcharge inside both line_items and additional_charges: put table rows in line_items (setting is_surcharge_or_fee=true if it is freight/handling/packing/misc fee) and footer/summary fees in additional_charges.
8. Only include fields in missing_or_illegible_fields if they are expected compliance fields visibly blank, smudged, or marked "Not Printed"/"Not Specified" (do NOT list po_reference_number on standalone invoices without a PO section).
9. Do NOT report arithmetic, tax math, or duplicate-row findings inside contextual_observations (Python verifies all calculations deterministically). Reserve contextual_observations strictly for visual/qualitative cues such as handwritten alterations, cropped scans, or payment-term shifts.
"""

DISPUTE_SYSTEM_INSTRUCTION = """You are an MSME accounts-payable specialist drafting polite, firm, evidence-backed supplier communication.
STRICT GROUNDING RULES:
1. Use ONLY the verified invoice metadata, verified financial figures, and specific findings provided in the input JSON.
2. NEVER invent extra charges, recalculate numbers, or assert unverified AI assumptions as confirmed errors.
3. Clearly separate (a) verified billing/PO discrepancies requiring a credit note or revised invoice from (b) uncertain items requiring supplier clarification/confirmation.
4. Keep the WhatsApp message concise (under 140 words) and scannable; make the email structured and professional.
"""


def _build_client(settings: Settings) -> genai.Client:
    if not settings.gemini_api_key:
        raise GeminiConfigurationError(
            "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY in your environment "
            "or Cloud Run service configuration to enable live AI auditing."
        )
    return genai.Client(
        api_key=settings.gemini_api_key,
        http_options=types.HttpOptions(
            timeout=45_000,
            retry_options=types.HttpRetryOptions(
                attempts=1,
            ),
        ),
    )


# Short in-memory cooldown for models returning 404/503/429 so repeated requests stay fast.
_UNHEALTHY_MODELS: dict[str, float] = {}
_MODEL_COOLDOWN_SECONDS = 300.0


def _model_candidates(primary_model: str) -> list[str]:
    """Return ordered Flash model candidates, deprioritizing recently unhealthy models."""
    ordered = [
        primary_model,
        "gemini-flash-lite-latest",
        "gemini-3-flash-preview",
        "gemini-3.5-flash",
    ]
    seen: set[str] = set()
    unique: list[str] = []
    for m in ordered:
        if m and m not in seen:
            seen.add(m)
            unique.append(m)

    now = time.monotonic()
    healthy = [m for m in unique if _UNHEALTHY_MODELS.get(m, 0.0) <= now]
    cooling = [m for m in unique if _UNHEALTHY_MODELS.get(m, 0.0) > now]
    return (healthy + cooling)[:3]


def _config_for_model(
    base_config: types.GenerateContentConfig,
    model_name: str,
    thinking_level: types.ThinkingLevel | None,
) -> types.GenerateContentConfig:
    """Attach bounded thinking_level for Gemini 3 models to keep latency low."""
    if thinking_level is not None and "gemini-3" in model_name and "lite" not in model_name:
        return base_config.model_copy(
            update={"thinking_config": types.ThinkingConfig(thinking_level=thinking_level)}
        )
    return base_config


def _is_fallback_eligible(exc: Exception) -> bool:
    """Return True if an API/network error warrants trying the next Flash model candidate."""
    code = getattr(exc, "code", None)
    if code in {404, 429, 500, 503, 504}:
        return True
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "not found",
            "is not supported for generatecontent",
            "unavailable",
            "high demand",
            "overloaded",
            "resource_exhausted",
            "rate limit",
            "timed out",
            "timeout",
            "deadline",
        )
    )


def _call_with_model_fallback(
    client: genai.Client,
    models: Sequence[str],
    contents: list[object],
    config: types.GenerateContentConfig,
    thinking_level: types.ThinkingLevel | None = None,
) -> tuple[types.GenerateContentResponse, str]:
    """Invoke Gemini API, falling back immediately on 404, 429/503, or timeout without infinite retries."""
    errors_seen: list[str] = []
    for idx, model_name in enumerate(models):
        effective_config = _config_for_model(config, model_name, thinking_level)
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=effective_config,
            )
            _UNHEALTHY_MODELS.pop(model_name, None)
            return response, model_name
        except genai_errors.APIError as exc:
            # If thinking_config was rejected by a specific model variant, retry once without it.
            if getattr(exc, "code", None) == 400 and effective_config.thinking_config is not None:
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=config,
                    )
                    _UNHEALTHY_MODELS.pop(model_name, None)
                    return response, model_name
                except genai_errors.APIError as retry_exc:
                    exc = retry_exc
            errors_seen.append(f"{model_name}: {exc}")
            if _is_fallback_eligible(exc) and idx < len(models) - 1:
                _UNHEALTHY_MODELS[model_name] = time.monotonic() + _MODEL_COOLDOWN_SECONDS
                continue
            raise GeminiServiceError(f"Gemini API error ({' | '.join(errors_seen)})") from exc
        except Exception as exc:
            errors_seen.append(f"{model_name}: {type(exc).__name__}: {exc}")
            if _is_fallback_eligible(exc) and idx < len(models) - 1:
                _UNHEALTHY_MODELS[model_name] = time.monotonic() + _MODEL_COOLDOWN_SECONDS
                continue
            raise GeminiServiceError(f"Gemini communication failure ({' | '.join(errors_seen)})") from exc

    raise GeminiServiceError(f"All Gemini Flash candidates failed ({' | '.join(errors_seen)})")


def extract_invoice_and_match(
    settings: Settings,
    *,
    invoice_bytes: bytes,
    invoice_mime_type: str,
    invoice_filename: str,
    reference_type: ReferenceType | None = None,
    reference_bytes: bytes | None = None,
    reference_mime_type: str | None = None,
    reference_text: str | None = None,
    reference_filename: str | None = None,
) -> tuple[DocumentAnalysisExtraction, str]:
    """Extract structured invoice data and semantic PO/rate-card matches via Gemini."""
    client = _build_client(settings)

    prompt_parts: list[str] = [
        f"Analyze the attached supplier invoice file ('{invoice_filename}').",
        "Extract every line item, tax field, surcharge, and metadata field verbatim.",
    ]

    contents: list[object] = []

    if reference_bytes is not None and reference_mime_type is not None:
        ref_label = (reference_type or "purchase_order").replace("_", " ")
        prompt_parts.append(
            f"A reference {ref_label} file ('{reference_filename or 'reference'}') is also attached. "
            f"Set reference.reference_type='{reference_type or 'purchase_order'}', extract its items, "
            "and populate semantic_matches aligning each invoice line_index to the matching ref_index."
        )
    elif reference_text and reference_text.strip():
        ref_label = (reference_type or "purchase_order").replace("_", " ")
        prompt_parts.append(
            f"A reference {ref_label} is provided below as text/CSV. "
            f"Set reference.reference_type='{reference_type or 'purchase_order'}', parse its items, "
            "and populate semantic_matches aligning each invoice line_index to the matching ref_index.\n\n"
            f"--- REFERENCE {ref_label.upper()} ---\n{reference_text.strip()}\n--- END REFERENCE ---"
        )
    else:
        prompt_parts.append(
            "No reference Purchase Order or Rate Card was provided. Set reference=null and semantic_matches=[]."
        )

    contents.append("\n\n".join(prompt_parts))
    contents.append(types.Part.from_bytes(data=invoice_bytes, mime_type=invoice_mime_type))

    if reference_bytes is not None and reference_mime_type is not None:
        contents.append(types.Part.from_bytes(data=reference_bytes, mime_type=reference_mime_type))

    config = types.GenerateContentConfig(
        system_instruction=EXTRACTION_SYSTEM_INSTRUCTION,
        temperature=0.0,
        response_mime_type="application/json",
        response_schema=DocumentAnalysisExtraction,
    )

    response, used_model = _call_with_model_fallback(
        client,
        _model_candidates(settings.gemini_model),
        contents,
        config,
        thinking_level=types.ThinkingLevel.LOW,
    )

    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, DocumentAnalysisExtraction):
        return parsed, used_model

    # Fallback parse if SDK returned raw JSON text
    raw_text = getattr(response, "text", None)
    if raw_text:
        try:
            return DocumentAnalysisExtraction.model_validate_json(raw_text), used_model
        except Exception as exc:
            raise GeminiServiceError(f"Gemini returned invalid structured payload: {exc}") from exc

    raise GeminiServiceError("Gemini returned an empty response during document extraction.")


def generate_dispute_messages(
    settings: Settings,
    *,
    model_name: str,
    invoice: ExtractedInvoice,
    kpis: AuditKpis,
    findings: list[AuditFinding],
) -> DisputeMessages:
    """Draft evidence-backed WhatsApp & email dispute notices grounded in Python audit findings."""
    if kpis.overall_status == "VERIFIED_CLEAN" and not any(
        f.severity in {"critical", "high", "medium", "low"} for f in findings
    ):
        inv_ref = invoice.invoice_number or "this invoice"
        vendor = invoice.vendor_name or "Supplier"
        total_fmt = f"{kpis.currency_symbol}{kpis.total_billed}" if kpis.currency_symbol else f"{kpis.currency} {kpis.total_billed}"
        return DisputeMessages(
            executive_summary=(
                f"Invoice {inv_ref} from {vendor} ({total_fmt}) passed all deterministic arithmetic, "
                "tax, completeness, and reference price/quantity checks with zero verified discrepancies."
            ),
            whatsapp_message=(
                f"Hi {vendor} team, we have verified invoice {inv_ref} ({total_fmt}). "
                "All line items, rates, and taxes match our records and it is cleared for payment processing. Thank you!"
            ),
            email_subject=f"Invoice {inv_ref} Verified for Payment Approval",
            email_body=(
                f"Dear {vendor} Billing Team,\n\n"
                f"We have completed verification of Invoice {inv_ref} for {total_fmt}. "
                "All billed quantities, unit rates, calculations, and tax details match our records.\n\n"
                "This invoice has been approved for scheduled payment.\n\nBest regards,\nAccounts Payable"
            ),
        )

    client = _build_client(settings)

    verified_findings = [
        f.model_dump()
        for f in findings
        if not f.requires_human_verification and f.severity != "info"
    ]
    verification_findings = [
        f.model_dump()
        for f in findings
        if f.requires_human_verification and f.severity != "info"
    ]

    audit_context = {
        "vendor_name": invoice.vendor_name or "Supplier",
        "invoice_number": invoice.invoice_number or "Unspecified",
        "invoice_date": invoice.invoice_date or "Unspecified",
        "po_reference_number": invoice.po_reference_number,
        "currency": kpis.currency,
        "currency_symbol": kpis.currency_symbol,
        "total_billed": kpis.total_billed,
        "verified_expected_total": kpis.verified_expected_total,
        "verified_overcharge_total": kpis.verified_overcharge_total,
        "potential_exposure_total": kpis.potential_exposure_total,
        "overall_status": kpis.overall_status,
        "verified_discrepancies": verified_findings,
        "items_needing_clarification": verification_findings,
    }

    prompt = (
        "Generate an executive summary and ready-to-send supplier dispute/clarification messages "
        "based strictly on this verified deterministic audit summary:\n\n"
        + json.dumps(audit_context, indent=2)
    )

    config = types.GenerateContentConfig(
        system_instruction=DISPUTE_SYSTEM_INSTRUCTION,
        temperature=0.2,
        response_mime_type="application/json",
        response_schema=DisputeMessages,
    )

    response, _ = _call_with_model_fallback(
        client,
        _model_candidates(model_name),
        [prompt],
        config,
        thinking_level=types.ThinkingLevel.MINIMAL,
    )

    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, DisputeMessages):
        return parsed

    raw_text = getattr(response, "text", None)
    if raw_text:
        try:
            return DisputeMessages.model_validate_json(raw_text)
        except Exception as exc:
            raise GeminiServiceError(f"Gemini returned invalid dispute message payload: {exc}") from exc

    raise GeminiServiceError("Gemini returned an empty response while drafting supplier messages.")
