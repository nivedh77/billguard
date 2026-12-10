"""Deterministic Python Decimal audit engine for supplier invoice verification.

Design invariant: All arithmetic, tax math, variance calculations, and KPI totals
are computed exclusively in Python Decimal. LLM outputs are treated strictly as
extracted signals and semantic alignment proposals, never trusted for math.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Iterable

from app.schemas import (
    AuditedLineItem,
    AuditFinding,
    AuditKpis,
    ConfidenceLevel,
    DocumentAnalysisExtraction,
    ExtractedAdditionalCharge,
    ExtractedInvoice,
    ExtractedLineItem,
    ExtractedReferenceDoc,
    ExtractedReferenceItem,
    SemanticLineMatch,
    UnitMatchStatus,
)

ZERO = Decimal("0.00")
ONE_HUNDRED = Decimal("100")
MONEY_QUANT = Decimal("0.01")
MATH_TOLERANCE = Decimal("0.02")
TAX_TOLERANCE = Decimal("0.05")

# Strict canonical aliases for identical physical units only.
# NEVER add cross-unit conversions (e.g. box <-> pcs) here.
UNIT_ALIASES: dict[str, str] = {
    "pc": "pcs",
    "pcs": "pcs",
    "piece": "pcs",
    "pieces": "pcs",
    "unit": "pcs",
    "units": "pcs",
    "no": "pcs",
    "nos": "pcs",
    "ea": "pcs",
    "each": "pcs",
    "kg": "kg",
    "kgs": "kg",
    "kilogram": "kg",
    "kilograms": "kg",
    "g": "g",
    "gm": "g",
    "gms": "g",
    "gram": "g",
    "grams": "g",
    "l": "ltr",
    "ltr": "ltr",
    "ltrs": "ltr",
    "liter": "ltr",
    "liters": "ltr",
    "litre": "ltr",
    "litres": "ltr",
    "box": "box",
    "boxes": "box",
    "bx": "box",
    "pkt": "pkt",
    "pkts": "pkt",
    "packet": "pkt",
    "packets": "pkt",
    "pack": "pkt",
    "packs": "pkt",
    "bag": "bag",
    "bags": "bag",
    "ream": "ream",
    "reams": "ream",
    "roll": "roll",
    "rolls": "roll",
    "set": "set",
    "sets": "set",
    "pair": "pair",
    "pairs": "pair",
    "hr": "hr",
    "hrs": "hr",
    "hour": "hr",
    "hours": "hr",
    "m": "m",
    "mtr": "m",
    "mtrs": "m",
    "meter": "m",
    "meters": "m",
    "metre": "m",
    "metres": "m",
    "ft": "ft",
    "sqft": "sqft",
    "sq.ft": "sqft",
}


def q2(value: Decimal) -> Decimal:
    """Quantize a Decimal cleanly to 2 decimal places using ROUND_HALF_UP."""
    return value.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def to_decimal(value: Decimal | int | float | str | None) -> Decimal | None:
    """Convert raw numeric input into Decimal without binary floating-point drift."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return None
    try:
        if isinstance(value, (int, float)):
            return Decimal(str(value))
        cleaned = re.sub(r"[^\d.\-]", "", value.replace(",", "").strip())
        if not cleaned or cleaned in {"-", ".", "-."}:
            return None
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None


def fmt_money(value: Decimal | None) -> str:
    """Format Decimal as fixed 2-decimal string."""
    if value is None:
        return "0.00"
    return f"{q2(value):.2f}"


def fmt_qty(value: Decimal | None) -> str | None:
    """Format quantity cleanly without trailing zeroes when whole."""
    if value is None:
        return None
    normalized = value.normalize()
    text = format(normalized, "f")
    return text


def normalize_unit(unit: str | None) -> str:
    """Normalize trivial singular/plural spelling variants of the same unit."""
    if not unit:
        return ""
    token = re.sub(r"[^a-z0-9.]", "", unit.strip().lower())
    return UNIT_ALIASES.get(token, token)


def normalize_text(text: str | None) -> str:
    """Normalize text for deterministic deduplication and token comparison."""
    if not text:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", text.lower())).strip()


def _is_charge_authorized(label: str, authorized_labels: Iterable[str]) -> bool:
    """Check whether an invoice charge matches an authorized PO/rate-card fee."""
    norm_label = normalize_text(label)
    if not norm_label:
        return False
    label_tokens = set(norm_label.split())
    for auth in authorized_labels:
        norm_auth = normalize_text(auth)
        if not norm_auth or norm_auth.startswith("none") or norm_auth in {"nil", "na", "n a"}:
            continue
        if norm_auth in norm_label or norm_label in norm_auth:
            return True
        auth_tokens = set(norm_auth.split())
        if label_tokens and auth_tokens and len(label_tokens & auth_tokens) >= min(len(label_tokens), len(auth_tokens)):
            return True
    return False


def _determine_effective_unit_status(
    match: SemanticLineMatch | None,
    inv_unit: str | None,
    ref_item: ExtractedReferenceItem | None,
) -> tuple[UnitMatchStatus, bool]:
    """Verify unit equivalence deterministically; never assume cross-unit conversion."""
    if match is None or ref_item is None:
        return "no_reference", False

    inv_norm = normalize_unit(inv_unit)
    ref_norm = normalize_unit(ref_item.unit)

    if inv_norm and ref_norm:
        if inv_norm != ref_norm:
            return "different_units", True
        if match.unit_match_status == "different_units":
            return "different_units", True
        return "exact_match", match.needs_human_verification

    if not inv_norm and not ref_norm:
        if match.unit_match_status == "exact_match":
            return "exact_match", match.needs_human_verification
        return "unclear", True

    # One side specifies a unit and the other does not -> require human check.
    return "unclear", True


def _deduplicate_charges(
    line_items: list[ExtractedLineItem],
    additional_charges: list[ExtractedAdditionalCharge],
) -> list[ExtractedAdditionalCharge]:
    """Prevent double counting charges that appear in both line_items and additional_charges."""
    surcharge_signatures: set[tuple[str, Decimal | None]] = set()
    for item in line_items:
        if item.is_surcharge_or_fee:
            amt = to_decimal(item.line_total) or to_decimal(item.unit_price)
            surcharge_signatures.add((normalize_text(item.description), q2(amt) if amt is not None else None))

    deduped: list[ExtractedAdditionalCharge] = []
    for charge in additional_charges:
        amt = to_decimal(charge.amount)
        sig = (normalize_text(charge.label), q2(amt) if amt is not None else None)
        if sig in surcharge_signatures:
            continue
        deduped.append(charge)
    return deduped


def run_deterministic_audit(
    extraction: DocumentAnalysisExtraction,
) -> tuple[AuditKpis, list[AuditedLineItem], list[AuditFinding]]:
    """Run all deterministic financial, tax, PO, completeness, and duplicate checks."""
    invoice: ExtractedInvoice = extraction.invoice
    reference: ExtractedReferenceDoc | None = extraction.reference

    ref_by_idx: dict[int, ExtractedReferenceItem] = {}
    if reference:
        for ref_item in reference.items:
            ref_by_idx[ref_item.ref_index] = ref_item

    match_by_line: dict[int, SemanticLineMatch] = {
        m.invoice_line_index: m for m in extraction.semantic_matches
    }

    findings: list[AuditFinding] = []
    finding_seq = 0

    def add_finding(
        *,
        category: str,
        severity: str,
        title: str,
        description: str,
        line_index: int | None = None,
        expected_value: str | None = None,
        actual_value: str | None = None,
        verified_impact: Decimal = ZERO,
        potential_exposure: Decimal = ZERO,
        requires_human_verification: bool = False,
        source_evidence: str = "",
        confidence: ConfidenceLevel = "high",
    ) -> None:
        nonlocal finding_seq
        finding_seq += 1
        findings.append(
            AuditFinding(
                finding_id=f"F-{finding_seq:03d}",
                category=category,  # type: ignore[arg-type]
                severity=severity,  # type: ignore[arg-type]
                title=title,
                description=description,
                line_index=line_index,
                expected_value=expected_value,
                actual_value=actual_value,
                verified_financial_impact=fmt_money(verified_impact),
                potential_exposure=fmt_money(potential_exposure),
                requires_human_verification=requires_human_verification,
                source_evidence=source_evidence,
                confidence=confidence,
            )
        )

    sym = invoice.currency_symbol or ""
    currency = invoice.currency or "USD"

    def money_label(amount: Decimal) -> str:
        return f"{sym}{fmt_money(amount)}" if sym else f"{currency} {fmt_money(amount)}"

    audited_lines: list[AuditedLineItem] = []
    verified_overcharge_total = ZERO
    potential_exposure_total = ZERO

    printed_pretax_sum = ZERO
    printed_non_surcharge_pretax_sum = ZERO
    printed_line_tax_sum = ZERO
    any_line_tax_printed = False

    seen_line_signatures: dict[tuple[str, str, str], int] = {}

    for item in invoice.line_items:
        qty = to_decimal(item.quantity)
        unit_price = to_decimal(item.unit_price)
        discount = to_decimal(item.discount_amount) or ZERO
        tax_rate = to_decimal(item.tax_rate_percent)
        tax_amt = to_decimal(item.tax_amount)
        stated_total = to_decimal(item.line_total)

        if tax_amt is not None:
            any_line_tax_printed = True
            printed_line_tax_sum += tax_amt

        line_verified_overcharge = ZERO
        line_potential_exposure = ZERO
        line_flags: list[str] = []
        line_status: str = "pass"

        def escalate_status(candidate: str) -> None:
            nonlocal line_status
            order = {"pass": 0, "verify": 1, "warning": 2, "critical": 3}
            if order[candidate] > order[line_status]:
                line_status = candidate

        # 1. Line-level arithmetic & tax verification
        expected_pre_tax: Decimal | None = None
        if qty is not None and unit_price is not None:
            expected_pre_tax = q2(qty * unit_price - discount)

        expected_tax_from_rate: Decimal | None = None
        if tax_rate is not None and expected_pre_tax is not None:
            expected_tax_from_rate = q2(expected_pre_tax * tax_rate / ONE_HUNDRED)

        if tax_amt is not None and expected_tax_from_rate is not None:
            tax_diff = q2(tax_amt - expected_tax_from_rate)
            if abs(tax_diff) > TAX_TOLERANCE:
                line_flags.append("Tax math mismatch")
                if tax_diff > ZERO:
                    line_verified_overcharge += tax_diff
                    verified_overcharge_total += tax_diff
                    escalate_status("critical")
                    add_finding(
                        category="tax_inconsistency",
                        severity="high",
                        title=f"Line {item.line_index}: Overcalculated line tax",
                        description=(
                            f"Stated tax ({money_label(tax_amt)}) exceeds {tax_rate}% of "
                            f"taxable amount ({money_label(expected_tax_from_rate)})."
                        ),
                        line_index=item.line_index,
                        expected_value=money_label(expected_tax_from_rate),
                        actual_value=money_label(tax_amt),
                        verified_impact=tax_diff,
                        source_evidence=item.source_evidence,
                        confidence=item.extraction_confidence,
                    )
                else:
                    escalate_status("warning")
                    add_finding(
                        category="tax_inconsistency",
                        severity="medium",
                        title=f"Line {item.line_index}: Understated line tax",
                        description=(
                            f"Stated tax ({money_label(tax_amt)}) is lower than {tax_rate}% of "
                            f"taxable amount ({money_label(expected_tax_from_rate)})."
                        ),
                        line_index=item.line_index,
                        expected_value=money_label(expected_tax_from_rate),
                        actual_value=money_label(tax_amt),
                        source_evidence=item.source_evidence,
                        confidence=item.extraction_confidence,
                    )

        # Determine whether stated line_total is tax-inclusive or tax-exclusive
        row_is_inclusive = invoice.line_totals_include_tax == "inclusive"
        expected_row_total = expected_pre_tax
        if expected_pre_tax is not None and stated_total is not None:
            excl_diff = abs(stated_total - expected_pre_tax)
            incl_candidate = expected_pre_tax + (tax_amt if tax_amt is not None else (expected_tax_from_rate or ZERO))
            incl_diff = abs(stated_total - incl_candidate)

            if invoice.line_totals_include_tax == "unclear":
                row_is_inclusive = tax_amt is not None and incl_diff < excl_diff
            elif invoice.line_totals_include_tax == "exclusive" and tax_amt is not None and incl_diff <= MATH_TOLERANCE < excl_diff:
                row_is_inclusive = True
            elif invoice.line_totals_include_tax == "inclusive" and excl_diff <= MATH_TOLERANCE < incl_diff:
                row_is_inclusive = False

            if row_is_inclusive:
                expected_row_total = q2(expected_pre_tax + (tax_amt if tax_amt is not None else (expected_tax_from_rate or ZERO)))
            else:
                expected_row_total = expected_pre_tax

            row_math_delta = q2(stated_total - expected_row_total)
            if abs(row_math_delta) > MATH_TOLERANCE:
                line_flags.append("Line arithmetic error")
                if row_math_delta > ZERO:
                    line_verified_overcharge += row_math_delta
                    verified_overcharge_total += row_math_delta
                    escalate_status("critical")
                    add_finding(
                        category="arithmetic_error",
                        severity="critical",
                        title=f"Line {item.line_index}: Line total arithmetic overcharge",
                        description=(
                            f"Printed line total ({money_label(stated_total)}) exceeds computed "
                            f"amount ({money_label(expected_row_total)}) for '{item.description}'."
                        ),
                        line_index=item.line_index,
                        expected_value=money_label(expected_row_total),
                        actual_value=money_label(stated_total),
                        verified_impact=row_math_delta,
                        source_evidence=item.source_evidence,
                        confidence=item.extraction_confidence,
                    )
                else:
                    escalate_status("warning")
                    add_finding(
                        category="arithmetic_error",
                        severity="medium",
                        title=f"Line {item.line_index}: Line total arithmetic undercharge",
                        description=(
                            f"Printed line total ({money_label(stated_total)}) is less than "
                            f"computed amount ({money_label(expected_row_total)})."
                        ),
                        line_index=item.line_index,
                        expected_value=money_label(expected_row_total),
                        actual_value=money_label(stated_total),
                        source_evidence=item.source_evidence,
                        confidence=item.extraction_confidence,
                    )

        # Track printed pre-tax line sum for summary reconciliation
        printed_line_pretax: Decimal | None = None
        if stated_total is not None:
            printed_line_pretax = stated_total - (tax_amt or ZERO) if row_is_inclusive else stated_total
        elif expected_pre_tax is not None:
            printed_line_pretax = expected_pre_tax

        if printed_line_pretax is not None:
            printed_pretax_sum += printed_line_pretax
            if not item.is_surcharge_or_fee:
                printed_non_surcharge_pretax_sum += printed_line_pretax

        # 2. Duplicate row check within invoice
        desc_norm = normalize_text(item.description)
        dup_sig = (
            desc_norm,
            str(q2(qty)) if qty is not None else "?",
            str(q2(unit_price)) if unit_price is not None else "?",
        )
        if desc_norm and dup_sig in seen_line_signatures:
            first_line = seen_line_signatures[dup_sig]
            dup_amt = printed_line_pretax or expected_pre_tax or ZERO
            line_flags.append("Potential duplicate entry")
            line_potential_exposure += dup_amt
            potential_exposure_total += dup_amt
            escalate_status("warning")
            add_finding(
                category="duplicate_entry",
                severity="high",
                title=f"Line {item.line_index}: Potential duplicate of Line {first_line}",
                description=(
                    f"'{item.description}' repeats the exact quantity and unit rate of Line {first_line}. "
                    "Verify whether this represents two separate deliveries or duplicate billing."
                ),
                line_index=item.line_index,
                expected_value="Single billing entry",
                actual_value=f"Repeated entry ({money_label(dup_amt)})",
                potential_exposure=dup_amt,
                requires_human_verification=True,
                source_evidence=item.source_evidence,
                confidence=item.extraction_confidence,
            )
        elif desc_norm:
            seen_line_signatures[dup_sig] = item.line_index

        # 3. Reference document reconciliation (PO / Rate Card / Previous Bill)
        match = match_by_line.get(item.line_index)
        ref_item = ref_by_idx.get(match.matched_ref_index) if (match and match.matched_ref_index is not None) else None
        unit_status, unit_needs_verify = _determine_effective_unit_status(match, item.unit, ref_item)

        if reference is not None:
            if item.is_surcharge_or_fee and ref_item is None:
                charge_amt = printed_line_pretax or expected_pre_tax or ZERO
                if not _is_charge_authorized(item.description, reference.authorized_additional_charges):
                    line_flags.append("Unapproved charge")
                    line_verified_overcharge += charge_amt
                    verified_overcharge_total += charge_amt
                    escalate_status("critical")
                    add_finding(
                        category="unapproved_charge",
                        severity="high",
                        title=f"Line {item.line_index}: Unapproved surcharge '{item.description}'",
                        description=(
                            f"Surcharge '{item.description}' ({money_label(charge_amt)}) is not authorized "
                            f"in the reference {reference.reference_type.replace('_', ' ')}."
                        ),
                        line_index=item.line_index,
                        expected_value="Not authorized",
                        actual_value=money_label(charge_amt),
                        verified_impact=charge_amt,
                        source_evidence=item.source_evidence,
                        confidence=item.extraction_confidence,
                    )
            elif ref_item is None or match is None or match.match_confidence == "none":
                exposure = printed_line_pretax or expected_pre_tax or ZERO
                line_flags.append("Unmatched to reference")
                line_potential_exposure += exposure
                potential_exposure_total += exposure
                escalate_status("verify")
                add_finding(
                    category="verification_required",
                    severity="high" if reference.reference_type == "purchase_order" else "medium",
                    title=f"Line {item.line_index}: Item not matched to reference document",
                    description=(
                        f"'{item.description}' ({money_label(exposure)}) has no verified match in the "
                        f"supplied {reference.reference_type.replace('_', ' ')}. Confirm approval before payment."
                    ),
                    line_index=item.line_index,
                    expected_value="Present in reference",
                    actual_value=item.description,
                    potential_exposure=exposure,
                    requires_human_verification=True,
                    source_evidence=item.source_evidence,
                    confidence=item.extraction_confidence,
                )
            else:
                ref_price = to_decimal(ref_item.unit_price)
                ref_qty = to_decimal(ref_item.quantity)
                uncertain_match = (
                    unit_needs_verify
                    or match.match_confidence != "high"
                    or match.needs_human_verification
                )

                if uncertain_match:
                    exposure = printed_line_pretax or expected_pre_tax or ZERO
                    line_flags.append(
                        "Unit mismatch — verify" if unit_status == "different_units" else "Uncertain match — verify"
                    )
                    line_potential_exposure += exposure
                    potential_exposure_total += exposure
                    escalate_status("verify")
                    reason_detail = (
                        f"Invoice unit '{item.unit or 'unspecified'}' differs from reference unit "
                        f"'{ref_item.unit or 'unspecified'}'—BillGuard never assumes unit conversions."
                        if unit_status == "different_units"
                        else f"Semantic match confidence is '{match.match_confidence}'. {match.match_reasoning}"
                    )
                    add_finding(
                        category="verification_required",
                        severity="high" if unit_status == "different_units" else "medium",
                        title=f"Line {item.line_index}: Human verification needed for '{item.description}'",
                        description=reason_detail,
                        line_index=item.line_index,
                        expected_value=(
                            f"{money_label(ref_price)} / {ref_item.unit or 'unit'}"
                            if ref_price is not None
                            else ref_item.description
                        ),
                        actual_value=(
                            f"{money_label(unit_price)} / {item.unit or 'unit'}"
                            if unit_price is not None
                            else item.description
                        ),
                        potential_exposure=exposure,
                        requires_human_verification=True,
                        source_evidence=item.source_evidence,
                        confidence=match.match_confidence if match.match_confidence != "none" else "low",
                    )
                else:
                    # High-confidence exact-unit comparison! Partition price & qty variance cleanly.
                    has_qty_overbill = (
                        reference.reference_type == "purchase_order"
                        and qty is not None
                        and ref_qty is not None
                        and qty > ref_qty
                    )

                    if unit_price is not None and ref_price is not None:
                        rate_delta = unit_price - ref_price
                        if rate_delta > Decimal("0.01"):
                            price_qty_base = ref_qty if has_qty_overbill and ref_qty is not None else (qty or Decimal("1"))
                            price_overcharge = q2(rate_delta * price_qty_base)
                            line_flags.append("Rate higher than reference")
                            line_verified_overcharge += price_overcharge
                            verified_overcharge_total += price_overcharge
                            escalate_status("critical")
                            add_finding(
                                category="price_discrepancy",
                                severity="critical",
                                title=f"Line {item.line_index}: Unit price overcharge vs {reference.reference_type.replace('_', ' ')}",
                                description=(
                                    f"Billed at {money_label(unit_price)}/{item.unit or 'unit'} vs approved "
                                    f"{money_label(ref_price)}/{ref_item.unit or 'unit'} for '{item.description}' "
                                    f"(matched to '{ref_item.description}')."
                                ),
                                line_index=item.line_index,
                                expected_value=money_label(ref_price),
                                actual_value=money_label(unit_price),
                                verified_impact=price_overcharge,
                                source_evidence=item.source_evidence,
                                confidence=item.extraction_confidence,
                            )
                        elif rate_delta < Decimal("-0.01"):
                            line_flags.append("Lower rate than reference")
                            add_finding(
                                category="price_discrepancy",
                                severity="info",
                                title=f"Line {item.line_index}: Favorable lower unit rate",
                                description=(
                                    f"Billed at {money_label(unit_price)} vs reference {money_label(ref_price)}."
                                ),
                                line_index=item.line_index,
                                expected_value=money_label(ref_price),
                                actual_value=money_label(unit_price),
                                source_evidence=item.source_evidence,
                                confidence=item.extraction_confidence,
                            )

                    if has_qty_overbill and qty is not None and ref_qty is not None:
                        excess_qty = qty - ref_qty
                        effective_rate = unit_price if unit_price is not None else (ref_price or ZERO)
                        qty_overcharge = q2(excess_qty * effective_rate)
                        line_flags.append("Qty exceeds PO")
                        line_verified_overcharge += qty_overcharge
                        verified_overcharge_total += qty_overcharge
                        escalate_status("critical")
                        add_finding(
                            category="quantity_discrepancy",
                            severity="high",
                            title=f"Line {item.line_index}: Billed quantity exceeds PO",
                            description=(
                                f"Invoiced {fmt_qty(qty)} {item.unit or 'units'} vs PO authorized "
                                f"{fmt_qty(ref_qty)} {ref_item.unit or 'units'} (+{fmt_qty(excess_qty)} excess)."
                            ),
                            line_index=item.line_index,
                            expected_value=f"{fmt_qty(ref_qty)} {ref_item.unit or ''}".strip(),
                            actual_value=f"{fmt_qty(qty)} {item.unit or ''}".strip(),
                            verified_impact=qty_overcharge,
                            source_evidence=item.source_evidence,
                            confidence=item.extraction_confidence,
                        )
                    elif (
                        reference.reference_type == "purchase_order"
                        and qty is not None
                        and ref_qty is not None
                        and qty < ref_qty
                    ):
                        line_flags.append("Partial delivery qty")
                        add_finding(
                            category="quantity_discrepancy",
                            severity="info",
                            title=f"Line {item.line_index}: Partial quantity billed",
                            description=(
                                f"Invoiced {fmt_qty(qty)} vs PO quantity {fmt_qty(ref_qty)} (short delivery or split invoice)."
                            ),
                            line_index=item.line_index,
                            expected_value=f"{fmt_qty(ref_qty)} {ref_item.unit or ''}".strip(),
                            actual_value=f"{fmt_qty(qty)} {item.unit or ''}".strip(),
                            source_evidence=item.source_evidence,
                            confidence=item.extraction_confidence,
                        )
        elif item.is_surcharge_or_fee:
            # No reference PO/Rate Card provided, but invoice contains a surcharge line
            charge_amt = printed_line_pretax or expected_pre_tax or ZERO
            line_flags.append("Surcharge — confirm approval")
            line_potential_exposure += charge_amt
            potential_exposure_total += charge_amt
            escalate_status("warning")
            add_finding(
                category="unapproved_charge",
                severity="medium",
                title=f"Line {item.line_index}: Extra surcharge '{item.description}'",
                description=(
                    f"Additional fee of {money_label(charge_amt)} detected without a PO/Rate Card on file. "
                    "Confirm prior approval before releasing payment."
                ),
                line_index=item.line_index,
                actual_value=money_label(charge_amt),
                potential_exposure=charge_amt,
                requires_human_verification=True,
                source_evidence=item.source_evidence,
                confidence=item.extraction_confidence,
            )

        # Low-confidence extraction warning if not already escalated
        if item.extraction_confidence == "low" and "Low extraction confidence" not in line_flags:
            line_flags.append("Low legibility — check scan")
            escalate_status("verify")
            add_finding(
                category="verification_required",
                severity="medium",
                title=f"Line {item.line_index}: Low visual legibility",
                description=f"Row '{item.description}' had low OCR/vision confidence; verify printed figures manually.",
                line_index=item.line_index,
                requires_human_verification=True,
                source_evidence=item.source_evidence,
                confidence="low",
            )

        audited_lines.append(
            AuditedLineItem(
                line_index=item.line_index,
                description=item.description,
                quantity=fmt_qty(qty),
                unit=item.unit,
                unit_price=fmt_money(unit_price) if unit_price is not None else None,
                tax_rate_percent=fmt_qty(tax_rate),
                tax_amount=fmt_money(tax_amt) if tax_amt is not None else None,
                stated_line_total=fmt_money(stated_total) if stated_total is not None else None,
                computed_expected_total=fmt_money(expected_row_total) if expected_row_total is not None else None,
                matched_ref_description=ref_item.description if ref_item else None,
                matched_ref_unit=ref_item.unit if ref_item else None,
                matched_ref_unit_price=fmt_money(to_decimal(ref_item.unit_price)) if (ref_item and ref_item.unit_price is not None) else None,
                matched_ref_quantity=fmt_qty(to_decimal(ref_item.quantity)) if (ref_item and ref_item.quantity is not None) else None,
                match_confidence=match.match_confidence if match else "none",
                unit_match_status=unit_status if reference else "no_reference",
                match_reasoning=match.match_reasoning if match else "",
                status=line_status,  # type: ignore[arg-type]
                verified_overcharge=fmt_money(line_verified_overcharge),
                potential_exposure=fmt_money(line_potential_exposure),
                flags=line_flags,
                source_evidence=item.source_evidence,
                extraction_confidence=item.extraction_confidence,
            )
        )

    # 4. Footer / summary-level additional charges
    deduped_charges = _deduplicate_charges(invoice.line_items, invoice.additional_charges)
    additional_charges_sum = ZERO
    additional_charges_tax_sum = ZERO

    for charge in deduped_charges:
        c_amt = to_decimal(charge.amount) or ZERO
        c_tax = to_decimal(charge.tax_amount) or ZERO
        c_tax_rate = to_decimal(charge.tax_rate_percent)
        additional_charges_sum += c_amt
        additional_charges_tax_sum += c_tax

        if c_tax_rate is not None and charge.tax_amount is not None:
            expected_c_tax = q2(c_amt * c_tax_rate / ONE_HUNDRED)
            if abs(c_tax - expected_c_tax) > TAX_TOLERANCE:
                tax_delta = q2(c_tax - expected_c_tax)
                if tax_delta > ZERO:
                    verified_overcharge_total += tax_delta
                add_finding(
                    category="tax_inconsistency",
                    severity="medium",
                    title=f"Tax mismatch on charge '{charge.label}'",
                    description=(
                        f"Stated tax {money_label(c_tax)} differs from {c_tax_rate}% of "
                        f"{money_label(c_amt)} ({money_label(expected_c_tax)})."
                    ),
                    expected_value=money_label(expected_c_tax),
                    actual_value=money_label(c_tax),
                    verified_impact=tax_delta if tax_delta > ZERO else ZERO,
                    source_evidence=charge.source_evidence,
                    confidence=charge.extraction_confidence,
                )

        if reference is not None:
            if not _is_charge_authorized(charge.label, reference.authorized_additional_charges):
                verified_overcharge_total += c_amt
                add_finding(
                    category="unapproved_charge",
                    severity="high",
                    title=f"Unapproved additional charge: '{charge.label}'",
                    description=(
                        f"Footer charge '{charge.label}' ({money_label(c_amt)}) is not listed in "
                        f"authorized charges for {reference.reference_type.replace('_', ' ')}."
                    ),
                    expected_value="Not authorized",
                    actual_value=money_label(c_amt),
                    verified_impact=c_amt,
                    source_evidence=charge.source_evidence,
                    confidence=charge.extraction_confidence,
                )
        elif c_amt > ZERO:
            potential_exposure_total += c_amt
            add_finding(
                category="unapproved_charge",
                severity="medium",
                title=f"Unverified surcharge: '{charge.label}'",
                description=(
                    f"Invoice includes '{charge.label}' ({money_label(c_amt)}) without a PO/Rate Card "
                    "to verify prior approval."
                ),
                actual_value=money_label(c_amt),
                potential_exposure=c_amt,
                requires_human_verification=True,
                source_evidence=charge.source_evidence,
                confidence=charge.extraction_confidence,
            )

    # 5. Summary-level subtotal, tax, and grand total math checks (partitioned to avoid double-counting)
    stated_subtotal = to_decimal(invoice.stated_subtotal)
    stated_discount_total = to_decimal(invoice.stated_discount_total) or ZERO
    stated_tax_total = to_decimal(invoice.stated_tax_total)
    stated_cgst = to_decimal(invoice.stated_cgst)
    stated_sgst = to_decimal(invoice.stated_sgst)
    stated_igst = to_decimal(invoice.stated_igst)
    stated_grand_total = to_decimal(invoice.stated_grand_total)

    if stated_subtotal is not None and invoice.line_items:
        diff_all = q2(stated_subtotal - printed_pretax_sum)
        diff_non_fee = q2(stated_subtotal - printed_non_surcharge_pretax_sum)
        if abs(diff_all) > MATH_TOLERANCE and abs(diff_non_fee) > MATH_TOLERANCE:
            # Subtotal disagrees with printed lines
            best_expected = printed_pretax_sum if abs(diff_all) <= abs(diff_non_fee) else printed_non_surcharge_pretax_sum
            add_finding(
                category="arithmetic_error",
                severity="high",
                title="Invoice subtotal mismatch",
                description=(
                    f"Printed subtotal ({money_label(stated_subtotal)}) does not match the sum of "
                    f"printed line amounts ({money_label(best_expected)})."
                ),
                expected_value=money_label(best_expected),
                actual_value=money_label(stated_subtotal),
                source_evidence=f"Stated subtotal: {money_label(stated_subtotal)}",
                confidence="high",
            )

    # Split GST checks (CGST vs SGST symmetry & total tax reconciliation)
    if stated_cgst is not None and stated_sgst is not None:
        if abs(stated_cgst - stated_sgst) > TAX_TOLERANCE:
            add_finding(
                category="tax_inconsistency",
                severity="high",
                title="Asymmetric CGST and SGST split",
                description=(
                    f"CGST ({money_label(stated_cgst)}) and SGST ({money_label(stated_sgst)}) must be equal "
                    "for intra-state GST invoices."
                ),
                expected_value="CGST == SGST",
                actual_value=f"CGST {money_label(stated_cgst)} vs SGST {money_label(stated_sgst)}",
                requires_human_verification=True,
                source_evidence=f"CGST {money_label(stated_cgst)}, SGST {money_label(stated_sgst)}",
            )

    split_tax_components = [t for t in (stated_cgst, stated_sgst, stated_igst) if t is not None]
    if split_tax_components and stated_tax_total is not None:
        split_sum = q2(sum(split_tax_components, ZERO))
        if abs(stated_tax_total - split_sum) > TAX_TOLERANCE:
            add_finding(
                category="tax_inconsistency",
                severity="high",
                title="Tax summary does not match CGST/SGST/IGST components",
                description=(
                    f"Stated total tax ({money_label(stated_tax_total)}) differs from sum of tax "
                    f"components ({money_label(split_sum)})."
                ),
                expected_value=money_label(split_sum),
                actual_value=money_label(stated_tax_total),
                source_evidence=f"Stated tax total: {money_label(stated_tax_total)}",
            )

    if any_line_tax_printed and stated_tax_total is not None:
        combined_line_tax = q2(printed_line_tax_sum + additional_charges_tax_sum)
        tax_summary_delta = q2(stated_tax_total - combined_line_tax)
        if abs(tax_summary_delta) > TAX_TOLERANCE:
            if tax_summary_delta > ZERO:
                verified_overcharge_total += tax_summary_delta
            add_finding(
                category="tax_inconsistency",
                severity="high",
                title="Summary tax total differs from sum of line taxes",
                description=(
                    f"Invoice tax total ({money_label(stated_tax_total)}) differs from sum of "
                    f"line-level taxes ({money_label(combined_line_tax)})."
                ),
                expected_value=money_label(combined_line_tax),
                actual_value=money_label(stated_tax_total),
                verified_impact=tax_summary_delta if tax_summary_delta > ZERO else ZERO,
                source_evidence=f"Tax summary: {money_label(stated_tax_total)}",
            )

    stated_tax_rate = to_decimal(invoice.stated_tax_rate_percent)
    if (
        not any_line_tax_printed
        and stated_tax_rate is not None
        and stated_tax_total is not None
        and invoice.line_items
    ):
        taxable_base = q2(printed_pretax_sum + additional_charges_sum - stated_discount_total)
        expected_summary_tax = q2(taxable_base * stated_tax_rate / ONE_HUNDRED)
        summary_tax_delta = q2(stated_tax_total - expected_summary_tax)
        if abs(summary_tax_delta) > TAX_TOLERANCE:
            if summary_tax_delta > ZERO:
                verified_overcharge_total += summary_tax_delta
            add_finding(
                category="tax_inconsistency",
                severity="high" if summary_tax_delta > ZERO else "medium",
                title="Invoice-level tax calculation mismatch",
                description=(
                    f"Stated {fmt_qty(stated_tax_rate)}% tax ({money_label(stated_tax_total)}) differs from "
                    f"expected {fmt_qty(stated_tax_rate)}% on taxable base {money_label(taxable_base)} "
                    f"({money_label(expected_summary_tax)})."
                ),
                expected_value=money_label(expected_summary_tax),
                actual_value=money_label(stated_tax_total),
                verified_impact=summary_tax_delta if summary_tax_delta > ZERO else ZERO,
                source_evidence=f"Tax ({fmt_qty(stated_tax_rate)}%): {money_label(stated_tax_total)}",
            )

    effective_tax_for_grand = (
        stated_tax_total
        if stated_tax_total is not None
        else (q2(sum(split_tax_components, ZERO)) if split_tax_components else q2(printed_line_tax_sum + additional_charges_tax_sum))
    )
    expected_grand_from_printed = q2(
        printed_pretax_sum + additional_charges_sum + effective_tax_for_grand - stated_discount_total
    )

    if stated_grand_total is not None and invoice.line_items:
        grand_delta = q2(stated_grand_total - expected_grand_from_printed)
        if abs(grand_delta) > MATH_TOLERANCE:
            if grand_delta > ZERO:
                verified_overcharge_total += grand_delta
                add_finding(
                    category="arithmetic_error",
                    severity="critical",
                    title="Grand total exceeds sum of billed lines, charges, and tax",
                    description=(
                        f"Payable total ({money_label(stated_grand_total)}) is padded by "
                        f"{money_label(grand_delta)} above the sum of printed lines, charges, and taxes "
                        f"({money_label(expected_grand_from_printed)})."
                    ),
                    expected_value=money_label(expected_grand_from_printed),
                    actual_value=money_label(stated_grand_total),
                    verified_impact=grand_delta,
                    source_evidence=f"Stated grand total: {money_label(stated_grand_total)}",
                )
            else:
                add_finding(
                    category="arithmetic_error",
                    severity="medium",
                    title="Grand total lower than sum of billed lines, charges, and tax",
                    description=(
                        f"Payable total ({money_label(stated_grand_total)}) is lower than "
                        f"computed sum ({money_label(expected_grand_from_printed)})."
                    ),
                    expected_value=money_label(expected_grand_from_printed),
                    actual_value=money_label(stated_grand_total),
                    source_evidence=f"Stated grand total: {money_label(stated_grand_total)}",
                )

    # 6. Cross-invoice duplicate invoice number check
    if (
        reference is not None
        and reference.reference_type == "previous_bill"
        and invoice.invoice_number
        and reference.reference_number
        and invoice.invoice_number.strip().lower() == reference.reference_number.strip().lower()
    ):
        dup_inv_amt = stated_grand_total or expected_grand_from_printed
        potential_exposure_total += dup_inv_amt
        add_finding(
            category="duplicate_entry",
            severity="critical",
            title=f"Duplicate invoice number '{invoice.invoice_number}'",
            description=(
                f"Invoice number '{invoice.invoice_number}' matches the attached previous bill "
                f"({reference.reference_number}). Halt payment until verified not a duplicate submission."
            ),
            expected_value="Unique invoice number",
            actual_value=invoice.invoice_number,
            potential_exposure=dup_inv_amt,
            requires_human_verification=True,
            source_evidence=f"Invoice #{invoice.invoice_number}",
        )

    # 7. Missing mandatory/compliance invoice information checks
    missing_checks: list[tuple[str, bool, str, str]] = [
        ("Invoice number", not (invoice.invoice_number and invoice.invoice_number.strip()), "high", "Required for AP tracking and duplicate prevention."),
        ("Invoice date", not (invoice.invoice_date and invoice.invoice_date.strip()), "medium", "Required for tax period and credit-term calculation."),
        ("Vendor name", not (invoice.vendor_name and invoice.vendor_name.strip()), "high", "Supplier legal/trade identity is missing."),
        ("Vendor Tax ID (GSTIN/VAT/TIN)", not (invoice.vendor_tax_id and invoice.vendor_tax_id.strip()), "medium", "Missing tax ID risks input-tax-credit disallowance."),
        ("Grand total", stated_grand_total is None, "high", "Final payable amount could not be read from document."),
        ("Payment terms / due date", not ((invoice.due_date and invoice.due_date.strip()) or (invoice.payment_terms and invoice.payment_terms.strip())), "low", "Due date or credit terms were not specified."),
    ]
    for label, is_missing, sev, reason in missing_checks:
        if is_missing:
            add_finding(
                category="missing_information",
                severity=sev,
                title=f"Missing invoice field: {label}",
                description=reason,
                expected_value="Present on invoice",
                actual_value="Missing / unreadable",
                requires_human_verification=True,
            )

    for raw_missing in invoice.missing_or_illegible_fields:
        clean_field = raw_missing.strip()
        if not clean_field:
            continue
        norm_m = normalize_text(clean_field)
        already_covered = any(norm_m in normalize_text(f.title) for f in findings if f.category == "missing_information")
        if not already_covered:
            add_finding(
                category="missing_information",
                severity="medium",
                title=f"Illegible or missing detail: {clean_field}",
                description="Flagged during document inspection as missing, cropped, or unreadable.",
                requires_human_verification=True,
            )

    # 8. Contextual AI observations (always human-verification only, 0 verified financial impact)
    for obs in extraction.contextual_observations:
        add_finding(
            category="ai_observation",
            severity=obs.severity,
            title=obs.title,
            description=obs.observation,
            requires_human_verification=True,
            source_evidence=obs.source_evidence,
            confidence="medium",
        )

    # 9. Compute top-level deterministic KPIs
    total_billed = q2(stated_grand_total if stated_grand_total is not None else expected_grand_from_printed)
    verified_overcharge_total = q2(verified_overcharge_total)
    potential_exposure_total = q2(potential_exposure_total)
    verified_expected_total = q2(max(ZERO, total_billed - verified_overcharge_total))

    if total_billed > ZERO and verified_overcharge_total > ZERO:
        savings_pct = q2((verified_overcharge_total / total_billed) * ONE_HUNDRED)
    else:
        savings_pct = ZERO

    discrepancy_count = sum(
        1
        for f in findings
        if f.severity in {"critical", "high", "medium", "low"}
        and f.category != "ai_observation"
        and (Decimal(f.verified_financial_impact) > ZERO or not f.requires_human_verification)
    )
    verification_needed_count = sum(1 for f in findings if f.requires_human_verification)

    # Risk score (0-100) weighted deterministically by finding severities & overcharge ratio
    severity_weights = {"critical": 28, "high": 18, "medium": 9, "low": 4, "info": 0}
    raw_risk = sum(severity_weights[f.severity] for f in findings)
    if savings_pct >= Decimal("10"):
        raw_risk += 20
    elif savings_pct >= Decimal("3"):
        raw_risk += 10
    risk_score = min(100, raw_risk)

    if verified_overcharge_total > ZERO or any(
        f.severity in {"critical", "high"} and not f.requires_human_verification for f in findings
    ):
        overall_status = "DISCREPANCIES_FOUND"
    elif verification_needed_count > 0 or potential_exposure_total > ZERO or any(
        f.severity in {"medium", "low"} for f in findings
    ):
        overall_status = "VERIFICATION_REQUIRED"
    else:
        overall_status = "VERIFIED_CLEAN"

    kpis = AuditKpis(
        currency=currency,
        currency_symbol=sym,
        total_billed=fmt_money(total_billed),
        verified_expected_total=fmt_money(verified_expected_total),
        verified_overcharge_total=fmt_money(verified_overcharge_total),
        potential_exposure_total=fmt_money(potential_exposure_total),
        net_savings_percent=fmt_money(savings_pct),
        discrepancy_count=discrepancy_count,
        verification_needed_count=verification_needed_count,
        overall_status=overall_status,  # type: ignore[arg-type]
        risk_score=risk_score,
    )

    return kpis, audited_lines, findings
