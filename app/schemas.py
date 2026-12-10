"""Pydantic schemas for Gemini structured extraction and deterministic audit reports."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


ConfidenceLevel = Literal["high", "medium", "low"]
UnitMatchStatus = Literal["exact_match", "different_units", "unclear", "no_reference"]
ReferenceType = Literal["purchase_order", "rate_card", "previous_bill"]
FindingSeverity = Literal["critical", "high", "medium", "low", "info"]
FindingCategory = Literal[
    "arithmetic_error",
    "price_discrepancy",
    "quantity_discrepancy",
    "unapproved_charge",
    "tax_inconsistency",
    "missing_information",
    "duplicate_entry",
    "verification_required",
    "ai_observation",
]


# ---------------------------------------------------------------------------
# Stage 1: Gemini Multimodal Structured Extraction Schemas (No LLM Math!)
# ---------------------------------------------------------------------------


class ExtractedLineItem(BaseModel):
    """Single line item extracted verbatim from the supplier invoice."""

    line_index: int = Field(..., description="1-based row index as shown on the invoice.")
    description: str = Field(..., description="Exact product or service description as printed.")
    quantity: float | None = Field(None, description="Printed quantity. Null if absent or illegible.")
    unit: str | None = Field(None, description="Printed unit of measure (e.g., pcs, box, kg, hr). Null if absent.")
    unit_price: float | None = Field(None, description="Printed unit price before tax. Null if absent.")
    discount_amount: float | None = Field(None, description="Printed line-level discount amount, if shown.")
    tax_rate_percent: float | None = Field(None, description="Printed tax percentage (e.g., 18.0 for 18%), if shown.")
    tax_amount: float | None = Field(None, description="Printed line-level tax amount, if shown.")
    line_total: float | None = Field(None, description="Printed line total / amount column value.")
    is_surcharge_or_fee: bool = Field(
        False,
        description="True if this row represents a surcharge/fee (handling, freight, packing, rush, misc) rather than a core good/service.",
    )
    source_evidence: str = Field(
        ...,
        description="Short verbatim text snippet from the document backing the extracted values.",
    )
    extraction_confidence: ConfidenceLevel = Field(
        "high",
        description="Confidence in visual/OCR legibility of this row.",
    )


class ExtractedAdditionalCharge(BaseModel):
    """Footer or summary-level surcharge/fee extracted from the invoice."""

    label: str = Field(..., description="Printed charge label, e.g. 'Packing & Handling' or 'Delivery Charge'.")
    amount: float | None = Field(None, description="Printed pre-tax or flat charge amount.")
    tax_rate_percent: float | None = Field(None, description="Tax percentage applied to this charge, if shown.")
    tax_amount: float | None = Field(None, description="Tax amount on this charge, if shown.")
    source_evidence: str = Field(..., description="Verbatim snippet from the invoice footer/summary.")
    extraction_confidence: ConfidenceLevel = Field("high")


class ExtractedInvoice(BaseModel):
    """Complete raw supplier invoice extracted by Gemini without arithmetic recomputation."""

    vendor_name: str | None = Field(None, description="Supplier legal or trade name.")
    vendor_tax_id: str | None = Field(None, description="Supplier GSTIN, VAT, TIN, or EIN if printed.")
    vendor_contact: str | None = Field(None, description="Supplier email or phone if printed.")
    invoice_number: str | None = Field(None, description="Invoice number as printed.")
    invoice_date: str | None = Field(None, description="Invoice issue date as printed.")
    due_date: str | None = Field(None, description="Payment due date as printed.")
    payment_terms: str | None = Field(None, description="Payment terms (e.g., Net 30, Immediate).")
    po_reference_number: str | None = Field(None, description="Buyer PO number referenced on the invoice.")
    currency: str = Field("USD", description="ISO 4217 currency code inferred from symbols/text (e.g. INR, USD, EUR).")
    currency_symbol: str = Field("$", description="Currency symbol printed on the invoice (e.g. ₹, $, €).")
    line_totals_include_tax: Literal["exclusive", "inclusive", "unclear"] = Field(
        "exclusive",
        description="Whether row line_total values exclude tax, include tax, or are unclear.",
    )
    line_items: list[ExtractedLineItem] = Field(default_factory=list)
    additional_charges: list[ExtractedAdditionalCharge] = Field(default_factory=list)
    stated_subtotal: float | None = Field(None, description="Printed subtotal before taxes/overall discounts.")
    stated_discount_total: float | None = Field(None, description="Printed invoice-level discount, if shown.")
    stated_tax_rate_percent: float | None = Field(None, description="Overall invoice-level tax rate percentage if printed (e.g. 18.0).")
    stated_tax_total: float | None = Field(None, description="Printed total tax amount.")
    stated_cgst: float | None = Field(None, description="Printed CGST amount if split tax is used.")
    stated_sgst: float | None = Field(None, description="Printed SGST amount if split tax is used.")
    stated_igst: float | None = Field(None, description="Printed IGST amount if printed.")
    stated_grand_total: float | None = Field(None, description="Printed final payable total.")
    missing_or_illegible_fields: list[str] = Field(
        default_factory=list,
        description="List of standard fields that appear visibly blank, cropped, or illegible.",
    )
    document_quality_notes: list[str] = Field(
        default_factory=list,
        description="Notes on scan blur, handwritten alterations, stamps, or ambiguity.",
    )


class ExtractedReferenceItem(BaseModel):
    """Single item from a Purchase Order, Rate Card, or Previous Bill."""

    ref_index: int = Field(..., description="1-based row index in the reference document.")
    item_code: str | None = Field(None, description="SKU or item code if printed.")
    description: str = Field(..., description="Exact item description in the reference document.")
    quantity: float | None = Field(None, description="Ordered/agreed/prior quantity, if applicable.")
    unit: str | None = Field(None, description="Unit of measure in the reference document.")
    unit_price: float | None = Field(None, description="Approved/agreed unit rate.")
    tax_rate_percent: float | None = Field(None, description="Expected tax rate percentage if specified.")
    line_total: float | None = Field(None, description="Reference line total if printed.")
    source_evidence: str = Field(..., description="Verbatim snippet from the reference document.")


class ExtractedReferenceDoc(BaseModel):
    """Extracted Purchase Order, Approved Rate Card, or Previous Bill."""

    reference_type: ReferenceType = Field("purchase_order")
    reference_number: str | None = Field(None)
    reference_date: str | None = Field(None)
    vendor_name: str | None = Field(None)
    currency: str | None = Field(None)
    authorized_additional_charges: list[str] = Field(
        default_factory=list,
        description="Explicitly approved extra charges such as 'Freight' or 'Installation'.",
    )
    items: list[ExtractedReferenceItem] = Field(default_factory=list)
    payment_terms: str | None = Field(None)


class SemanticLineMatch(BaseModel):
    """Semantic alignment between an invoice line item and a reference document item."""

    invoice_line_index: int
    matched_ref_index: int | None = Field(
        None,
        description="1-based ref_index of best semantic match, or null if unmatched.",
    )
    match_confidence: ConfidenceLevel | Literal["none"] = Field("none")
    unit_match_status: UnitMatchStatus = Field("no_reference")
    needs_human_verification: bool = Field(
        False,
        description="True whenever item identity or unit equivalence is uncertain or differs.",
    )
    match_reasoning: str = Field(
        ...,
        description="Brief explanation of why items align or why human verification is required.",
    )


class ContextualObservation(BaseModel):
    """Qualitative AI observation flagged strictly for human review (never counted as verified overcharge)."""

    category: Literal["tax_context", "document_integrity", "term_change", "handwritten_note", "unusual_item"]
    severity: Literal["low", "medium", "high"]
    title: str
    observation: str
    source_evidence: str
    requires_human_verification: bool = True


class DocumentAnalysisExtraction(BaseModel):
    """Full structured payload returned by Gemini Vision/Document extraction."""

    invoice: ExtractedInvoice
    reference: ExtractedReferenceDoc | None = None
    semantic_matches: list[SemanticLineMatch] = Field(default_factory=list)
    contextual_observations: list[ContextualObservation] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Stage 2: Gemini Grounded Dispute Drafting Schema
# ---------------------------------------------------------------------------


class DisputeMessages(BaseModel):
    """Evidence-backed supplier communication generated strictly from verified Python findings."""

    executive_summary: str = Field(
        ...,
        description="2-3 sentence plain-business summary referencing only verified findings and any pending human checks.",
    )
    whatsapp_message: str = Field(
        ...,
        description="Concise, polite, firm WhatsApp message ready to send to the supplier.",
    )
    email_subject: str = Field(..., description="Clear email subject line with invoice number.")
    email_body: str = Field(
        ...,
        description="Formal supplier dispute / credit-note request email citing exact line items and numbers.",
    )


# ---------------------------------------------------------------------------
# Stage 3: Final API Response Models
# ---------------------------------------------------------------------------


class AuditFinding(BaseModel):
    """Single discrepancy, compliance issue, or verification item."""

    finding_id: str
    category: FindingCategory
    severity: FindingSeverity
    title: str
    description: str
    line_index: int | None = None
    expected_value: str | None = None
    actual_value: str | None = None
    verified_financial_impact: str = "0.00"
    potential_exposure: str = "0.00"
    requires_human_verification: bool = False
    source_evidence: str = ""
    confidence: ConfidenceLevel = "high"


class AuditedLineItem(BaseModel):
    """Enriched line item row for the interactive audit table."""

    line_index: int
    description: str
    quantity: str | None = None
    unit: str | None = None
    unit_price: str | None = None
    tax_rate_percent: str | None = None
    tax_amount: str | None = None
    stated_line_total: str | None = None
    computed_expected_total: str | None = None
    matched_ref_description: str | None = None
    matched_ref_unit: str | None = None
    matched_ref_unit_price: str | None = None
    matched_ref_quantity: str | None = None
    match_confidence: ConfidenceLevel | Literal["none"] = "none"
    unit_match_status: UnitMatchStatus = "no_reference"
    match_reasoning: str = ""
    status: Literal["pass", "warning", "critical", "verify"] = "pass"
    verified_overcharge: str = "0.00"
    potential_exposure: str = "0.00"
    flags: list[str] = Field(default_factory=list)
    source_evidence: str = ""
    extraction_confidence: ConfidenceLevel = "high"


class AuditKpis(BaseModel):
    """Top-level financial summary computed deterministically with Decimal."""

    currency: str
    currency_symbol: str
    total_billed: str
    verified_expected_total: str
    verified_overcharge_total: str
    potential_exposure_total: str
    net_savings_percent: str
    discrepancy_count: int
    verification_needed_count: int
    overall_status: Literal["VERIFIED_CLEAN", "VERIFICATION_REQUIRED", "DISCREPANCIES_FOUND"]
    risk_score: int = Field(..., ge=0, le=100)


class SampleScenarioInfo(BaseModel):
    """Metadata describing a built-in realistic synthetic sample scenario."""

    id: str
    title: str
    subtitle: str
    industry: str
    reference_type: ReferenceType | None = None
    invoice_filename: str
    reference_filename: str | None = None
    highlights: list[str] = Field(default_factory=list)


class AuditReportResponse(BaseModel):
    """Full API payload consumed by the BillGuard frontend."""

    audit_id: str
    model_used: str
    processing_ms: int
    invoice_metadata: ExtractedInvoice
    reference_metadata: ExtractedReferenceDoc | None = None
    kpis: AuditKpis
    line_items: list[AuditedLineItem]
    findings: list[AuditFinding]
    dispute_messages: DisputeMessages
