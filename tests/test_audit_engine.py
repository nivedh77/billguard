"""Unit tests for the deterministic Python Decimal audit engine."""

from __future__ import annotations

from app.audit_engine import normalize_unit, run_deterministic_audit, to_decimal
from app.schemas import (
    ContextualObservation,
    DocumentAnalysisExtraction,
    ExtractedAdditionalCharge,
    ExtractedInvoice,
    ExtractedLineItem,
    ExtractedReferenceDoc,
    ExtractedReferenceItem,
    SemanticLineMatch,
)


def _base_invoice(**overrides) -> ExtractedInvoice:
    defaults = dict(
        vendor_name="Acme Supplies Ltd",
        vendor_tax_id="29AABCA1234F1Z5",
        invoice_number="INV-1001",
        invoice_date="2026-12-01",
        due_date="2026-12-16",
        payment_terms="Net 15",
        currency="INR",
        currency_symbol="₹",
        line_totals_include_tax="exclusive",
        line_items=[],
        additional_charges=[],
        stated_subtotal=None,
        stated_discount_total=None,
        stated_tax_rate_percent=None,
        stated_tax_total=None,
        stated_cgst=None,
        stated_sgst=None,
        stated_igst=None,
        stated_grand_total=None,
    )
    defaults.update(overrides)
    return ExtractedInvoice(**defaults)


def test_clean_invoice_vs_rate_card_passes_with_zero_risk() -> None:
    inv = _base_invoice(
        line_items=[
            ExtractedLineItem(
                line_index=1,
                description="Product Catalog Brochure",
                quantity=200,
                unit="pcs",
                unit_price=45.0,
                tax_rate_percent=12.0,
                tax_amount=1080.0,
                line_total=9000.0,
                source_evidence="1 Product Catalog Brochure 200 pcs 45.00 1,080.00 9,000.00",
            ),
            ExtractedLineItem(
                line_index=2,
                description="QR Packaging Stickers",
                quantity=1000,
                unit="pieces",
                unit_price=2.5,
                tax_rate_percent=12.0,
                tax_amount=300.0,
                line_total=2500.0,
                source_evidence="2 QR Packaging Stickers 1000 pieces 2.50 300.00 2,500.00",
            ),
        ],
        additional_charges=[
            ExtractedAdditionalCharge(
                label="Standard Courier",
                amount=250.0,
                tax_rate_percent=12.0,
                tax_amount=30.0,
                source_evidence="Standard Courier ₹250.00 Tax ₹30.00",
            )
        ],
        stated_subtotal=11500.0,
        stated_cgst=705.0,
        stated_sgst=705.0,
        stated_tax_total=1410.0,
        stated_grand_total=13160.0,
    )
    ref = ExtractedReferenceDoc(
        reference_type="rate_card",
        reference_number="RC-2026",
        authorized_additional_charges=["Standard Courier"],
        items=[
            ExtractedReferenceItem(
                ref_index=1,
                description="Catalog Brochure",
                unit="pcs",
                unit_price=45.0,
                source_evidence="Catalog Brochure pcs 45.00",
            ),
            ExtractedReferenceItem(
                ref_index=2,
                description="QR Stickers",
                unit="pcs",
                unit_price=2.5,
                source_evidence="QR Stickers pcs 2.50",
            ),
        ],
    )
    matches = [
        SemanticLineMatch(
            invoice_line_index=1,
            matched_ref_index=1,
            match_confidence="high",
            unit_match_status="exact_match",
            needs_human_verification=False,
            match_reasoning="Exact item and unit match",
        ),
        SemanticLineMatch(
            invoice_line_index=2,
            matched_ref_index=2,
            match_confidence="high",
            unit_match_status="exact_match",
            needs_human_verification=False,
            match_reasoning="pcs and pieces are identical units",
        ),
    ]

    kpis, lines, findings = run_deterministic_audit(
        DocumentAnalysisExtraction(invoice=inv, reference=ref, semantic_matches=matches)
    )

    assert kpis.overall_status == "VERIFIED_CLEAN"
    assert kpis.verified_overcharge_total == "0.00"
    assert kpis.potential_exposure_total == "0.00"
    assert kpis.risk_score == 0
    assert all(line.status == "pass" for line in lines)
    assert findings == []


def test_po_price_and_qty_overcharge_partitioned_without_double_counting() -> None:
    # PO: Qty 10 @ 100 = 1000. Invoice: Qty 12 @ 110 = 1320 (plus row math error +80 -> printed 1400)
    # Total discrepancy = (110-100)*10 + (12-10)*110 + 80 = 100 + 220 + 80 = 400
    inv = _base_invoice(
        line_items=[
            ExtractedLineItem(
                line_index=1,
                description="Cu-Tube 10mm",
                quantity=12,
                unit="mtr",
                unit_price=110.0,
                line_total=1400.0,  # Should be 1320.00 (+80 math padding)
                source_evidence="Cu-Tube 10mm 12 mtr @ 110.00 = 1400.00",
            )
        ],
        stated_subtotal=1400.0,
        stated_grand_total=1400.0,
    )
    ref = ExtractedReferenceDoc(
        reference_type="purchase_order",
        reference_number="PO-10",
        items=[
            ExtractedReferenceItem(
                ref_index=1,
                description="10mm Copper Pipe",
                quantity=10,
                unit="mtr",
                unit_price=100.0,
                source_evidence="10mm Copper Pipe 10 mtr @ 100.00",
            )
        ],
    )
    matches = [
        SemanticLineMatch(
            invoice_line_index=1,
            matched_ref_index=1,
            match_confidence="high",
            unit_match_status="exact_match",
            needs_human_verification=False,
            match_reasoning="Same copper pipe in mtr",
        )
    ]

    kpis, lines, findings = run_deterministic_audit(
        DocumentAnalysisExtraction(invoice=inv, reference=ref, semantic_matches=matches)
    )

    assert kpis.overall_status == "DISCREPANCIES_FOUND"
    assert kpis.verified_overcharge_total == "400.00"
    assert kpis.verified_expected_total == "1000.00"
    assert lines[0].verified_overcharge == "400.00"
    cats = {f.category for f in findings}
    assert {"arithmetic_error", "price_discrepancy", "quantity_discrepancy"}.issubset(cats)


def test_unit_mismatch_never_invents_conversion_and_flags_human_check() -> None:
    # Even if Gemini mistakenly reported exact_match, Python checks normalized units (pkt != box).
    inv = _base_invoice(
        line_items=[
            ExtractedLineItem(
                line_index=1,
                description="Cable Tie Heavy Duty",
                quantity=10,
                unit="pkt",
                unit_price=180.0,
                line_total=1800.0,
                source_evidence="Cable Tie Heavy Duty 10 pkt @ 180.00 = 1800.00",
            )
        ],
        stated_subtotal=1800.0,
        stated_grand_total=1800.0,
    )
    ref = ExtractedReferenceDoc(
        reference_type="purchase_order",
        reference_number="PO-22",
        items=[
            ExtractedReferenceItem(
                ref_index=1,
                description="Heavy Duty Cable Ties",
                quantity=2,
                unit="box",
                unit_price=850.0,
                source_evidence="Heavy Duty Cable Ties 2 box @ 850.00",
            )
        ],
    )
    matches = [
        SemanticLineMatch(
            invoice_line_index=1,
            matched_ref_index=1,
            match_confidence="high",
            unit_match_status="exact_match",  # Deliberately faulty AI flag caught by Python safeguard
            needs_human_verification=False,
            match_reasoning="Cable ties match",
        )
    ]

    kpis, lines, findings = run_deterministic_audit(
        DocumentAnalysisExtraction(invoice=inv, reference=ref, semantic_matches=matches)
    )

    assert kpis.verified_overcharge_total == "0.00"
    assert kpis.potential_exposure_total == "1800.00"
    assert kpis.overall_status == "VERIFICATION_REQUIRED"
    assert lines[0].unit_match_status == "different_units"
    assert lines[0].status == "verify"
    assert any(f.category == "verification_required" and f.requires_human_verification for f in findings)


def test_tax_mismatch_duplicate_missing_info_and_surcharge_deduplication() -> None:
    inv = _base_invoice(
        vendor_tax_id=None,
        invoice_number=None,
        due_date=None,
        payment_terms=None,
        line_items=[
            ExtractedLineItem(
                line_index=1,
                description="Parchment Roll",
                quantity=10,
                unit="roll",
                unit_price=100.0,
                line_total=1000.0,
                source_evidence="Parchment Roll 10 roll 100.00 1000.00",
            ),
            ExtractedLineItem(
                line_index=2,
                description="Parchment Roll",
                quantity=10,
                unit="roll",
                unit_price=100.0,
                line_total=1000.0,
                source_evidence="Parchment Roll 10 roll 100.00 1000.00",
            ),
            ExtractedLineItem(
                line_index=3,
                description="Express Packing Fee",
                quantity=1,
                unit="pcs",
                unit_price=250.0,
                line_total=250.0,
                is_surcharge_or_fee=True,
                source_evidence="Express Packing Fee 250.00",
            ),
        ],
        # Duplicate surcharge extracted in additional_charges must be deduplicated
        additional_charges=[
            ExtractedAdditionalCharge(
                label="Express Packing Fee",
                amount=250.0,
                source_evidence="Express Packing Fee 250.00",
            )
        ],
        stated_subtotal=2250.0,
        stated_tax_rate_percent=18.0,
        stated_tax_total=505.0,  # Expected 18% of 2250 = 405.00 (+100 tax inflation)
        stated_cgst=300.0,
        stated_sgst=205.0,  # Asymmetric CGST/SGST
        stated_grand_total=2905.0,  # Expected 2250 + 505 = 2755.00 (+150 grand total padding)
    )
    contextual = [
        ContextualObservation(
            category="handwritten_note",
            severity="medium",
            title="Handwritten surcharge markup",
            observation="Packing fee appears handwritten in footer.",
            source_evidence="Express Packing Fee 250",
        )
    ]

    kpis, lines, findings = run_deterministic_audit(
        DocumentAnalysisExtraction(invoice=inv, contextual_observations=contextual)
    )

    # Verified overcharges: +100 tax overcalculation + 150 grand total padding = 250.00
    assert kpis.verified_overcharge_total == "250.00"
    # Potential exposure: 1000.00 duplicate row + 250.00 unverified surcharge (deduped!) = 1250.00
    assert kpis.potential_exposure_total == "1250.00"
    cats = {f.category for f in findings}
    assert {"duplicate_entry", "tax_inconsistency", "arithmetic_error", "missing_information", "unapproved_charge", "ai_observation"}.issubset(cats)
    assert lines[1].status == "warning"


def test_cross_invoice_duplicate_number_and_decimal_helpers() -> None:
    inv = _base_invoice(
        invoice_number="INV-900",
        line_items=[
            ExtractedLineItem(
                line_index=1,
                description="Widget A",
                quantity=1,
                unit="pcs",
                unit_price=500.0,
                line_total=500.0,
                source_evidence="Widget A 1 pcs 500.00",
            )
        ],
        stated_grand_total=500.0,
    )
    ref = ExtractedReferenceDoc(
        reference_type="previous_bill",
        reference_number="INV-900",
        items=[
            ExtractedReferenceItem(
                ref_index=1,
                description="Widget A",
                quantity=1,
                unit="pcs",
                unit_price=500.0,
                source_evidence="Widget A 1 pcs 500.00",
            )
        ],
    )
    matches = [
        SemanticLineMatch(
            invoice_line_index=1,
            matched_ref_index=1,
            match_confidence="high",
            unit_match_status="exact_match",
            needs_human_verification=False,
            match_reasoning="Same item",
        )
    ]
    kpis, _, findings = run_deterministic_audit(
        DocumentAnalysisExtraction(invoice=inv, reference=ref, semantic_matches=matches)
    )
    assert any(f.category == "duplicate_entry" and f.severity == "critical" for f in findings)
    assert kpis.potential_exposure_total == "500.00"
    assert to_decimal("₹1,250.50") == to_decimal("1250.50")
    assert normalize_unit("Boxes") == "box"
    assert normalize_unit("pieces") == "pcs"
