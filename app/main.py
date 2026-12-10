"""FastAPI application entrypoint for BillGuard."""

from __future__ import annotations

import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from app.audit_engine import run_deterministic_audit
from app.config import Settings, get_settings
from app.gemini_client import (
    GeminiConfigurationError,
    GeminiServiceError,
    extract_invoice_and_match,
    generate_dispute_messages,
)
from app.samples import get_sample_payload, list_sample_infos
from app.schemas import AuditReportResponse, ReferenceType, SampleScenarioInfo

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

INVOICE_MIME_BY_EXT: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}

REFERENCE_TEXT_EXTS = {".csv", ".txt", ".tsv"}
ALLOWED_REFERENCE_TYPES: set[str] = {"purchase_order", "rate_card", "previous_bill"}

app = FastAPI(
    title="BillGuard",
    description="AI-Powered MSME Procurement & Invoice Leak Auditor",
    version="1.0.0",
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _resolve_mime(upload: UploadFile, allowed_map: dict[str, str], allow_text: bool = False) -> tuple[str, bool]:
    """Validate uploaded file extension/MIME type and return (mime_type, is_text)."""
    filename = (upload.filename or "").strip()
    ext = Path(filename).suffix.lower()
    content_type = (upload.content_type or "").split(";")[0].strip().lower()

    if allow_text and (ext in REFERENCE_TEXT_EXTS or content_type.startswith("text/")):
        return "text/plain", True

    if ext in allowed_map:
        return allowed_map[ext], False

    if content_type in set(allowed_map.values()):
        return content_type, False

    supported = ", ".join(sorted(allowed_map.keys()) + (sorted(REFERENCE_TEXT_EXTS) if allow_text else []))
    raise HTTPException(
        status_code=400,
        detail=f"Unsupported file type for '{filename or 'upload'}'. Supported formats: {supported}.",
    )


async def _read_bounded_upload(upload: UploadFile, max_bytes: int, label: str) -> bytes:
    """Read uploaded file with strict empty and max-size checks."""
    data = await upload.read()
    if not data:
        raise HTTPException(status_code=400, detail=f"Uploaded {label} file is empty.")
    if len(data) > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded {label} exceeds the {max_mb} MB size limit.",
        )
    return data


def _execute_audit_pipeline(
    settings: Settings,
    *,
    invoice_bytes: bytes,
    invoice_mime_type: str,
    invoice_filename: str,
    reference_type: ReferenceType | None,
    reference_bytes: bytes | None,
    reference_mime_type: str | None,
    reference_text: str | None,
    reference_filename: str | None,
) -> AuditReportResponse:
    """Run Stage 1 (Gemini extraction) -> Stage 2 (Decimal audit) -> Stage 3 (Dispute drafting)."""
    started = time.perf_counter()

    extraction, used_model = extract_invoice_and_match(
        settings,
        invoice_bytes=invoice_bytes,
        invoice_mime_type=invoice_mime_type,
        invoice_filename=invoice_filename,
        reference_type=reference_type,
        reference_bytes=reference_bytes,
        reference_mime_type=reference_mime_type,
        reference_text=reference_text,
        reference_filename=reference_filename,
    )

    kpis, audited_lines, findings = run_deterministic_audit(extraction)

    dispute_messages = generate_dispute_messages(
        settings,
        model_name=used_model,
        invoice=extraction.invoice,
        kpis=kpis,
        findings=findings,
    )

    elapsed_ms = int((time.perf_counter() - started) * 1000)

    return AuditReportResponse(
        audit_id=f"AUD-{uuid.uuid4().hex[:8].upper()}",
        model_used=used_model,
        processing_ms=elapsed_ms,
        invoice_metadata=extraction.invoice,
        reference_metadata=extraction.reference,
        kpis=kpis,
        line_items=audited_lines,
        findings=findings,
        dispute_messages=dispute_messages,
    )


@app.get("/", include_in_schema=False)
async def serve_index() -> FileResponse:
    """Serve the BillGuard web interface."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
async def health_check() -> dict[str, object]:
    """Liveness and configuration readiness endpoint for Cloud Run."""
    settings = get_settings()
    return {
        "status": "ok",
        "service": "billguard",
        "gemini_configured": bool(settings.gemini_api_key),
        "model": settings.gemini_model,
    }


@app.get("/api/samples", response_model=list[SampleScenarioInfo])
async def get_samples() -> list[SampleScenarioInfo]:
    """List built-in synthetic scenarios for live demonstration."""
    return list_sample_infos()


@app.get("/api/samples/{sample_id}/invoice")
async def get_sample_invoice_file(sample_id: str) -> Response:
    """Serve synthetic sample invoice image/PDF for user inspection."""
    payload = get_sample_payload(sample_id)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"Unknown sample scenario '{sample_id}'.")
    return Response(
        content=payload.invoice_bytes,
        media_type=payload.invoice_mime_type,
        headers={
            "Content-Disposition": f'inline; filename="{payload.info.invoice_filename}"'
        },
    )


@app.get("/api/samples/{sample_id}/reference")
async def get_sample_reference_file(sample_id: str) -> PlainTextResponse:
    """Serve synthetic sample reference PO/rate card text if present."""
    payload = get_sample_payload(sample_id)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"Unknown sample scenario '{sample_id}'.")
    if not payload.reference_text:
        raise HTTPException(status_code=404, detail="This scenario is a standalone invoice without a reference document.")
    return PlainTextResponse(content=payload.reference_text)


@app.post("/api/audit", response_model=AuditReportResponse)
async def audit_uploaded_invoice(
    invoice_file: UploadFile = File(...),
    reference_type: str | None = Form(None),
    reference_file: UploadFile | None = File(None),
    reference_text: str | None = Form(None),
) -> AuditReportResponse:
    """Audit an uploaded supplier invoice against an optional PO, rate card, or prior bill."""
    settings = get_settings()

    invoice_mime, _ = _resolve_mime(invoice_file, INVOICE_MIME_BY_EXT, allow_text=False)
    invoice_bytes = await _read_bounded_upload(invoice_file, settings.max_upload_bytes, "invoice")

    normalized_ref_type: ReferenceType | None = None
    if reference_type and reference_type.strip():
        clean_rt = reference_type.strip().lower()
        if clean_rt not in ALLOWED_REFERENCE_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid reference_type '{reference_type}'. Must be purchase_order, rate_card, or previous_bill.",
            )
        normalized_ref_type = clean_rt  # type: ignore[assignment]

    ref_bytes: bytes | None = None
    ref_mime: str | None = None
    ref_filename: str | None = None
    combined_ref_text = (reference_text or "").strip() or None

    if reference_file is not None and (reference_file.filename or "").strip():
        resolved_mime, is_text = _resolve_mime(reference_file, INVOICE_MIME_BY_EXT, allow_text=True)
        raw_ref = await _read_bounded_upload(reference_file, settings.max_upload_bytes, "reference document")
        ref_filename = reference_file.filename
        if is_text:
            decoded_text = raw_ref.decode("utf-8", errors="replace").strip()
            combined_ref_text = (
                f"{decoded_text}\n\n{combined_ref_text}" if combined_ref_text else decoded_text
            )
        else:
            ref_bytes = raw_ref
            ref_mime = resolved_mime

    if (ref_bytes is not None or combined_ref_text is not None) and normalized_ref_type is None:
        normalized_ref_type = "purchase_order"

    try:
        return await run_in_threadpool(
            _execute_audit_pipeline,
            settings,
            invoice_bytes=invoice_bytes,
            invoice_mime_type=invoice_mime,
            invoice_filename=invoice_file.filename or "invoice",
            reference_type=normalized_ref_type,
            reference_bytes=ref_bytes,
            reference_mime_type=ref_mime,
            reference_text=combined_ref_text,
            reference_filename=ref_filename,
        )
    except GeminiConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GeminiServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/audit/sample/{sample_id}", response_model=AuditReportResponse)
async def audit_sample_scenario(sample_id: str) -> AuditReportResponse:
    """Execute live Gemini + Python audit on one of the 3 built-in synthetic scenarios."""
    payload = get_sample_payload(sample_id)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"Unknown sample scenario '{sample_id}'.")

    settings = get_settings()
    try:
        return await run_in_threadpool(
            _execute_audit_pipeline,
            settings,
            invoice_bytes=payload.invoice_bytes,
            invoice_mime_type=payload.invoice_mime_type,
            invoice_filename=payload.info.invoice_filename,
            reference_type=payload.info.reference_type,
            reference_bytes=None,
            reference_mime_type=None,
            reference_text=payload.reference_text,
            reference_filename=payload.info.reference_filename,
        )
    except GeminiConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GeminiServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
