"""Realistic synthetic MSME invoice and purchase order generators for live AI demos.

Generates crisp PNG and PDF document bytes in memory via Pillow so the repository
stays ultra-lightweight while every sample runs through the live Gemini Vision
pipeline and deterministic Python audit engine.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont

from app.schemas import ReferenceType, SampleScenarioInfo


@dataclass(frozen=True)
class SampleScenarioPayload:
    """In-memory sample artifacts ready for live Gemini + Python auditing."""

    info: SampleScenarioInfo
    invoice_bytes: bytes
    invoice_mime_type: str
    reference_text: str | None


def _load_font(size: int, bold: bool = False) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """Load a crisp scalable font across Windows and Linux Docker environments."""
    candidates = (
        ["arialbd.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"]
        if bold
        else ["arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"]
    )
    for name in candidates:
        try:
            return ImageFont.truetype(name, size=size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _render_invoice_document(
    *,
    vendor_name: str,
    vendor_sub: str,
    tax_id_line: str,
    invoice_number: str,
    invoice_date: str,
    due_date_line: str,
    po_ref_line: str,
    bill_to: str,
    columns: list[tuple[str, int, str]],
    rows: list[list[str]],
    summary_lines: list[tuple[str, str, bool]],
    footer_note: str,
    output_format: str = "PNG",
) -> bytes:
    """Render a clean, high-contrast synthetic supplier invoice as PNG or PDF."""
    width, height = 1240, 1520
    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)

    f_title = _load_font(34, bold=True)
    f_h2 = _load_font(22, bold=True)
    f_bold = _load_font(18, bold=True)
    f_body = _load_font(18, bold=False)
    f_small = _load_font(15, bold=False)

    ink = (17, 24, 39)
    muted = (75, 85, 99)
    accent = (15, 76, 92)
    border = (209, 213, 219)
    tint = (243, 246, 248)

    # Top header banner
    draw.rectangle([0, 0, width, 16], fill=accent)
    draw.text((64, 48), vendor_name, fill=ink, font=f_title)
    draw.text((64, 94), vendor_sub, fill=muted, font=f_body)
    draw.text((64, 122), tax_id_line, fill=ink if "MISSING" not in tax_id_line else (180, 83, 9), font=f_bold)

    draw.text((860, 48), "TAX INVOICE", fill=accent, font=f_title)
    draw.text((860, 96), f"Invoice No: {invoice_number}", fill=ink, font=f_bold)
    draw.text((860, 124), f"Invoice Date: {invoice_date}", fill=muted, font=f_body)
    draw.text((860, 152), due_date_line, fill=muted, font=f_body)
    if po_ref_line:
        draw.text((860, 180), po_ref_line, fill=ink, font=f_bold)

    draw.line([(64, 224), (width - 64, 224)], fill=border, width=2)

    # Bill To section
    draw.text((64, 244), "BILL TO:", fill=muted, font=f_small)
    draw.text((64, 268), bill_to, fill=ink, font=f_h2)

    # Table header
    y = 336
    draw.rectangle([64, y, width - 64, y + 48], fill=tint, outline=border)
    x = 80
    for header_text, col_w, align in columns:
        if align == "right":
            bbox = draw.textbbox((0, 0), header_text, font=f_bold)
            tw = bbox[2] - bbox[0]
            draw.text((x + col_w - tw - 10, y + 13), header_text, fill=ink, font=f_bold)
        else:
            draw.text((x, y + 13), header_text, fill=ink, font=f_bold)
        x += col_w

    # Table rows
    y += 48
    for idx, row in enumerate(rows):
        row_h = 62
        if idx % 2 == 1:
            draw.rectangle([64, y, width - 64, y + row_h], fill=(250, 251, 252))
        draw.line([(64, y + row_h), (width - 64, y + row_h)], fill=border, width=1)
        x = 80
        for cell_text, (_, col_w, align) in zip(row, columns):
            if align == "right":
                bbox = draw.textbbox((0, 0), cell_text, font=f_body)
                tw = bbox[2] - bbox[0]
                draw.text((x + col_w - tw - 10, y + 20), cell_text, fill=ink, font=f_body)
            else:
                draw.text((x, y + 20), cell_text, fill=ink, font=f_body)
            x += col_w
        y += row_h

    # Summary block on right
    y += 42
    box_x1, box_x2 = 660, width - 64
    for label, val, is_grand in summary_lines:
        row_h = 46 if is_grand else 36
        if is_grand:
            draw.rectangle([box_x1, y - 4, box_x2, y + row_h - 4], fill=tint, outline=accent, width=2)
            font_use = f_h2
            color_use = accent
        else:
            font_use = f_body
            color_use = ink
        draw.text((box_x1 + 18, y + 6), label, fill=color_use, font=font_use)
        bbox = draw.textbbox((0, 0), val, font=font_use)
        tw = bbox[2] - bbox[0]
        draw.text((box_x2 - tw - 18, y + 6), val, fill=color_use, font=font_use)
        y += row_h + 6

    # Footer note
    draw.line([(64, height - 130), (width - 64, height - 130)], fill=border, width=1)
    draw.text((64, height - 106), footer_note, fill=muted, font=f_small)
    draw.text((64, height - 78), "Computer generated supplier invoice — Synthetic BillGuard demonstration document", fill=muted, font=f_small)

    buf = BytesIO()
    if output_format.upper() == "PDF":
        img.save(buf, format="PDF", resolution=120.0)
    else:
        img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


@lru_cache(maxsize=1)
def _build_all_samples() -> dict[str, SampleScenarioPayload]:
    """Create the 3 cached realistic MSME scenarios."""
    # Scenario 1: PO Price Creep, Excess Quantity, Unit Mismatch (pkt vs box), Unapproved Surcharge
    s1_invoice = _render_invoice_document(
        vendor_name="Apex Electrical Supplies Pvt Ltd",
        vendor_sub="Plot 42, Peenya Industrial Area, Bengaluru 560058 | billing@apexelectrical.example",
        tax_id_line="GSTIN: 29AABCA1234F1Z5",
        invoice_number="INV-AE-2026-4418",
        invoice_date="2026-11-28",
        due_date_line="Due Date: 2026-12-13 (Net 15)",
        po_ref_line="Buyer PO Ref: PO-8821",
        bill_to="Kaveri Precision Fabrication (MSME)",
        columns=[
            ("#", 44, "left"),
            ("Item Description", 400, "left"),
            ("Qty", 90, "right"),
            ("Unit", 90, "left"),
            ("Rate (INR)", 150, "right"),
            ("GST %", 96, "right"),
            ("Amount (INR)", 220, "right"),
        ],
        rows=[
            ["1", "Cu-Tube 10mm Grade A", "20", "mtr", "485.00", "18%", "9,700.00"],
            ["2", "SMPS Driver 24W", "15", "pcs", "340.00", "18%", "5,100.00"],
            ["3", "Cable Tie Heavy Duty", "10", "pkt", "180.00", "18%", "1,800.00"],
        ],
        summary_lines=[
            ("Line Items Subtotal (Excl. Tax)", "₹16,600.00", False),
            ("Express Packing & Handling", "₹750.00", False),
            ("CGST (9%)", "₹1,561.50", False),
            ("SGST (9%)", "₹1,561.50", False),
            ("Total Tax (18% GST)", "₹3,123.00", False),
            ("Grand Total Payable", "₹20,473.00", True),
        ],
        footer_note="Terms: Net 15 Days. All amounts in INR. Line amounts shown exclude tax.",
        output_format="PNG",
    )
    s1_po = (
        "PURCHASE ORDER: PO-8821\n"
        "Buyer: Kaveri Precision Fabrication\n"
        "Supplier: Apex Electrical Supplies Pvt Ltd\n"
        "Date: 2026-11-20 | Currency: INR | Payment Terms: Net 15\n"
        "Authorized Additional Charges: None (Free delivery included)\n\n"
        "Line Items:\n"
        "1. SKU ELEC-101 | 10mm Copper Pipe | Qty: 20 | Unit: mtr | Approved Rate: 420.00 | Tax: 18%\n"
        "2. SKU ELEC-204 | LED Driver 24W Constant Current | Qty: 10 | Unit: pcs | Approved Rate: 340.00 | Tax: 18%\n"
        "3. SKU ELEC-309 | Heavy Duty Cable Ties | Qty: 2 | Unit: box | Approved Rate: 850.00 | Tax: 18%\n"
    )

    # Scenario 2: Standalone PDF Invoice — Arithmetic Padding, Duplicate Row, Tax Inflation, Missing GSTIN
    s2_invoice = _render_invoice_document(
        vendor_name="Metro Corrugated & Packaging",
        vendor_sub="Unit 14, Bhiwandi Logistics Park, Thane | accounts@metropack.example",
        tax_id_line="GSTIN: Not Printed",
        invoice_number="INV-MP-909",
        invoice_date="2026-12-01",
        due_date_line="Due Date: Not Specified",
        po_ref_line="",
        bill_to="SpiceRoute Cloud Kitchens",
        columns=[
            ("#", 44, "left"),
            ("Description", 450, "left"),
            ("Qty", 100, "right"),
            ("Unit", 90, "left"),
            ("Unit Price", 170, "right"),
            ("Line Amount (INR)", 236, "right"),
        ],
        rows=[
            ["1", "Kraft Takeaway Box 750ml", "500", "pcs", "11.50", "6,250.00"],
            ["2", "Food Grade Parchment Roll", "12", "roll", "240.00", "2,880.00"],
            ["3", "Food Grade Parchment Roll", "12", "roll", "240.00", "2,880.00"],
        ],
        summary_lines=[
            ("Subtotal", "₹12,010.00", False),
            ("GST (18%)", "₹2,461.80", False),
            ("Grand Total Payable", "₹14,471.80", True),
        ],
        footer_note="Please remit payment immediately upon receipt. All amounts in INR.",
        output_format="PDF",
    )

    # Scenario 3: Clean Verified Invoice vs Approved Annual Rate Card
    s3_invoice = _render_invoice_document(
        vendor_name="CloudPrint Commercial Press",
        vendor_sub="21 Industrial Estate, Lower Parel, Mumbai 400013 | billing@cloudprint.example",
        tax_id_line="GSTIN: 27AABCC5544K1Z2",
        invoice_number="INV-CP-2026-114",
        invoice_date="2026-12-02",
        due_date_line="Due Date: 2026-12-17 (Net 15)",
        po_ref_line="Rate Card Ref: RC-2026-ANNUAL",
        bill_to="Deccan Craft Roasters LLP",
        columns=[
            ("#", 44, "left"),
            ("Item Description", 400, "left"),
            ("Qty", 90, "right"),
            ("Unit", 90, "left"),
            ("Rate (INR)", 150, "right"),
            ("Tax 12%", 116, "right"),
            ("Subtotal (Excl. Tax)", 200, "right"),
        ],
        rows=[
            ["1", "Product Catalog Brochure (24pp)", "200", "pcs", "45.00", "1,080.00", "9,000.00"],
            ["2", "QR Packaging Stickers (Matte)", "1000", "pcs", "2.50", "300.00", "2,500.00"],
        ],
        summary_lines=[
            ("Items Subtotal (Excl. Tax)", "₹11,500.00", False),
            ("Standard Courier (Taxable @ 12%, Tax: ₹30.00)", "₹250.00", False),
            ("CGST (6%)", "₹705.00", False),
            ("SGST (6%)", "₹705.00", False),
            ("Total Tax (12% GST)", "₹1,410.00", False),
            ("Grand Total Payable", "₹13,160.00", True),
        ],
        footer_note="Terms: Net 15 Days under Rate Card RC-2026-ANNUAL. All amounts in INR.",
        output_format="PNG",
    )
    s3_rate_card = (
        "APPROVED ANNUAL RATE CARD: RC-2026-ANNUAL\n"
        "Buyer: Deccan Craft Roasters LLP\n"
        "Vendor: CloudPrint Commercial Press (GSTIN: 27AABCC5544K1Z2)\n"
        "Currency: INR | Payment Terms: Net 15\n"
        "Authorized Additional Charges: Standard Courier\n\n"
        "Approved Rates:\n"
        "1. SKU PRT-01 | Product Catalog Brochure (24pp) | Unit: pcs | Approved Rate: 45.00 | Tax: 12%\n"
        "2. SKU PRT-09 | QR Packaging Stickers (Matte) | Unit: pcs | Approved Rate: 2.50 | Tax: 12%\n"
    )

    return {
        "po_leak_audit": SampleScenarioPayload(
            info=SampleScenarioInfo(
                id="po_leak_audit",
                title="PO Price Creep & Unit Trap",
                subtitle="Apex Electricals INV-AE-2026-4418 vs PO-8821 (PNG)",
                industry="Hardware & Fabrication",
                reference_type="purchase_order",
                invoice_filename="apex_electrical_invoice.png",
                reference_filename="po_8821.txt",
                highlights=[
                    "Abbreviated vendor item names vs PO",
                    "Unit-price hike + excess billed quantity",
                    "Unit mismatch (pkt vs box) needing human check",
                    "Unapproved express packing surcharge",
                ],
            ),
            invoice_bytes=s1_invoice,
            invoice_mime_type="image/png",
            reference_text=s1_po,
        ),
        "standalone_math_tax": SampleScenarioPayload(
            info=SampleScenarioInfo(
                id="standalone_math_tax",
                title="Standalone PDF Math & Tax Leak",
                subtitle="Metro Packaging INV-MP-909 without PO (PDF)",
                industry="Food & D2C Packaging",
                reference_type=None,
                invoice_filename="metro_packaging_invoice.pdf",
                reference_filename=None,
                highlights=[
                    "Row arithmetic overcharge (500 x 11.50)",
                    "Overcalculated 18% GST summary",
                    "Potential duplicate line item",
                    "Missing supplier GSTIN & payment terms",
                ],
            ),
            invoice_bytes=s2_invoice,
            invoice_mime_type="application/pdf",
            reference_text=None,
        ),
        "clean_rate_card": SampleScenarioPayload(
            info=SampleScenarioInfo(
                id="clean_rate_card",
                title="Verified Clean vs Rate Card",
                subtitle="CloudPrint INV-CP-2026-114 vs RC-2026 (PNG)",
                industry="Retail & Print Services",
                reference_type="rate_card",
                invoice_filename="cloudprint_invoice.png",
                reference_filename="rate_card_rc2026.txt",
                highlights=[
                    "Zero arithmetic or GST errors",
                    "Rates match Annual Rate Card",
                    "Authorized Standard Courier fee passes",
                ],
            ),
            invoice_bytes=s3_invoice,
            invoice_mime_type="image/png",
            reference_text=s3_rate_card,
        ),
    }


def list_sample_infos() -> list[SampleScenarioInfo]:
    """Return metadata for all built-in synthetic scenarios."""
    return [payload.info for payload in _build_all_samples().values()]


def get_sample_payload(sample_id: str) -> SampleScenarioPayload | None:
    """Look up a built-in synthetic scenario by ID."""
    return _build_all_samples().get(sample_id)
