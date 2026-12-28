(() => {
    const form = document.getElementById("paymentReportForm");
    if (!form) return;

    const folderSelect = document.getElementById("paymentReportFolder");
    const outlookStatus = document.getElementById("outlookStatus");
    const generateButton = document.getElementById("generatePaymentReport");
    const rulesModalElement = document.getElementById("paymentReportRulesModal");
    const rulesModal = bootstrap.Modal.getOrCreateInstance(rulesModalElement);
    let activeJobId = "";
    let pollTimer = null;

    const requestJson = async (url, options = {}) => {
        const response = await fetch(url, {
            credentials: "same-origin",
            ...options,
            headers: {
                "X-Requested-With": "XMLHttpRequest",
                ...(options.headers || {}),
            },
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || "Request could not be completed.");
        return data;
    };

    const setOutlookStatus = (message, tone = "info") => {
        outlookStatus.className = `alert alert-${tone} d-flex align-items-start gap-2`;
        outlookStatus.replaceChildren();
        const icon = document.createElement("i");
        icon.className = tone === "success" ? "fa-solid fa-circle-check mt-1" : tone === "danger" ? "fa-solid fa-triangle-exclamation mt-1" : "fa-solid fa-circle-info mt-1";
        icon.setAttribute("aria-hidden", "true");
        const text = document.createElement("span");
        text.textContent = message;
        outlookStatus.append(icon, text);
    };

    const splitPhrases = (value) => value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);

    const loadRules = async () => {
        const data = await requestJson("/payment/report/api/rules");
        document.getElementById("paymentReportIncludeRules").value = data.rules.include_keywords.join("\n");
        document.getElementById("paymentReportExcludeRules").value = data.rules.exclude_keywords.join("\n");
    };

    const loadFolders = async () => {
        folderSelect.disabled = true;
        generateButton.disabled = true;
        folderSelect.replaceChildren(new Option("Loading Outlook folders…", ""));
        setOutlookStatus("Connecting to Outlook Desktop…");
        try {
            const data = await requestJson("/payment/report/api/folders");
            folderSelect.replaceChildren(new Option("Choose an Outlook folder", ""));
            for (const folder of data.folders) {
                folderSelect.add(new Option(folder.path, folder.id));
            }
            folderSelect.disabled = data.folders.length === 0;
            setOutlookStatus(data.folders.length ? `Connected to ${data.account || "Outlook Desktop"}. Select one folder to continue.` : "No selectable mail folders were found in this Outlook profile.", data.folders.length ? "success" : "warning");
            syncGenerateButton();
        } catch (error) {
            folderSelect.replaceChildren(new Option("Outlook folders unavailable", ""));
            setOutlookStatus(error.message.includes("Windows host") ? "Live Outlook access requires the app to run on the Windows PC with Outlook configured. This Linux preview cannot connect to that desktop profile." : error.message, "warning");
        }
    };

    const syncGenerateButton = () => {
        generateButton.disabled = !folderSelect.value || !document.getElementById("paymentReportFrom").value || !document.getElementById("paymentReportTo").value || Boolean(activeJobId);
    };

    const dhakaParts = (value) => {
        const parts = new Intl.DateTimeFormat("en-CA", {
            timeZone: "Asia/Dhaka",
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
        }).formatToParts(value);
        return Object.fromEntries(parts.filter((part) => part.type !== "literal").map((part) => [part.type, Number(part.value)]));
    };

    const shiftDhakaDay = (parts, amount) => {
        const shifted = new Date(Date.UTC(parts.year, parts.month - 1, parts.day + amount));
        return { year: shifted.getUTCFullYear(), month: shifted.getUTCMonth() + 1, day: shifted.getUTCDate() };
    };

    const inputDateTime = (parts, hour, minute) => `${parts.year}-${String(parts.month).padStart(2, "0")}-${String(parts.day).padStart(2, "0")}T${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`;

    const applyRange = (range) => {
        const today = dhakaParts(new Date());
        const startParts = range === "yesterday" ? shiftDhakaDay(today, -1) : range === "last3days" ? shiftDhakaDay(today, -2) : today;
        const endParts = range === "yesterday" ? shiftDhakaDay(today, -1) : today;
        document.getElementById("paymentReportFrom").value = inputDateTime(startParts, 0, 0);
        document.getElementById("paymentReportTo").value = inputDateTime(endParts, 23, 59);
        syncGenerateButton();
    };

    const showJobResult = (job) => {
        const progress = document.getElementById("paymentReportProgress");
        const empty = document.getElementById("paymentReportEmpty");
        const result = document.getElementById("paymentReportResult");
        const badge = document.getElementById("paymentReportStatusBadge");
        const bar = document.getElementById("paymentReportProgressBar");
        const progressValue = document.getElementById("paymentReportProgressValue");
        const progressMessage = document.getElementById("paymentReportProgressMessage");
        const progressTrack = progress.querySelector('[role="progressbar"]');

        progress.classList.toggle("d-none", job.status === "completed" || job.status === "error");
        empty.classList.add("d-none");
        result.classList.toggle("d-none", job.status !== "completed");
        progressMessage.textContent = job.message || "Working…";
        const progressPercent = Number(job.progress || 0);
        bar.style.width = `${progressPercent}%`;
        progressValue.textContent = `${progressPercent}%`;
        progressTrack.setAttribute("aria-valuenow", String(progressPercent));
        badge.textContent = job.status === "error" ? "Needs attention" : job.status === "completed" ? (job.report_rows ? "Complete" : "No rows") : "Processing";
        badge.className = `badge border ${job.status === "error" ? "text-bg-danger" : job.status === "completed" && job.report_rows ? "text-bg-success" : "text-bg-light"}`;

        if (job.status === "completed") {
            activeJobId = "";
            document.getElementById("reportEmailCount").textContent = Number(job.email_count || 0).toLocaleString();
            document.getElementById("reportAttachmentCount").textContent = Number(job.attachment_count || 0).toLocaleString();
            document.getElementById("reportRowCount").textContent = Number(job.report_rows || 0).toLocaleString();
            document.getElementById("paymentReportFilenameResult").textContent = job.filename || "No workbook created";
            const downloadRow = document.getElementById("paymentReportDownloadRow");
            downloadRow.classList.toggle("d-none", !job.filename);
            document.getElementById("paymentReportDownload").href = job.filename ? `/payment/report/download/${encodeURIComponent(job.job_id)}` : "#";
            const message = document.getElementById("paymentReportMessage");
            message.textContent = job.message || "";
            message.classList.toggle("d-none", !job.message || Boolean(job.filename));
            if (job.skipped_attachments) {
                message.textContent = `${job.skipped_attachments} attachment(s) did not match the report data format and were skipped.`;
                message.classList.remove("d-none");
            }
            syncGenerateButton();
        } else if (job.status === "error") {
            activeJobId = "";
            badge.textContent = "Failed";
            const message = document.getElementById("paymentReportMessage");
            message.textContent = job.error || "Report generation failed.";
            message.classList.remove("d-none");
            result.classList.remove("d-none");
            syncGenerateButton();
        }
    };

    const pollJob = async () => {
        if (!activeJobId) return;
        try {
            const data = await requestJson(`/payment/report/progress/${encodeURIComponent(activeJobId)}`);
            showJobResult(data.job);
            if (data.job.status === "completed" || data.job.status === "error") {
                clearInterval(pollTimer);
                pollTimer = null;
            }
        } catch (error) {
            clearInterval(pollTimer);
            pollTimer = null;
            activeJobId = "";
            setOutlookStatus(error.message, "danger");
            syncGenerateButton();
        }
    };

    document.getElementById("refreshPaymentReportFolders").addEventListener("click", loadFolders);
    folderSelect.addEventListener("change", syncGenerateButton);
    document.getElementById("paymentReportFrom").addEventListener("change", syncGenerateButton);
    document.getElementById("paymentReportTo").addEventListener("change", syncGenerateButton);
    document.querySelectorAll("[data-range]").forEach((button) => button.addEventListener("click", () => applyRange(button.dataset.range)));
    document.getElementById("openPaymentReportRules").addEventListener("click", async () => {
        try {
            await loadRules();
            rulesModal.show();
        } catch (error) {
            setOutlookStatus(error.message, "warning");
        }
    });

    document.getElementById("paymentReportRulesForm").addEventListener("submit", async (event) => {
        event.preventDefault();
        const button = document.getElementById("savePaymentReportRules");
        button.disabled = true;
        try {
            const data = await requestJson("/payment/report/api/rules", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    include_keywords: splitPhrases(document.getElementById("paymentReportIncludeRules").value),
                    exclude_keywords: splitPhrases(document.getElementById("paymentReportExcludeRules").value),
                }),
            });
            document.getElementById("paymentReportIncludeRules").value = data.rules.include_keywords.join("\n");
            rulesModal.hide();
            setOutlookStatus("Body rules saved. Only messages whose body contains an include phrase will be considered.", "success");
        } catch (error) {
            setOutlookStatus(error.message, "danger");
        } finally {
            button.disabled = false;
        }
    });

    document.getElementById("resetPaymentReportRules").addEventListener("click", async () => {
        const button = document.getElementById("resetPaymentReportRules");
        button.disabled = true;
        try {
            const data = await requestJson("/payment/report/api/rules/reset", { method: "POST" });
            document.getElementById("paymentReportIncludeRules").value = data.rules.include_keywords.join("\n");
            document.getElementById("paymentReportExcludeRules").value = data.rules.exclude_keywords.join("\n");
            setOutlookStatus("Payment Report body rules reset; add an include phrase before generating.", "warning");
        } catch (error) {
            setOutlookStatus(error.message, "danger");
        } finally {
            button.disabled = false;
        }
    });

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (!form.reportValidity()) return;
        const button = generateButton;
        button.disabled = true;
        document.getElementById("paymentReportEmpty").classList.add("d-none");
        document.getElementById("paymentReportResult").classList.add("d-none");
        document.getElementById("paymentReportProgress").classList.remove("d-none");
        document.getElementById("paymentReportStatusBadge").textContent = "Starting";
        const data = Object.fromEntries(new FormData(form).entries());
        try {
            const response = await requestJson("/payment/report/generate", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(data),
            });
            activeJobId = response.job_id;
            await pollJob();
            if (activeJobId) pollTimer = window.setInterval(pollJob, 900);
        } catch (error) {
            document.getElementById("paymentReportProgress").classList.add("d-none");
            document.getElementById("paymentReportEmpty").classList.remove("d-none");
            setOutlookStatus(error.message, "danger");
            syncGenerateButton();
        }
    });

    const initialize = async () => {
        applyRange("today");
        try {
            await loadRules();
            await loadFolders();
        } catch (error) {
            setOutlookStatus(error.message, "warning");
        }
    };

    initialize();
})();
