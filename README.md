# 🛡️ BillGuard — AI-Powered Invoice Leak Auditor

### Stop overpaying. Start auditing intelligently.

**BillGuard** is a Generative AI-powered procurement and invoice auditing platform designed to help Micro, Small and Medium Enterprises (MSMEs) detect hidden financial leakages, supplier overcharges, billing inconsistencies, and unauthorised charges.

By combining Google's Gemini multimodal AI with deterministic financial verification using Python's `Decimal`, BillGuard transforms unstructured supplier invoices into actionable financial intelligence.

<p align="center">
  <a href="https://billguard-gnij.onrender.com">
    <strong>🚀 Live Demo</strong>
  </a>
  &nbsp; • &nbsp;
  <a href="https://github.com/nivedh77/billguard">
    <strong>💻 GitHub Repository</strong>
  </a>
</p>

---

## 📌 The Problem

Small businesses frequently receive supplier invoices through WhatsApp, email, scanned documents, and photographs.

Without dedicated procurement or accounting teams, they often struggle to identify:

- Unexpected price increases.
- Incorrect quantities and unit prices.
- Unapproved packing, handling, and delivery charges.
- Incorrect tax calculations.
- Duplicate invoice entries.
- Differences between purchase orders and supplier invoices.

Traditional accounting tools often depend on structured data and exact product descriptions.

BillGuard addresses this problem by using multimodal AI to understand inconsistent invoice formats and intelligently reconcile supplier documents.

## 💡 The Solution

BillGuard acts as an intelligent financial auditing assistant.

Upload a supplier invoice and optionally provide a purchase order, approved rate card, or previous invoice.

BillGuard analyses the documents, identifies discrepancies, calculates financial exposure, and generates evidence-based supplier clarification or credit-note requests.

**The objective is simple: help small businesses identify where their money is leaking.**

---

## ✨ Key Features

### 1. Multimodal AI Invoice Extraction
- Supports JPG, PNG, WEBP, and PDF invoices.
- Extracts vendor information, invoice metadata, line items, quantities, prices, and taxes.
- Uses Google's Gemini multimodal capabilities.
- Handles inconsistent invoice layouts.

### 2. Intelligent Purchase Order Reconciliation
- Compares supplier invoices against purchase orders.
- Supports rate-card and previous-bill comparisons.
- Uses semantic matching to identify differently worded products.
- Flags uncertain unit conversions for human verification.

### 3. Deterministic Financial Auditing
- Detects incorrect line-item arithmetic.
- Identifies price and quantity discrepancies.
- Detects unauthorised additional charges.
- Checks tax calculations and invoice totals.
- Identifies potential duplicate entries.

Financial calculations use Python's `decimal.Decimal` rather than relying on LLM-generated arithmetic.

### 4. Financial Leakage Detection

BillGuard provides a structured audit report containing:

- Total billed amount.
- Verified expected amount.
- Verified overcharges.
- Potential financial exposure.
- Risk indicators.
- Compliance-related warnings.

It distinguishes verified discrepancies from uncertain findings requiring human review.

### 5. AI-Generated Supplier Dispute Notices
- Generates professional supplier clarification messages.
- Creates credit-note request drafts.
- Supports WhatsApp-friendly and formal email formats.
- Grounds generated messages in identified audit discrepancies.

### 6. Exportable Audit Reports
- Export audit results as CSV.
- Review extracted invoice information.
- Maintain a structured record of identified discrepancies.

---

## 🧠 How It Works

BillGuard follows a hybrid AI architecture combining Generative AI with deterministic software verification.

```text
       SUPPLIER INVOICE
               |
               v
       DOCUMENT UPLOAD
               |
               v
      GEMINI MULTIMODAL AI
               |
               v
       STRUCTURED EXTRACTION
               |
               v
     SEMANTIC RECONCILIATION
               |
               v
     PYTHON DECIMAL ENGINE
               |
               v
       FINANCIAL AUDIT
               |
          +----+----+
          |         |
          v         v
      VERIFIED   POTENTIAL
      FINDINGS   EXPOSURE
          |         |
          +----+----+
               |
               v
       AUDIT DASHBOARD
               |
          +----+----+
          |         |
          v         v
     DISPUTE      CSV
     NOTICE      EXPORT
```

### Why Hybrid AI?

An LLM is excellent at understanding unstructured documents and identifying semantic relationships, but financial calculations require precision.

BillGuard separates these responsibilities:

| Component | Responsibility |
|---|---|
| Gemini AI | Document understanding and extraction |
| Gemini AI | Semantic product matching |
| Python Decimal | Financial calculations |
| FastAPI | Backend and API processing |
| Vanilla JavaScript | Interactive frontend |

**AI understands the documents. Deterministic code verifies the numbers.**

This separation reduces the risk of mathematical hallucinations.

---

## 🛠️ Technology Stack

| Technology | Purpose |
|---|---|
| Python 3.12 | Backend development |
| FastAPI | REST API and application server |
| Google Gemini API | Multimodal AI processing |
| Google GenAI SDK | Gemini integration |
| Pydantic | Structured data validation |
| Python Decimal | Precise financial calculations |
| HTML5 | Frontend structure |
| CSS3 | Styling and responsive layouts |
| Vanilla JavaScript | Frontend interactions |
| Pytest | Automated testing |
| Docker | Application containerisation |
| Render | Application deployment |

---

## 🧪 Demonstration Scenarios

BillGuard includes three synthetic demonstration scenarios.

| Scenario | What it demonstrates |
|---|---|
| PO Price Creep & Unit Trap | Price discrepancies, quantity issues, and uncertain unit mappings |
| Standalone PDF Math & Tax Leak | Arithmetic and tax inconsistencies |
| Verified Clean vs Rate Card | Correct identification of an invoice without verified overcharges |

All three scenarios use the live Gemini processing pipeline and deterministic financial audit engine.

### Testing Results

The development test suite recorded:

- 12 automated tests passed.
- API endpoint testing.
- Financial audit engine testing.
- Upload pipeline testing with stubbed Gemini responses.

Live production verification was also performed across all three synthetic scenarios.

---

## 🚀 Getting Started

### Prerequisites

- Python 3.12 or later.
- Git.
- Google AI Studio API key.

### 1. Clone the repository

```bash
git clone https://github.com/nivedh77/billguard.git
```

```bash
cd billguard
```

### 2. Create a virtual environment

Windows:

```bash
python -m venv .venv
.venv\Scripts\activate
```

Linux/macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Create a `.env` file in the project root.

```env
GEMINI_API_KEY=your_google_ai_studio_api_key
GEMINI_MODEL=gemini-flash-lite-latest
```

Never commit your `.env` file or expose API credentials publicly.

### 5. Start the application

```bash
uvicorn app.main:app --reload
```

Open:

```text
http://127.0.0.1:8000
```

---

## 🧪 Running Tests

Install development dependencies:

```bash
pip install -r requirements-dev.txt
```

Run the automated test suite:

```bash
pytest -v
```

The test suite covers the financial audit engine and API functionality.

---

## ☁️ Deployment

BillGuard is deployed using Render.

**Live application:**

https://billguard-gnij.onrender.com

The application can also be deployed using its included Dockerfile.

Configure `GEMINI_API_KEY` securely through the hosting provider's environment variables.

---

## 🔐 Security Considerations

- API credentials are configured through environment variables.
- Sensitive environment files are excluded from Git.
- Structured input validation uses Pydantic.
- Financial calculations are performed server-side.
- Generated CSV exports include formula-injection safeguards.
- Uncertain financial discrepancies are flagged for human verification.

---

## 🎯 Impact Area

**MSME Growth & Productivity**

BillGuard focuses on making procurement auditing more accessible to small businesses that cannot afford dedicated financial auditing teams.

Potential benefits include:

- Reduced unnoticed supplier overcharges.
- Better procurement transparency.
- Faster invoice verification.
- Improved financial accountability.
- More informed supplier negotiations.

---

## 🔮 Future Scope

Potential future improvements include:

- Multi-invoice batch auditing.
- Historical supplier price analytics.
- Procurement dashboards.
- Accounting software integrations.
- Supplier performance tracking.
- Advanced duplicate invoice detection.
- Multilingual invoice analysis.

---

## 👨‍💻 Author

**Nivedh M**

Information Technology Engineering Student  
Cochin University of Science and Technology (CUSAT)

GitHub: [@nivedh77](https://github.com/nivedh77)

---

## 📄 License

This project is intended for educational, demonstration, and innovation purposes.

Add an appropriate open-source license before granting others permission to reuse or distribute the code.

---

<p align="center">
  <strong>BillGuard — Every invoice deserves an audit.</strong>
  <br>
  Built to make financial transparency accessible to every business.
</p>
