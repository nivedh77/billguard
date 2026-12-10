(() => {
  "use strict";

  const state = {
    invoiceFile: null,
    refFile: null,
    samples: [],
    currentReport: null,
    activeFilter: "all",
    activeTab: "whatsapp",
    progressTimerId: null,
    stepTimerId: null,
    isRunning: false,
  };

  const els = {
    healthPill: document.getElementById("health-pill"),
    healthText: document.getElementById("health-text"),
    configBanner: document.getElementById("config-banner"),
    exportCsvBtn: document.getElementById("export-csv-btn"),
    resetBtn: document.getElementById("reset-btn"),

    invoiceDropzone: document.getElementById("invoice-dropzone"),
    invoiceInput: document.getElementById("invoice-file-input"),
    invoiceLabel: document.getElementById("invoice-drop-label"),
    invoiceMeta: document.getElementById("invoice-drop-meta"),
    clearInvoiceBtn: document.getElementById("clear-invoice-btn"),

    refDropzone: document.getElementById("ref-dropzone"),
    refInput: document.getElementById("ref-file-input"),
    refLabel: document.getElementById("ref-drop-label"),
    refMeta: document.getElementById("ref-drop-meta"),
    refTextInput: document.getElementById("ref-text-input"),
    clearRefBtn: document.getElementById("clear-ref-btn"),

    runAuditBtn: document.getElementById("run-audit-btn"),
    samplesGrid: document.getElementById("samples-grid"),

    progressSection: document.getElementById("progress-section"),
    progressTitle: document.getElementById("progress-title"),
    progressTimer: document.getElementById("progress-timer"),

    errorSection: document.getElementById("error-section"),
    errorMessage: document.getElementById("error-message"),

    resultsRoot: document.getElementById("results-root"),
    kpiTotalBilled: document.getElementById("kpi-total-billed"),
    kpiExpectedTotal: document.getElementById("kpi-expected-total"),
    kpiOvercharge: document.getElementById("kpi-overcharge"),
    kpiExposure: document.getElementById("kpi-exposure"),
    kpiOverallBadge: document.getElementById("kpi-overall-badge"),
    kpiRiskScore: document.getElementById("kpi-risk-score"),
    kpiSavingsPct: document.getElementById("kpi-savings-pct"),
    kpiDiscrepancyCount: document.getElementById("kpi-discrepancy-count"),
    kpiVerifyCount: document.getElementById("kpi-verify-count"),

    runTelemetry: document.getElementById("run-telemetry"),
    metaGrid: document.getElementById("meta-grid"),
    qualityNotesWrap: document.getElementById("quality-notes-wrap"),
    auditTableBody: document.getElementById("audit-table-body"),
    findingsList: document.getElementById("findings-list"),

    execSummaryBox: document.getElementById("exec-summary-box"),
    whatsappText: document.getElementById("whatsapp-text"),
    emailSubjectText: document.getElementById("email-subject-text"),
    emailBodyText: document.getElementById("email-body-text"),
    copyNoticeBtn: document.getElementById("copy-notice-btn"),

    previewModal: document.getElementById("preview-modal"),
    modalTitle: document.getElementById("modal-title"),
    modalSubtitle: document.getElementById("modal-subtitle"),
    modalBody: document.getElementById("modal-body"),
    closeModalBtn: document.getElementById("close-modal-btn"),
  };

  function escapeHtml(val) {
    if (val === null || val === undefined) return "";
    return String(val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function formatMoney(amountStr, currency, symbol) {
    if (amountStr === null || amountStr === undefined || amountStr === "") return "—";
    const num = Number(amountStr);
    const formatted = Number.isFinite(num)
      ? num.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      : String(amountStr);
    if (symbol) return `${symbol}${formatted}`;
    return currency ? `${currency} ${formatted}` : formatted;
  }

  function updateRunButtonState() {
    els.runAuditBtn.disabled = !state.invoiceFile || state.isRunning;
  }

  function setInvoiceFile(file) {
    state.invoiceFile = file || null;
    if (state.invoiceFile) {
      els.invoiceDropzone.classList.add("has-file");
      els.invoiceLabel.textContent = state.invoiceFile.name;
      els.invoiceMeta.textContent = `${formatBytes(state.invoiceFile.size)} • Ready for multimodal extraction`;
      els.clearInvoiceBtn.hidden = false;
    } else {
      els.invoiceDropzone.classList.remove("has-file");
      els.invoiceLabel.textContent = "Drop invoice image or PDF here, or click to browse";
      els.invoiceMeta.textContent = "Extracts line items, taxes, surcharges, and compliance fields";
      els.clearInvoiceBtn.hidden = true;
      els.invoiceInput.value = "";
    }
    updateRunButtonState();
  }

  function setRefFile(file) {
    state.refFile = file || null;
    if (state.refFile) {
      els.refDropzone.classList.add("has-file");
      els.refLabel.textContent = state.refFile.name;
      els.refMeta.textContent = `${formatBytes(state.refFile.size)} • Attached for semantic alignment`;
      els.clearRefBtn.hidden = false;
    } else {
      els.refDropzone.classList.remove("has-file");
      els.refLabel.textContent = "Attach PO / Rate Card file (PDF, image, CSV, TXT)";
      els.refMeta.textContent = "Optional — or paste line items below";
      els.clearRefBtn.hidden = !els.refTextInput.value.trim();
      els.refInput.value = "";
    }
  }

  function bindDropzone(dropzoneEl, inputEl, onSelect) {
    dropzoneEl.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        inputEl.click();
      }
    });
    dropzoneEl.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropzoneEl.classList.add("is-dragover");
    });
    dropzoneEl.addEventListener("dragleave", () => {
      dropzoneEl.classList.remove("is-dragover");
    });
    dropzoneEl.addEventListener("drop", (e) => {
      e.preventDefault();
      dropzoneEl.classList.remove("is-dragover");
      const files = e.dataTransfer && e.dataTransfer.files;
      if (files && files.length > 0) {
        onSelect(files[0]);
      }
    });
    inputEl.addEventListener("change", () => {
      if (inputEl.files && inputEl.files.length > 0) {
        onSelect(inputEl.files[0]);
      }
    });
  }

  function startProgress(label) {
    state.isRunning = true;
    updateRunButtonState();
    els.errorSection.hidden = true;
    els.resultsRoot.hidden = true;
    els.progressTitle.textContent = label;
    els.progressSection.hidden = false;

    const steps = [1, 2, 3, 4].map((n) => document.getElementById(`pstep-${n}`));
    steps.forEach((el, idx) => {
      el.classList.remove("pstep--active", "pstep--done");
      if (idx === 0) el.classList.add("pstep--active");
    });

    const startMs = performance.now();
    els.progressTimer.textContent = "0.0s";
    clearInterval(state.progressTimerId);
    clearInterval(state.stepTimerId);

    state.progressTimerId = setInterval(() => {
      const sec = (performance.now() - startMs) / 1000;
      els.progressTimer.textContent = `${sec.toFixed(1)}s`;
    }, 100);

    let activeIdx = 0;
    state.stepTimerId = setInterval(() => {
      if (activeIdx < steps.length - 1) {
        steps[activeIdx].classList.remove("pstep--active");
        steps[activeIdx].classList.add("pstep--done");
        activeIdx += 1;
        steps[activeIdx].classList.add("pstep--active");
      }
    }, 1800);
  }

  function stopProgress() {
    state.isRunning = false;
    updateRunButtonState();
    clearInterval(state.progressTimerId);
    clearInterval(state.stepTimerId);
    els.progressSection.hidden = true;
  }

  function showError(message) {
    els.errorMessage.textContent = message;
    els.errorSection.hidden = false;
    els.errorSection.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function renderHealth() {
    fetch("/api/health")
      .then((res) => res.json())
      .then((data) => {
        if (data.gemini_configured) {
          els.healthPill.className = "status-pill status-pill--ok";
          els.healthText.textContent = `Live AI Ready (${data.model})`;
          els.configBanner.hidden = true;
        } else {
          els.healthPill.className = "status-pill status-pill--warn";
          els.healthText.textContent = "GEMINI_API_KEY Not Configured";
          els.configBanner.hidden = false;
        }
      })
      .catch(() => {
        els.healthPill.className = "status-pill status-pill--warn";
        els.healthText.textContent = "Health Check Unreachable";
      });
  }

  function renderSamples(samples) {
    state.samples = samples;
    if (!samples || samples.length === 0) {
      els.samplesGrid.innerHTML = `<div class="sample-skeleton">No sample scenarios available.</div>`;
      return;
    }

    els.samplesGrid.innerHTML = samples
      .map(
        (s) => `
      <article class="sample-card">
        <div>
          <div class="sample-industry">${escapeHtml(s.industry)}</div>
          <h3 class="sample-title">${escapeHtml(s.title)}</h3>
          <p class="sample-subtitle">${escapeHtml(s.subtitle)}</p>
          <ul class="sample-highlights">
            ${s.highlights.map((h) => `<li>${escapeHtml(h)}</li>`).join("")}
          </ul>
        </div>
        <div class="sample-actions">
          <button type="button" class="btn btn-secondary btn-sm js-preview-sample" data-id="${escapeHtml(s.id)}">
            Preview Doc
          </button>
          <button type="button" class="btn btn-primary btn-sm js-run-sample" data-id="${escapeHtml(s.id)}">
            Run Live Audit
          </button>
        </div>
      </article>
    `
      )
      .join("");

    els.samplesGrid.querySelectorAll(".js-run-sample").forEach((btn) => {
      btn.addEventListener("click", () => runSampleAudit(btn.dataset.id));
    });

    els.samplesGrid.querySelectorAll(".js-preview-sample").forEach((btn) => {
      btn.addEventListener("click", () => openSamplePreview(btn.dataset.id));
    });
  }

  async function loadSamples() {
    try {
      const res = await fetch("/api/samples");
      if (!res.ok) throw new Error("Failed to load sample scenarios");
      const data = await res.json();
      renderSamples(data);
    } catch (err) {
      els.samplesGrid.innerHTML = `<div class="sample-skeleton">${escapeHtml(err.message)}</div>`;
    }
  }

  async function openSamplePreview(sampleId) {
    const sample = state.samples.find((s) => s.id === sampleId);
    if (!sample) return;

    els.modalTitle.textContent = sample.title;
    els.modalSubtitle.textContent = sample.subtitle;
    els.modalBody.innerHTML = "";

    const invUrl = `/api/samples/${encodeURIComponent(sampleId)}/invoice`;
    if (sample.invoice_filename.toLowerCase().endsWith(".pdf")) {
      els.modalBody.innerHTML += `
        <div>
          <div class="field-label" style="margin-bottom:6px;">Synthetic Invoice PDF (${escapeHtml(sample.invoice_filename)})</div>
          <iframe class="preview-frame" src="${invUrl}" title="Sample invoice PDF"></iframe>
        </div>
      `;
    } else {
      els.modalBody.innerHTML += `
        <div>
          <div class="field-label" style="margin-bottom:6px;">Synthetic Invoice Image (${escapeHtml(sample.invoice_filename)})</div>
          <img class="preview-img" src="${invUrl}" alt="${escapeHtml(sample.invoice_filename)}" />
        </div>
      `;
    }

    if (sample.reference_filename) {
      try {
        const refRes = await fetch(`/api/samples/${encodeURIComponent(sampleId)}/reference`);
        if (refRes.ok) {
          const refText = await refRes.text();
          els.modalBody.innerHTML += `
            <div>
              <div class="field-label" style="margin-bottom:6px;">Attached Reference (${escapeHtml(sample.reference_filename)})</div>
              <pre class="preview-ref-pre">${escapeHtml(refText)}</pre>
            </div>
          `;
        }
      } catch (_) {
        // Non-blocking preview error
      }
    }

    els.previewModal.hidden = false;
  }

  function closeModal() {
    els.previewModal.hidden = true;
    els.modalBody.innerHTML = "";
  }

  async function runCustomAudit() {
    if (!state.invoiceFile || state.isRunning) return;
    const formData = new FormData();
    formData.append("invoice_file", state.invoiceFile);

    const refTypeEl = document.querySelector('input[name="reference_type"]:checked');
    if (refTypeEl) {
      formData.append("reference_type", refTypeEl.value);
    }
    if (state.refFile) {
      formData.append("reference_file", state.refFile);
    }
    const refText = els.refTextInput.value.trim();
    if (refText) {
      formData.append("reference_text", refText);
    }

    startProgress(`Auditing ${state.invoiceFile.name} with Gemini & Python Decimal…`);
    try {
      const res = await fetch("/api/audit", { method: "POST", body: formData });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `Audit request failed (HTTP ${res.status})`);
      }
      renderReport(data);
    } catch (err) {
      showError(err.message || "Unexpected error during invoice audit.");
    } finally {
      stopProgress();
    }
  }

  async function runSampleAudit(sampleId) {
    if (state.isRunning) return;
    const sample = state.samples.find((s) => s.id === sampleId);
    startProgress(`Running live Gemini audit on "${sample ? sample.title : sampleId}"…`);
    try {
      const res = await fetch(`/api/audit/sample/${encodeURIComponent(sampleId)}`, {
        method: "POST",
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || `Sample audit failed (HTTP ${res.status})`);
      }
      renderReport(data);
    } catch (err) {
      showError(err.message || "Unexpected error while auditing sample scenario.");
    } finally {
      stopProgress();
    }
  }

  function statusBadgeHtml(status) {
    const map = {
      DISCREPANCIES_FOUND: ["badge--critical", "Discrepancies Found"],
      VERIFICATION_REQUIRED: ["badge--warning", "Verification Required"],
      VERIFIED_CLEAN: ["badge--ok", "Verified Clean"],
    };
    const [cls, label] = map[status] || ["badge--neutral", status];
    return `<span class="badge ${cls}">${escapeHtml(label)}</span>`;
  }

  function categoryLabel(category) {
    const map = {
      arithmetic_error: "Arithmetic",
      price_discrepancy: "Price Variance",
      quantity_discrepancy: "Qty Discrepancy",
      unapproved_charge: "Unapproved Fee",
      tax_inconsistency: "Tax Math",
      missing_information: "Missing Field",
      duplicate_entry: "Duplicate Risk",
      verification_required: "Verify Match/Unit",
      ai_observation: "AI Observation",
    };
    return map[category] || category;
  }

  function renderFindings(report) {
    const filter = state.activeFilter;
    const list = report.findings.filter((f) => {
      if (filter === "verified") return !f.requires_human_verification && f.severity !== "info";
      if (filter === "verify") return f.requires_human_verification;
      return true;
    });

    if (list.length === 0) {
      els.findingsList.innerHTML = `
        <div class="finding-card">
          <div class="finding-title">No findings in this view</div>
          <p class="finding-desc">All checked criteria for this filter passed cleanly.</p>
        </div>
      `;
      return;
    }

    const { currency, currency_symbol: sym } = report.kpis;
    els.findingsList.innerHTML = list
      .map((f) => {
        const verifiedAmt = Number(f.verified_financial_impact || 0);
        const potentialAmt = Number(f.potential_exposure || 0);
        let impactHtml = "";
        if (verifiedAmt > 0) {
          impactHtml = `<span class="finding-impact mono" style="color:var(--critical);">Verified Leak: ${escapeHtml(formatMoney(f.verified_financial_impact, currency, sym))}</span>`;
        } else if (potentialAmt > 0) {
          impactHtml = `<span class="finding-impact mono" style="color:var(--warn);">At Risk: ${escapeHtml(formatMoney(f.potential_exposure, currency, sym))}</span>`;
        }

        return `
        <article class="finding-card">
          <div class="finding-top">
            <div class="finding-badges">
              <span class="badge badge--${escapeHtml(f.severity)}">${escapeHtml(f.severity)}</span>
              <span class="badge badge--neutral">${escapeHtml(categoryLabel(f.category))}</span>
              ${f.requires_human_verification ? '<span class="badge badge--verify">Human Check</span>' : ""}
            </div>
            ${impactHtml}
          </div>
          <h3 class="finding-title">${escapeHtml(f.title)}</h3>
          <p class="finding-desc">${escapeHtml(f.description)}</p>
          ${
            f.expected_value || f.actual_value
              ? `<div class="finding-compare">
                  ${f.expected_value ? `<span><strong>Expected:</strong> <span class="mono">${escapeHtml(f.expected_value)}</span></span>` : ""}
                  ${f.actual_value ? `<span><strong>Billed:</strong> <span class="mono">${escapeHtml(f.actual_value)}</span></span>` : ""}
                </div>`
              : ""
          }
          ${
            f.source_evidence
              ? `<div class="finding-evidence"><strong>Evidence:</strong> ${escapeHtml(f.source_evidence)} <span class="mono">(${escapeHtml(f.confidence)} conf.)</span></div>`
              : ""
          }
        </article>
      `;
      })
      .join("");
  }

  function renderReport(report) {
    state.currentReport = report;
    els.exportCsvBtn.disabled = false;
    els.resetBtn.hidden = false;
    els.resultsRoot.hidden = false;

    const k = report.kpis;
    const inv = report.invoice_metadata;
    const sym = k.currency_symbol;
    const cur = k.currency;

    // KPI Cards
    els.kpiTotalBilled.textContent = formatMoney(k.total_billed, cur, sym);
    els.kpiExpectedTotal.textContent = formatMoney(k.verified_expected_total, cur, sym);
    els.kpiOvercharge.textContent = formatMoney(k.verified_overcharge_total, cur, sym);
    els.kpiExposure.textContent = formatMoney(k.potential_exposure_total, cur, sym);

    const overchargeNum = Number(k.verified_overcharge_total || 0);
    const exposureNum = Number(k.potential_exposure_total || 0);
    els.kpiOvercharge.className = `kpi-value mono ${overchargeNum > 0 ? "kpi-value--danger" : "kpi-value--ok"}`;
    els.kpiExposure.className = `kpi-value mono ${exposureNum > 0 ? "kpi-value--warn" : ""}`;

    els.kpiOverallBadge.outerHTML = `<span id="kpi-overall-badge">${statusBadgeHtml(k.overall_status)}</span>`;
    els.kpiOverallBadge = document.getElementById("kpi-overall-badge");
    els.kpiRiskScore.textContent = `Risk: ${k.risk_score}/100`;
    els.kpiSavingsPct.textContent = `${k.net_savings_percent}% leak`;
    els.kpiDiscrepancyCount.textContent = `${k.discrepancy_count} verified issue${k.discrepancy_count === 1 ? "" : "s"}`;
    els.kpiVerifyCount.textContent = `${k.verification_needed_count} item${k.verification_needed_count === 1 ? "" : "s"} flagged for review`;

    // Telemetry & Metadata
    els.runTelemetry.textContent = `${report.audit_id} • ${report.model_used} • ${(report.processing_ms / 1000).toFixed(2)}s`;

    const refLabel = report.reference_metadata
      ? `${report.reference_metadata.reference_type.replace("_", " ")} (${report.reference_metadata.reference_number || "Attached"})`
      : "None (Standalone Audit)";

    const metaFields = [
      ["Vendor", inv.vendor_name, !inv.vendor_name],
      ["Vendor Tax ID", inv.vendor_tax_id, !inv.vendor_tax_id],
      ["Invoice No.", inv.invoice_number, !inv.invoice_number],
      ["Invoice Date", inv.invoice_date, !inv.invoice_date],
      ["Payment Terms / Due", inv.due_date || inv.payment_terms, !(inv.due_date || inv.payment_terms)],
      ["PO Reference", inv.po_reference_number || "—", false],
      ["Reference Compared", refLabel, false],
      ["Currency", `${cur} ${sym ? `(${sym})` : ""}`, false],
    ];

    els.metaGrid.innerHTML = metaFields
      .map(
        ([label, val, missing]) => `
      <div class="meta-item">
        <dt>${escapeHtml(label)}</dt>
        <dd class="${missing ? "is-missing" : ""}">${escapeHtml(val || "Missing")}</dd>
      </div>
    `
      )
      .join("");

    if (inv.document_quality_notes && inv.document_quality_notes.length > 0) {
      els.qualityNotesWrap.hidden = false;
      els.qualityNotesWrap.innerHTML = `<strong>Document Quality Notes:</strong> ${inv.document_quality_notes.map(escapeHtml).join(" • ")}`;
    } else {
      els.qualityNotesWrap.hidden = true;
    }

    // Line-Item Audit Table
    if (report.line_items.length === 0) {
      els.auditTableBody.innerHTML = `
        <tr>
          <td colspan="10" style="text-align:center;color:var(--text-muted);padding:24px;">
            No structured line items were extracted from this document.
          </td>
        </tr>
      `;
    } else {
      els.auditTableBody.innerHTML = report.line_items
        .map((row) => {
          const rowCls = row.status === "critical" ? "row--critical" : row.status === "verify" ? "row--verify" : "";
          const badgeMap = {
            pass: ["badge--pass", "Pass"],
            warning: ["badge--warning", "Warning"],
            critical: ["badge--critical", "Critical"],
            verify: ["badge--verify", "Verify"],
          };
          const [bCls, bText] = badgeMap[row.status] || ["badge--neutral", row.status];

          let refHtml = `<span class="ref-match-meta">No reference</span>`;
          if (report.reference_metadata) {
            if (row.matched_ref_description) {
              const unitNote =
                row.unit_match_status === "different_units"
                  ? `<span style="color:var(--high);font-weight:600;">Unit differs (${escapeHtml(row.unit || "?")} vs ${escapeHtml(row.matched_ref_unit || "?")})</span>`
                  : `${escapeHtml(row.match_confidence)} match`;
              refHtml = `
                <div class="ref-match-box">
                  <span class="ref-match-title">${escapeHtml(row.matched_ref_description)}</span>
                  <span class="ref-match-meta mono">
                    ${row.matched_ref_quantity ? `${escapeHtml(row.matched_ref_quantity)} ${escapeHtml(row.matched_ref_unit || "")} @ ` : ""}
                    ${row.matched_ref_unit_price ? escapeHtml(formatMoney(row.matched_ref_unit_price, cur, sym)) : "—"}
                  </span>
                  <span class="ref-match-meta">${unitNote}</span>
                </div>
              `;
            } else {
              refHtml = `<span class="ref-match-meta" style="color:var(--warn);font-weight:600;">Unmatched in reference</span>`;
            }
          }

          const overNum = Number(row.verified_overcharge || 0);
          const expNum = Number(row.potential_exposure || 0);
          let impactCell = `<span class="mono" style="color:var(--text-muted);">${escapeHtml(formatMoney("0.00", cur, sym))}</span>`;
          if (overNum > 0) {
            impactCell = `<span class="mono" style="color:var(--critical);font-weight:700;">+${escapeHtml(formatMoney(row.verified_overcharge, cur, sym))}</span>`;
          } else if (expNum > 0) {
            impactCell = `<span class="mono" style="color:var(--warn);font-weight:600;">? ${escapeHtml(formatMoney(row.potential_exposure, cur, sym))}</span>`;
          }

          const taxDisplay = row.tax_amount
            ? `${formatMoney(row.tax_amount, cur, sym)}${row.tax_rate_percent ? ` (${row.tax_rate_percent}%)` : ""}`
            : row.tax_rate_percent
            ? `${row.tax_rate_percent}%`
            : "—";

          return `
          <tr class="${rowCls}">
            <td class="mono">${row.line_index}</td>
            <td>
              <div class="item-title">${escapeHtml(row.description)}</div>
              ${row.source_evidence ? `<div class="item-evidence">Source: "${escapeHtml(row.source_evidence)}"</div>` : ""}
              ${
                row.flags && row.flags.length
                  ? `<div class="flag-chip-row">${row.flags.map((fl) => `<span class="flag-chip">${escapeHtml(fl)}</span>`).join("")}</div>`
                  : ""
              }
            </td>
            <td class="num mono">${escapeHtml(row.quantity || "—")} ${escapeHtml(row.unit || "")}</td>
            <td class="num mono">${row.unit_price ? escapeHtml(formatMoney(row.unit_price, cur, sym)) : "—"}</td>
            <td class="num mono">${escapeHtml(taxDisplay)}</td>
            <td class="num mono">${row.stated_line_total ? escapeHtml(formatMoney(row.stated_line_total, cur, sym)) : "—"}</td>
            <td class="num mono">${row.computed_expected_total ? escapeHtml(formatMoney(row.computed_expected_total, cur, sym)) : "—"}</td>
            <td>${refHtml}</td>
            <td class="num">${impactCell}</td>
            <td><span class="badge ${bCls}">${escapeHtml(bText)}</span></td>
          </tr>
        `;
        })
        .join("");
    }

    // Findings & Dispute Notice
    renderFindings(report);
    els.execSummaryBox.textContent = report.dispute_messages.executive_summary;
    els.whatsappText.textContent = report.dispute_messages.whatsapp_message;
    els.emailSubjectText.textContent = report.dispute_messages.email_subject;
    els.emailBodyText.textContent = report.dispute_messages.email_body;

    els.resultsRoot.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function sanitizeCsvCell(value) {
    let text = value === null || value === undefined ? "" : String(value);
    if (/^[=+\-@\t\r]/.test(text)) {
      text = `'${text}`;
    }
    return `"${text.replace(/"/g, '""')}"`;
  }

  function exportCsv() {
    if (!state.currentReport) return;
    const r = state.currentReport;
    const rows = [
      ["BillGuard Audit Report", r.audit_id, "Vendor", r.invoice_metadata.vendor_name || "Missing", "Invoice No", r.invoice_metadata.invoice_number || "Missing"],
      ["Total Billed", r.kpis.total_billed, "Expected Payable", r.kpis.verified_expected_total, "Verified Overcharge", r.kpis.verified_overcharge_total],
      [],
      ["Line #", "Description", "Qty", "Unit", "Unit Price", "Tax Rate %", "Tax Amount", "Stated Total", "Computed Expected", "Matched Reference", "Status", "Verified Overcharge", "Potential Exposure", "Flags"],
    ];

    for (const item of r.line_items) {
      rows.push([
        item.line_index,
        item.description,
        item.quantity || "",
        item.unit || "",
        item.unit_price || "",
        item.tax_rate_percent || "",
        item.tax_amount || "",
        item.stated_line_total || "",
        item.computed_expected_total || "",
        item.matched_ref_description || "",
        item.status,
        item.verified_overcharge,
        item.potential_exposure,
        (item.flags || []).join("; "),
      ]);
    }

    if (r.findings.length > 0) {
      rows.push([]);
      rows.push(["Finding ID", "Severity", "Category", "Title", "Expected", "Actual", "Verified Impact", "Potential Exposure", "Human Check Required", "Description"]);
      for (const f of r.findings) {
        rows.push([
          f.finding_id,
          f.severity,
          f.category,
          f.title,
          f.expected_value || "",
          f.actual_value || "",
          f.verified_financial_impact,
          f.potential_exposure,
          f.requires_human_verification ? "YES" : "NO",
          f.description,
        ]);
      }
    }

    const csv = rows.map((row) => row.map(sanitizeCsvCell).join(",")).join("\r\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    const safeInv = (r.invoice_metadata.invoice_number || r.audit_id).replace(/[^a-zA-Z0-9_-]/g, "_");
    link.download = `billguard_${safeInv}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  async function copyActiveNotice() {
    if (!state.currentReport) return;
    const dm = state.currentReport.dispute_messages;
    const text =
      state.activeTab === "whatsapp"
        ? dm.whatsapp_message
        : `Subject: ${dm.email_subject}\n\n${dm.email_body}`;
    try {
      await navigator.clipboard.writeText(text);
      const original = els.copyNoticeBtn.textContent;
      els.copyNoticeBtn.textContent = "Copied!";
      setTimeout(() => {
        els.copyNoticeBtn.textContent = original;
      }, 1600);
    } catch (_) {
      showError("Clipboard permission denied. Select and copy the message text manually.");
    }
  }

  function resetAll() {
    setInvoiceFile(null);
    setRefFile(null);
    els.refTextInput.value = "";
    els.clearRefBtn.hidden = true;
    state.currentReport = null;
    els.resultsRoot.hidden = true;
    els.errorSection.hidden = true;
    els.exportCsvBtn.disabled = true;
    els.resetBtn.hidden = true;
  }

  // Wire event listeners
  bindDropzone(els.invoiceDropzone, els.invoiceInput, setInvoiceFile);
  bindDropzone(els.refDropzone, els.refInput, setRefFile);

  els.clearInvoiceBtn.addEventListener("click", () => setInvoiceFile(null));
  els.clearRefBtn.addEventListener("click", () => {
    els.refTextInput.value = "";
    setRefFile(null);
  });
  els.refTextInput.addEventListener("input", () => {
    els.clearRefBtn.hidden = !(state.refFile || els.refTextInput.value.trim());
  });

  els.runAuditBtn.addEventListener("click", runCustomAudit);
  els.exportCsvBtn.addEventListener("click", exportCsv);
  els.resetBtn.addEventListener("click", resetAll);
  els.copyNoticeBtn.addEventListener("click", copyActiveNotice);

  document.querySelectorAll(".pill-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".pill-btn").forEach((b) => b.classList.remove("is-active"));
      btn.classList.add("is-active");
      state.activeFilter = btn.dataset.filter;
      if (state.currentReport) renderFindings(state.currentReport);
    });
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      state.activeTab = target;
      document.querySelectorAll(".tab-btn").forEach((b) => {
        const active = b.dataset.tab === target;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-selected", String(active));
      });
      document.getElementById("panel-whatsapp").hidden = target !== "whatsapp";
      document.getElementById("panel-email").hidden = target !== "email";
    });
  });

  els.closeModalBtn.addEventListener("click", closeModal);
  els.previewModal.addEventListener("click", (e) => {
    if (e.target === els.previewModal) closeModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !els.previewModal.hidden) closeModal();
  });

  renderHealth();
  loadSamples();
})();
