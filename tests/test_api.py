"""FastAPI endpoint and integration tests for BillGuard."""

from __future__ import annotations

from fastapi.testclient import TestClient

import app.main as main_module
from app.gemini_client import GeminiServiceError
from app.main import app
from app.schemas import (
    DisputeMessages,
    DocumentAnalysisExtraction,
    ExtractedInvoice,
    ExtractedLineItem,
    ExtractedReferenceDoc,
    ExtractedReferenceItem,
    SemanticLineMatch,
)

client = TestClient(app)


def test_index_and_health_endpoints() -> None:
    home = client.get("/")
    assert home.status_code == 200
    assert "BillGuard" in home.text

    health = client.get("/api/health")
    assert health.status_code == 200
    payload = health.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "billguard"
    assert "gemini_configured" in payload
    assert "gemini_api_key" not in payload


def test_samples_metadata_and_synthetic_document_generation() -> None:
    res = client.get("/api/samples")
    assert res.status_code == 200
    samples = res.json()
    assert len(samples) == 3

    for s in samples:
        inv_resp = client.get(f"/api/samples/{s['id']}/invoice")
        assert inv_resp.status_code == 200
        assert len(inv_resp.content) > 2000
        if s["invoice_filename"].endswith(".pdf"):
            assert inv_resp.headers["content-type"].startswith("application/pdf")
            assert inv_resp.content.startswith(b"%PDF")
        else:
            assert inv_resp.headers["content-type"].startswith("image/png")
            assert inv_resp.content.startswith(b"\x89PNG")


def test_upload_validation_rejects_bad_extensions_and_empty_files() -> None:
    bad_ext = client.post(
        "/api/audit",
        files={"invoice_file": ("script.exe", b"mz...", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400
    assert "Unsupported file type" in bad_ext.json()["detail"]

    empty_file = client.post(
        "/api/audit",
        files={"invoice_file": ("bill.png", b"", "image/png")},
    )
    assert empty_file.status_code == 400
    assert "empty" in empty_file.json()["detail"].lower()

    bad_ref_type = client.post(
        "/api/audit",
        files={"invoice_file": ("bill.png", b"\x89PNG\r\n\x1a\n1234", "image/png")},
        data={"reference_type": "unknown_doc"},
    )
    assert bad_ref_type.status_code == 400


def test_missing_api_key_returns_503_instead_of_fake_results(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    res = client.post("/api/audit/sample/po_leak_audit")
    assert res.status_code == 503
    assert "GEMINI_API_KEY" in res.json()["detail"]


def test_gemini_failure_surfaces_meaningful_502_error(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-dummy-key")

    def boom(*args, **kwargs):
        raise GeminiServiceError("Upstream quota exhausted")

    monkeypatch.setattr(main_module, "extract_invoice_and_match", boom)

    res = client.post("/api/audit/sample/po_leak_audit")
    assert res.status_code == 502
    assert "Upstream quota exhausted" in res.json()["detail"]


def test_gemini_fallback_on_503_high_demand() -> None:
    from google.genai import errors as genai_errors
    from google.genai import types
    from app.gemini_client import _call_with_model_fallback

    class FakeModels:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def generate_content(self, *, model: str, contents, config):
            self.calls.append(model)
            if model == "gemini-flash-latest":
                raise genai_errors.APIError(
                    503,
                    {"error": {"code": 503, "message": "This model is currently experiencing high demand.", "status": "UNAVAILABLE"}},
                )
            return types.GenerateContentResponse()

    class FakeClient:
        def __init__(self) -> None:
            self.models = FakeModels()

    fake = FakeClient()
    _, used = _call_with_model_fallback(
        fake,  # type: ignore[arg-type]
        ["gemini-flash-latest", "gemini-2.5-flash"],
        ["hello"],
        types.GenerateContentConfig(),
    )
    assert used == "gemini-2.5-flash"
    assert fake.models.calls == ["gemini-flash-latest", "gemini-2.5-flash"]


def test_full_upload_pipeline_with_stubbed_gemini_and_real_decimal_audit(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-dummy-key")

    def fake_extract(*args, **kwargs):
        extraction = DocumentAnalysisExtraction(
            invoice=ExtractedInvoice(
                vendor_name="Apex Electrical Supplies",
                vendor_tax_id="29AABCA1234F1Z5",
                invoice_number="INV-4418",
                invoice_date="2026-11-28",
                due_date="2026-12-13",
                currency="INR",
                currency_symbol="₹",
                line_totals_include_tax="exclusive",
                line_items=[
                    ExtractedLineItem(
                        line_index=1,
                        description="Cu-Tube 10mm Grade A",
                        quantity=20,
                        unit="mtr",
                        unit_price=485.0,
                        line_total=9700.0,
                        source_evidence="1 Cu-Tube 10mm Grade A 20 mtr 485.00 9700.00",
                    )
                ],
                stated_subtotal=9700.0,
                stated_tax_rate_percent=18.0,
                stated_tax_total=1746.0,
                stated_grand_total=11446.0,
            ),
            reference=ExtractedReferenceDoc(
                reference_type="purchase_order",
                reference_number="PO-8821",
                items=[
                    ExtractedReferenceItem(
                        ref_index=1,
                        description="10mm Copper Pipe",
                        quantity=20,
                        unit="mtr",
                        unit_price=420.0,
                        source_evidence="10mm Copper Pipe 20 mtr @ 420.00",
                    )
                ],
            ),
            semantic_matches=[
                SemanticLineMatch(
                    invoice_line_index=1,
                    matched_ref_index=1,
                    match_confidence="high",
                    unit_match_status="exact_match",
                    needs_human_verification=False,
                    match_reasoning="Both refer to 10mm copper tubing in meters.",
                )
            ],
        )
        return extraction, "gemini-flash-latest"

    def fake_dispute(*args, **kwargs):
        return DisputeMessages(
            executive_summary="Verified ₹1,300.00 rate overcharge on INV-4418 vs PO-8821.",
            whatsapp_message="Hi Apex team, please review INV-4418: Line 1 billed at ₹485/mtr vs PO-8821 rate ₹420/mtr (₹1,300.00 difference).",
            email_subject="Credit Note Request — Invoice INV-4418 (PO-8821)",
            email_body="Dear Apex Electrical Supplies,\n\nPlease issue a credit note for ₹1,300.00 on INV-4418.",
        )

    monkeypatch.setattr(main_module, "extract_invoice_and_match", fake_extract)
    monkeypatch.setattr(main_module, "generate_dispute_messages", fake_dispute)

    res = client.post(
        "/api/audit",
        files={"invoice_file": ("invoice.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
        data={"reference_type": "purchase_order", "reference_text": "10mm Copper Pipe 20 mtr @ 420"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["model_used"] == "gemini-flash-latest"
    assert body["kpis"]["verified_overcharge_total"] == "1300.00"
    assert body["kpis"]["overall_status"] == "DISCREPANCIES_FOUND"
    assert body["line_items"][0]["matched_ref_description"] == "10mm Copper Pipe"
