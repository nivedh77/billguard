# BillGuard — AI-Powered MSME Procurement & Invoice Leak Auditor

BillGuard is a neuro-symbolic financial auditing application for MSMEs. It accepts supplier invoices (`JPG`, `PNG`, `WEBP`, `PDF`) alongside optional Purchase Orders, Approved Rate Cards, or Previous Bills, uses **Google Gemini Flash** for multimodal document extraction and semantic item alignment, and executes **100% deterministic Python `Decimal`** verification to uncover profit leakage without LLM math hallucinations.

## Why BillGuard

Small businesses lose 3%–8% of net margin to unverified vendor billing leaks:
- **Arithmetic & tax padding** on line subtotals, GST/VAT slabs, and grand totals.
- **Silent unit-price & quantity creep** hidden behind abbreviated vendor item descriptions (`"Cu-Tube 10mm Grade A"` vs `"10mm Copper Pipe"`).
- **Unit swaps** (`pkt` vs `box`) where BillGuard explicitly refuses to invent unit conversions and flags rows for human sign-off.
- **Unapproved surcharges** (packing, handling, express freight), **missing tax IDs**, and **duplicate entries**.

## Architecture

1. **Multimodal Extraction & Semantic Alignment (`app/gemini_client.py`)**
   - Uses the official `google-genai` Python SDK with `types.Part.from_bytes()` and strict Pydantic `response_schema`.
   - Extracts printed figures verbatim with source evidence snippets and confidence indicators.
2. **Deterministic Audit Engine (`app/audit_engine.py`)**
   - Uses Python `decimal.Decimal` (`ROUND_HALF_UP`) to partition and verify line math, tax math, price/quantity variance, authorized charges, duplicates, and missing compliance fields without double counting.
3. **Grounded Supplier Notice Drafting (`app/gemini_client.py`)**
   - Generates concise WhatsApp and formal Email credit-note requests grounded strictly in Python-verified findings.
4. **Lightweight SaaS UI (`app/static/`)**
   - Single-container FastAPI app serving semantic HTML5, CSS3, and Vanilla JS with CSV export, copy-to-clipboard, and 3 live synthetic demonstration scenarios (`app/samples.py`).

## Local Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
```

Set your Gemini API key in `.env` (never commit `.env`):

```env
GEMINI_API_KEY=your_key_here
GEMINI_MODEL=gemini-flash-lite-latest
```

Run locally and run tests:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8080
pytest -v
```

## Google Cloud Run Deployment

```bash
gcloud run deploy billguard \
  --source . \
  --platform managed \
  --region asia-south1 \
  --allow-unauthenticated \
  --set-env-vars GEMINI_MODEL=gemini-flash-lite-latest \
  --set-secrets GEMINI_API_KEY=GEMINI_API_KEY:latest
```
