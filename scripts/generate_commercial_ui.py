import sys
from pathlib import Path

html_content = r'''{% extends "base.html" %}

{% block title %}IR Unbill Hub | Robi Axiata Limited{% endblock %}

{% block extra_head %}
<!-- Modern Commercial FinTech Design System -->
<style>
    :root {
        --bg-page: #f8fafc;
        --bg-surface: #ffffff;
        --border-color: #e2e8f0;
        --border-subtle: #f1f5f9;
        --border-hover: #cbd5e1;
        --text-primary: #0f172a;
        --text-secondary: #475569;
        --text-muted: #94a3b8;
        --brand-primary: #2563eb;
        --brand-primary-hover: #1d4ed8;
        --brand-success: #10b981;
        --brand-danger: #ef4444;
        --brand-warning: #f59e0b;
        --brand-indigo: #4f46e5;
        --radius-sm: 6px;
        --radius-md: 10px;
        --radius-lg: 14px;
        --shadow-sm: 0 1px 2px 0 rgba(0, 0, 0, 0.05);
        --shadow-md: 0 4px 6px -1px rgba(0, 0, 0, 0.07), 0 2px 4px -2px rgba(0, 0, 0, 0.05);
    }

    body {
        background-color: var(--bg-page);
        color: var(--text-primary);
        font-family: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    }

    /* Top Command Header */
    .comm-top-header {
        background: #ffffff;
        border-bottom: 1px solid var(--border-color);
        padding: 0.75rem 1.25rem;
        margin: -1rem -1rem 1rem -1rem;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 1rem;
        flex-wrap: wrap;
    }

    .comm-header-title {
        display: flex;
        align-items: center;
        gap: 0.75rem;
    }

    .comm-header-icon {
        width: 38px;
        height: 38px;
        background: linear-gradient(135deg, #1e3a8a 0%, #2563eb 100%);
        color: #ffffff;
        border-radius: var(--radius-sm);
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 1.15rem;
        box-shadow: 0 2px 4px rgba(37, 99, 235, 0.2);
    }

    .comm-header-title h1 {
        font-size: 1.15rem;
        font-weight: 800;
        letter-spacing: -0.02em;
        margin: 0;
        color: var(--text-primary);
        line-height: 1.2;
    }

    .comm-header-title p {
        font-size: 0.74rem;
        color: var(--text-secondary);
        margin: 0;
    }

    .comm-header-actions {
        display: flex;
        align-items: center;
        gap: 0.5rem;
        flex-wrap: wrap;
    }

    /* 4 Top KPI Counters Strip */
    .kpi-strip-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
        gap: 0.75rem;
        margin-bottom: 0.9rem;
    }

    .kpi-stat-card {
        background: #ffffff;
        border: 1px solid var(--border-color);
        border-radius: var(--radius-sm);
        padding: 0.65rem 0.85rem;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.75rem;
    }

    .kpi-stat-label {
        font-size: 0.68rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.03em;
        color: var(--text-muted);
        margin-bottom: 0.15rem;
    }

    .kpi-stat-value {
        font-size: 1.05rem;
        font-weight: 800;
        color: var(--text-primary);
        font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    }

    .kpi-stat-icon {
        width: 32px;
        height: 32px;
        border-radius: 6px;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 0.9rem;
        flex-shrink: 0;
    }

    /* Commercial Master Tab Navigation */
    .master-tab-bar {
        display: flex;
        align-items: center;
        gap: 0.35rem;
        border-bottom: 1px solid var(--border-color);
        margin-bottom: 0.9rem;
        padding-bottom: 0.2rem;
    }

    .master-tab-btn {
        background: none;
        border: none;
        padding: 0.45rem 0.9rem;
        font-size: 0.82rem;
        font-weight: 600;
        color: var(--text-secondary);
        border-radius: var(--radius-sm);
        cursor: pointer;
        display: inline-flex;
        align-items: center;
        gap: 0.45rem;
        transition: all 0.15s ease;
    }

    .master-tab-btn:hover {
        background: #f1f5f9;
        color: var(--text-primary);
    }

    .master-tab-btn.active {
        background: #eff6ff;
        color: var(--brand-primary);
        font-weight: 700;
    }

    /* ======================================================== */
    /* ULTRA-COMPACT 4-INPUT STRIP (HEIGHT ~48px)               */
    /* ======================================================== */
    .compact-inputs-bar {
        background: #ffffff;
        border: 1px solid var(--border-color);
        border-radius: var(--radius-md);
        padding: 0.5rem 0.75rem;
        margin-bottom: 1rem;
        box-shadow: 0 1px 2px rgba(0, 0, 0, 0.03);
    }

    .compact-inputs-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
        gap: 0.65rem;
        align-items: center;
    }

    .compact-slot-pill {
        background: #f8fafc;
        border: 1px solid var(--border-color);
        border-radius: var(--radius-sm);
        padding: 0.35rem 0.6rem;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.45rem;
        transition: all 0.15s ease;
    }

    .compact-slot-pill:hover {
        border-color: var(--border-hover);
        background: #ffffff;
    }

    .compact-slot-main {
        display: flex;
        align-items: center;
        gap: 0.45rem;
        min-width: 0;
        flex: 1;
    }

    .compact-slot-icon {
        width: 24px;
        height: 24px;
        border-radius: 4px;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 0.72rem;
        flex-shrink: 0;
    }

    .compact-slot-meta {
        display: flex;
        flex-direction: column;
        line-height: 1.15;
        min-width: 0;
        overflow: hidden;
    }

    .compact-slot-title {
        font-size: 0.74rem;
        font-weight: 700;
        color: var(--text-primary);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }

    .compact-slot-badge {
        font-size: 0.65rem;
        font-weight: 600;
        white-space: nowrap;
    }

    .compact-slot-actions {
        display: flex;
        align-items: center;
        gap: 0.25rem;
        flex-shrink: 0;
    }

    /* ======================================================== */
    /* PHASE 1 & PHASE 2 WORKFLOW CONTAINERS                    */
    /* ======================================================== */
    .phases-container {
        display: flex;
        flex-direction: column;
        gap: 1rem;
        margin-bottom: 1.25rem;
    }

    .phase-card {
        background: #ffffff;
        border-radius: var(--radius-md);
        box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);
        overflow: hidden;
    }

    .phase-1-card {
        border: 1.5px solid #86efac;
        background: linear-gradient(180deg, #f0fdf4 0%, #ffffff 120px);
    }

    .phase-2-card {
        border: 1.5px solid #93c5fd;
        background: linear-gradient(180deg, #eff6ff 0%, #ffffff 120px);
    }

    .phase-card-header {
        padding: 0.75rem 1rem;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.75rem;
        flex-wrap: wrap;
        border-bottom: 1px solid rgba(0, 0, 0, 0.06);
    }

    .phase-header-left {
        display: flex;
        align-items: center;
        gap: 0.65rem;
    }

    .phase-step-tag {
        font-size: 0.7rem;
        font-weight: 800;
        letter-spacing: 0.03em;
        padding: 0.2rem 0.5rem;
        border-radius: 4px;
        text-transform: uppercase;
    }

    .phase-title {
        font-size: 0.98rem;
        font-weight: 800;
        color: var(--text-primary);
        margin: 0;
    }

    .phase-subtitle {
        font-size: 0.72rem;
        color: var(--text-secondary);
        margin: 0;
    }

    .phase-card-body {
        padding: 0.9rem 1rem;
    }

    /* Gateway Primary Banner (Inside Phase 1) */
    .gateway-banner-row {
        background: #ffffff;
        border: 1.5px solid #bbf7d0;
        border-radius: var(--radius-sm);
        padding: 0.75rem 0.95rem;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 1rem;
        flex-wrap: wrap;
        margin-bottom: 0.85rem;
        box-shadow: 0 1px 2px rgba(16, 185, 129, 0.08);
    }

    .gateway-info-box {
        display: flex;
        align-items: center;
        gap: 0.75rem;
    }

    .gateway-icon-badge {
        width: 42px;
        height: 42px;
        background: #10b981;
        color: #ffffff;
        border-radius: 8px;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 1.25rem;
        flex-shrink: 0;
        box-shadow: 0 2px 4px rgba(16, 185, 129, 0.25);
    }

    .gateway-title-text {
        font-size: 0.92rem;
        font-weight: 800;
        color: #065f46;
        margin: 0 0 0.15rem 0;
    }

    .gateway-sub-text {
        font-size: 0.72rem;
        color: #047857;
        margin: 0;
        font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    }

    .gateway-actions-strip {
        display: flex;
        align-items: center;
        gap: 0.45rem;
        flex-wrap: wrap;
    }

    /* Output Section & 4 Cards */
    .output-cards-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(215px, 1fr));
        gap: 0.65rem;
    }

    .output-card-item {
        background-color: #ffffff;
        border: 1px solid var(--border-color);
        border-radius: var(--radius-sm);
        padding: 0.65rem 0.8rem;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        gap: 0.5rem;
        position: relative;
        transition: all 0.15s ease;
    }

    .output-card-item:hover {
        border-color: var(--border-hover);
        box-shadow: var(--shadow-sm);
    }

    .output-card-item::before {
        content: "";
        position: absolute;
        left: 0;
        top: 0;
        bottom: 0;
        width: 3.5px;
        border-radius: var(--radius-sm) 0 0 var(--radius-sm);
    }

    .output-card-item.card-green::before { background-color: #10b981; }
    .output-card-item.card-red::before { background-color: #ef4444; }
    .output-card-item.card-amber::before { background-color: #f59e0b; }
    .output-card-item.card-blue::before { background-color: #3b82f6; }

    /* Phase 2 Posting & Decline Deliverables (4 Deliverable Cards) */
    .phase2-deliverables-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(270px, 1fr));
        gap: 0.75rem;
        margin-top: 0.85rem;
    }

    .phase2-file-card {
        background: #ffffff;
        border: 1px solid var(--border-color);
        border-radius: var(--radius-sm);
        padding: 0.7rem 0.85rem;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        gap: 0.6rem;
    }

    .phase2-posting-card {
        border-left: 4px solid #10b981;
    }

    .phase2-decline-card {
        border-left: 4px solid #ef4444;
    }

    .phase2-corp-card {
        border-left: 4px solid #f59e0b;
    }

    .phase2-ind-card {
        border-left: 4px solid #4f46e5;
    }

    /* Fixed MSISDN Strip Inside Phase 2 */
    .fixed-decline-bar {
        background: #ffffff;
        border: 1px solid #bfdbfe;
        border-radius: var(--radius-sm);
        padding: 0.5rem 0.75rem;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.75rem;
        flex-wrap: wrap;
    }

    .fixed-decline-input-group {
        display: flex;
        align-items: center;
        gap: 0.45rem;
        flex: 1;
        min-width: 280px;
    }

    /* Enterprise Table & Explorer */
    .explorer-panel {
        background: #ffffff;
        border: 1px solid var(--border-color);
        border-radius: var(--radius-md);
        box-shadow: 0 1px 2px rgba(0, 0, 0, 0.03);
        overflow: hidden;
    }

    .explorer-toolbar {
        padding: 0.65rem 0.95rem;
        background: #f8fafc;
        border-bottom: 1px solid var(--border-color);
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.75rem;
        flex-wrap: wrap;
    }

    .explorer-subnav {
        display: flex;
        align-items: center;
        gap: 0.25rem;
        flex-wrap: wrap;
    }

    .subnav-pill {
        border: 1px solid transparent;
        background: none;
        padding: 0.25rem 0.6rem;
        border-radius: 4px;
        font-size: 0.74rem;
        font-weight: 600;
        color: var(--text-secondary);
        cursor: pointer;
    }

    .subnav-pill:hover {
        background: #e2e8f0;
        color: var(--text-primary);
    }

    .subnav-pill.active {
        background: #2563eb;
        color: #ffffff;
        font-weight: 700;
    }

    .enterprise-table-wrapper {
        max-height: 480px;
        overflow: auto;
    }

    .enterprise-table {
        width: 100%;
        margin-bottom: 0;
        font-size: 0.76rem;
        border-collapse: separate;
        border-spacing: 0;
    }

    .enterprise-table th {
        position: sticky;
        top: 0;
        background: #f8fafc;
        color: #334155;
        font-weight: 700;
        padding: 0.45rem 0.65rem;
        border-bottom: 1px solid var(--border-color);
        z-index: 2;
        white-space: nowrap;
        font-size: 0.72rem;
    }

    .enterprise-table td {
        padding: 0.38rem 0.65rem;
        border-bottom: 1px solid #f1f5f9;
        white-space: nowrap;
        vertical-align: middle;
    }

    .enterprise-table tr:hover td {
        background-color: #f8fafc;
    }

    .btn-xs {
        font-size: 0.7rem;
        padding: 0.15rem 0.45rem;
        height: 24px;
        line-height: 1;
        display: inline-flex;
        align-items: center;
        gap: 0.25rem;
    }

    .dollar-rate-chip {
        display: inline-flex;
        align-items: center;
        gap: 0.35rem;
        background: #f8fafc;
        border: 1px solid var(--border-color);
        border-radius: var(--radius-sm);
        padding: 0.15rem 0.45rem;
        font-size: 0.72rem;
        font-weight: 600;
    }

    .dollar-rate-chip input {
        width: 58px;
        height: 20px;
        border: 1px solid var(--border-color);
        border-radius: 3px;
        font-size: 0.72rem;
        padding: 0.1rem 0.25rem;
        font-weight: 700;
        text-align: right;
    }
</style>
{% endblock %}

{% block content %}
<!-- Commercial Top Command Header -->
<div class="comm-top-header">
    <div class="comm-header-title">
        <div class="comm-header-icon">
            <i class="fa-solid fa-layer-group"></i>
        </div>
        <div>
            <h1>IR Unbill Hub</h1>
            <p>Enterprise Roaming Unbill Deduction, Settlement &amp; Billing Posting Portal</p>
        </div>
    </div>

    <div class="comm-header-actions">
        <!-- USD Rate Setting -->
        <div class="dollar-rate-chip" title="USD Exchange Rate for $$$ Column">
            <span class="text-success fw-bold"><i class="fa-solid fa-dollar-sign"></i> Rate:</span>
            <input type="number" step="0.01" min="1" id="dollarRateInput" value="{{ dollar_rate }}">
            <button type="button" class="btn btn-xs btn-outline-secondary" onclick="saveDollarRate()">
                Save
            </button>
        </div>

        <!-- Template Modal Button -->
        <button type="button" class="btn btn-xs btn-outline-secondary" data-bs-toggle="modal" data-bs-target="#templateModal">
            <i class="fa-solid fa-table me-1"></i> Template
        </button>

        <!-- New Day (Reset Daily Data) Button -->
        <button type="button" class="btn btn-xs btn-outline-danger fw-bold" onclick="confirmResetDailyData()" title="Clear yesterday's Daily Unbill &amp; Previous Deductions to start fresh today">
            <i class="fa-solid fa-arrows-rotate me-1"></i> New Day (Clear Daily)
        </button>

        <a href="{{ url_for('dashboard.dashboard', team='ir') }}" class="btn btn-xs btn-outline-secondary">
            <i class="fa-solid fa-arrow-left me-1"></i> Dashboard
        </a>
    </div>
</div>

<!-- 4 Top KPI Counters Strip -->
<div class="kpi-strip-grid">
    <div class="kpi-stat-card">
        <div>
            <div class="kpi-stat-label">Total MSISDN</div>
            <div class="kpi-stat-value" id="kpiTotalMSISDN">{{ "{:,}".format(kpi_metrics.total_msisdn) }}</div>
        </div>
        <div class="kpi-stat-icon bg-primary-subtle text-primary">
            <i class="fa-solid fa-mobile-screen"></i>
        </div>
    </div>

    <div class="kpi-stat-card">
        <div>
            <div class="kpi-stat-label">Current Balance</div>
            <div class="kpi-stat-value" id="kpiCurrentBalance">৳ {{ "{:,.2f}".format(kpi_metrics.total_current_balance) }}</div>
        </div>
        <div class="kpi-stat-icon bg-warning-subtle text-warning">
            <i class="fa-solid fa-wallet"></i>
        </div>
    </div>

    <div class="kpi-stat-card">
        <div>
            <div class="kpi-stat-label">Unbilled Amount</div>
            <div class="kpi-stat-value" id="kpiUnbilledAmount">৳ {{ "{:,.2f}".format(kpi_metrics.total_unbilled_amount) }}</div>
        </div>
        <div class="kpi-stat-icon bg-info-subtle text-info">
            <i class="fa-solid fa-receipt"></i>
        </div>
    </div>

    <div class="kpi-stat-card">
        <div>
            <div class="kpi-stat-label">Credit Exposure</div>
            <div class="kpi-stat-value" id="kpiCreditExposure">৳ {{ "{:,.2f}".format(kpi_metrics.total_credit_exposure) }}</div>
        </div>
        <div class="kpi-stat-icon bg-success-subtle text-success">
            <i class="fa-solid fa-scale-balanced"></i>
        </div>
    </div>
</div>

<!-- Master Tab Navigation -->
<div class="master-tab-bar">
    <button type="button" class="master-tab-btn active" id="tabNavDaily" onclick="switchMasterTab('daily')">
        <i class="fa-solid fa-bolt-lightning text-primary"></i> Daily Operations (Step 1 &amp; Step 2)
    </button>
    <button type="button" class="master-tab-btn" id="tabNavExplorer" onclick="switchMasterTab('explorer')">
        <i class="fa-solid fa-table-columns text-info"></i> Data Explorer &amp; Search
    </button>
    <button type="button" class="master-tab-btn" id="tabNavRules" onclick="switchMasterTab('rules')">
        <i class="fa-solid fa-sliders text-warning"></i> Rules &amp; Fixed Recipients
    </button>
</div>

<!-- ======================================================== -->
<!-- TAB 1: DAILY OPERATIONS (STEP 1 & STEP 2)               -->
<!-- ======================================================== -->
<div id="panelDailyOperations">

    <!-- 1. ULTRA-COMPACT 4 SOURCE INPUTS STRIP -->
    <div class="compact-inputs-bar">
        <div class="compact-inputs-grid">
            <!-- Slot 1: Robi Roaming Subscribers -->
            <div class="compact-slot-pill" id="slotCard-roaming_subscribers">
                <div class="compact-slot-main">
                    <div class="compact-slot-icon bg-danger-subtle text-danger">
                        <i class="fa-solid fa-sim-card"></i>
                    </div>
                    <div class="compact-slot-meta">
                        <div class="compact-slot-title">Robi Subscribers</div>
                        <div class="compact-slot-badge text-muted">
                            {% if sources.roaming_subscribers %}
                            <span class="text-success fw-bold"><i class="fa-solid fa-circle-check"></i> {{ "{:,}".format(sources.roaming_subscribers.row_count) }} recs</span>
                            {% else %}
                            <span class="text-secondary">Empty</span>
                            {% endif %}
                        </div>
                    </div>
                </div>
                <div class="compact-slot-actions">
                    <input type="file" id="fileInput-roaming_subscribers" class="d-none" accept=".xlsx,.xls" onchange="handleFileSelected('roaming_subscribers')">
                    <button type="button" class="btn btn-xs btn-outline-primary" onclick="triggerFileInput('roaming_subscribers')" title="Upload Robi file">
                        <i class="fa-solid fa-upload"></i>
                    </button>
                    {% if sources.roaming_subscribers %}
                    <button type="button" class="btn btn-xs btn-outline-danger" onclick="deleteSourceFile('roaming_subscribers')" title="Delete Robi file">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                    {% endif %}
                    <button type="button" class="btn btn-xs btn-outline-secondary" onclick="openPasswordModal('robi')" title="Robi Excel Password">
                        <i class="fa-solid fa-key"></i>
                    </button>
                </div>
            </div>

            <!-- Slot 2: Airtel IR Local Info -->
            <div class="compact-slot-pill" id="slotCard-airtel_roaming">
                <div class="compact-slot-main">
                    <div class="compact-slot-icon bg-primary-subtle text-primary">
                        <i class="fa-solid fa-sim-card"></i>
                    </div>
                    <div class="compact-slot-meta">
                        <div class="compact-slot-title">Airtel IR Local</div>
                        <div class="compact-slot-badge text-muted">
                            {% if sources.airtel_roaming %}
                            <span class="text-success fw-bold"><i class="fa-solid fa-circle-check"></i> {{ "{:,}".format(sources.airtel_roaming.row_count) }} recs</span>
                            {% else %}
                            <span class="text-secondary">Empty</span>
                            {% endif %}
                        </div>
                    </div>
                </div>
                <div class="compact-slot-actions">
                    <input type="file" id="fileInput-airtel_roaming" class="d-none" accept=".xlsx,.xls" onchange="handleFileSelected('airtel_roaming')">
                    <button type="button" class="btn btn-xs btn-outline-primary" onclick="triggerFileInput('airtel_roaming')" title="Upload Airtel file">
                        <i class="fa-solid fa-upload"></i>
                    </button>
                    {% if sources.airtel_roaming %}
                    <button type="button" class="btn btn-xs btn-outline-danger" onclick="deleteSourceFile('airtel_roaming')" title="Delete Airtel file">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                    {% endif %}
                    <button type="button" class="btn btn-xs btn-outline-secondary" onclick="openPasswordModal('airtel')" title="Airtel Excel Password">
                        <i class="fa-solid fa-key"></i>
                    </button>
                </div>
            </div>

            <!-- Slot 3: Daily Unbill File -->
            <div class="compact-slot-pill" id="slotCard-unbill_file">
                <div class="compact-slot-main">
                    <div class="compact-slot-icon bg-success-subtle text-success">
                        <i class="fa-solid fa-file-invoice"></i>
                    </div>
                    <div class="compact-slot-meta">
                        <div class="compact-slot-title">Daily Unbill File</div>
                        <div class="compact-slot-badge text-muted">
                            {% if sources.unbill_file %}
                            <span class="text-success fw-bold"><i class="fa-solid fa-circle-check"></i> {{ "{:,}".format(sources.unbill_file.row_count) }} recs</span>
                            {% else %}
                            <span class="text-secondary">Empty (Daily)</span>
                            {% endif %}
                        </div>
                    </div>
                </div>
                <div class="compact-slot-actions">
                    <input type="file" id="fileInput-unbill_file" class="d-none" accept=".xlsx,.xls,.csv" onchange="handleFileSelected('unbill_file')">
                    <button type="button" class="btn btn-xs btn-outline-success" onclick="triggerFileInput('unbill_file')" title="Upload Daily Unbill (.csv/.xlsx)">
                        <i class="fa-solid fa-upload"></i>
                    </button>
                    {% if sources.unbill_file %}
                    <button type="button" class="btn btn-xs btn-outline-danger" onclick="deleteSourceFile('unbill_file')" title="Delete Daily Unbill">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                    {% endif %}
                </div>
            </div>

            <!-- Slot 4: Previous Easypay Deduction -->
            <div class="compact-slot-pill" id="slotCard-previous_deduction">
                <div class="compact-slot-main">
                    <div class="compact-slot-icon bg-info-subtle text-info">
                        <i class="fa-solid fa-clock-rotate-left"></i>
                    </div>
                    <div class="compact-slot-meta">
                        <div class="compact-slot-title">Previous Easypay</div>
                        <div class="compact-slot-badge text-muted">
                            {% if sources.previous_deduction %}
                            <span class="text-info fw-bold"><i class="fa-solid fa-circle-check"></i> {{ "{:,}".format(sources.previous_deduction.row_count) }} recs</span>
                            {% else %}
                            <span class="text-secondary">Empty</span>
                            {% endif %}
                        </div>
                    </div>
                </div>
                <div class="compact-slot-actions">
                    <input type="file" id="fileInput-previous_deduction" class="d-none" accept=".xlsx,.xls,.csv" onchange="handleFileSelected('previous_deduction')">
                    <button type="button" class="btn btn-xs btn-outline-info" onclick="triggerFileInput('previous_deduction')" title="Upload Easypay Result File">
                        <i class="fa-solid fa-upload"></i>
                    </button>
                    <button type="button" class="btn btn-xs btn-outline-secondary" data-bs-toggle="modal" data-bs-target="#pasteDeductionsModal" title="Paste Easypay text">
                        <i class="fa-solid fa-paste"></i>
                    </button>
                    {% if sources.previous_deduction %}
                    <button type="button" class="btn btn-xs btn-outline-danger" onclick="deleteSourceFile('previous_deduction')" title="Delete Easypay data">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                    {% endif %}
                </div>
            </div>
        </div>
    </div>

    <!-- 2. PHASE 1 & PHASE 2 WORKFLOWS -->
    <div class="phases-container">

        <!-- ======================================================== -->
        <!-- PHASE 1: EASY PAY GATEWAY DEDUCTION & CLASSIFICATION     -->
        <!-- ======================================================== -->
        <div class="phase-card phase-1-card">
            <div class="phase-card-header">
                <div class="phase-header-left">
                    <span class="phase-step-tag bg-success text-white">Phase 1</span>
                    <div>
                        <h2 class="phase-title">Output Reports &amp; Downloads</h2>
                        <p class="phase-subtitle">4 Dedicated Classification Workbooks &amp; Easy Pay Gateway Deliverable</p>
                    </div>
                </div>

                <div class="d-flex align-items-center gap-2">
                    <button type="button" class="btn btn-sm btn-success fw-bold px-3 py-1 shadow-sm" id="btnProcessReports" onclick="executeProcessReports()" title="Run classification pipeline and regenerate all reports with newly uploaded data">
                        <i class="fa-solid fa-bolt me-1"></i> Generate All Reports &amp; Deductions
                    </button>
                </div>
            </div>

            <div class="phase-card-body">
                <!-- 1. Main Gateway Deliverable Banner -->
                <div class="gateway-banner-row">
                    <div class="gateway-info-box">
                        <div class="gateway-icon-badge">
                            <i class="fa-solid fa-file-invoice-dollar"></i>
                        </div>
                        <div>
                            <div class="gateway-title-text">
                                Easy Pay Gateway Deduction File (.txt &amp; .csv)
                                <span class="badge {% if reports_meta and reports_meta.easypay_deduction and reports_meta.easypay_deduction.count > 0 %}bg-success{% else %}bg-secondary{% endif %} rounded-pill ms-1" id="badgeEasyPayCount">
                                    {{ reports_meta.easypay_deduction.count if reports_meta and reports_meta.easypay_deduction else 0 }} Ready
                                </span>
                            </div>
                            <div class="gateway-sub-text">
                                Gateway Format: CardNo,Exp2,USD,MSISDNIRUB (No spaces, direct upload)
                            </div>
                        </div>
                    </div>

                    <div class="gateway-actions-strip">
                        <a href="{{ url_for('ir_unbill.download_file', target='easypay_txt') }}" 
                           class="btn btn-sm btn-success fw-bold shadow-sm {% if not reports_meta or not reports_meta.easypay_deduction or reports_meta.easypay_deduction.count == 0 %}disabled{% endif %}" 
                           id="btnDownloadEasyPayTxt" title="Download formatted .txt">
                            <i class="fa-solid fa-download me-1"></i> Download .TXT
                        </a>

                        <a href="{{ url_for('ir_unbill.download_file', target='easypay_csv') }}" 
                           class="btn btn-sm btn-outline-success fw-semibold {% if not reports_meta or not reports_meta.easypay_deduction or reports_meta.easypay_deduction.count == 0 %}disabled{% endif %}" 
                           id="btnDownloadEasyPayCsv" title="Download .csv">
                            <i class="fa-solid fa-file-csv me-1"></i> .CSV
                        </a>

                        <button type="button" 
                                class="btn btn-sm btn-outline-dark fw-semibold {% if not reports_meta or not reports_meta.easypay_deduction or reports_meta.easypay_deduction.count == 0 %}disabled{% endif %}" 
                                id="btnCopyEasyPayTxt" onclick="copyEasyPayContent()" title="Copy all TXT rows to clipboard">
                            <i class="fa-regular fa-copy me-1"></i> Copy TXT
                        </button>

                        <button type="button" class="btn btn-sm btn-outline-primary" onclick="viewInExplorer('easypay')" title="Preview Gateway records">
                            <i class="fa-solid fa-eye me-1"></i> View
                        </button>
                    </div>
                </div>

                <!-- 2. The 4 Dedicated Output Workbooks (Simultaneously Generated) -->
                <div class="output-cards-grid mt-2">
                    <!-- 1. Working File -->
                    <div class="output-card-item card-green">
                        <div>
                            <div class="d-flex align-items-center justify-content-between mb-1">
                                <span class="fw-bold text-dark" style="font-size:0.83rem;">
                                    <i class="fa-solid fa-file-excel text-success me-1"></i> Working File
                                </span>
                                <span class="badge {% if reports_meta and reports_meta.working_file and reports_meta.working_file.count > 0 %}bg-success{% else %}bg-secondary{% endif %}" id="badgeWorkingCount" style="font-size:0.7rem;">
                                    {{ "{:,}".format(reports_meta.working_file.count) if reports_meta and reports_meta.working_file else 0 }} records
                                </span>
                            </div>
                            <div class="text-muted" style="font-size:0.7rem; line-height:1.25;">
                                Eligible for deduction (Valid Card &amp; Active Expiry)
                            </div>
                        </div>
                        <div class="d-flex align-items-center justify-content-between pt-2 border-top mt-2">
                            <a href="{{ url_for('ir_unbill.download_file', target='working') }}" 
                               class="btn btn-xs btn-success fw-semibold {% if not reports_meta or not reports_meta.working_file or reports_meta.working_file.count == 0 %}disabled{% endif %}" 
                               id="btnDownloadWorking" title="Download Working_File.xlsx">
                                <i class="fa-solid fa-download me-1"></i> Download Excel
                            </a>
                            <button type="button" class="btn btn-xs btn-outline-secondary" onclick="viewInExplorer('working')" title="Preview in table">
                                <i class="fa-solid fa-eye me-1"></i> View
                            </button>
                        </div>
                    </div>

                    <!-- 2. Don't Deduct File -->
                    <div class="output-card-item card-red">
                        <div>
                            <div class="d-flex align-items-center justify-content-between mb-1">
                                <span class="fw-bold text-dark" style="font-size:0.83rem;">
                                    <i class="fa-solid fa-ban text-danger me-1"></i> Don't Deduct
                                </span>
                                <span class="badge {% if reports_meta and (reports_meta.dont_deduct_file or reports_meta.dont_deduct) and (reports_meta.dont_deduct_file.count if reports_meta.dont_deduct_file else reports_meta.dont_deduct.count) > 0 %}bg-danger{% else %}bg-secondary{% endif %}" id="badgeDontDeductCount" style="font-size:0.7rem;">
                                    {{ "{:,}".format(reports_meta.dont_deduct_file.count if reports_meta.dont_deduct_file else (reports_meta.dont_deduct.count if reports_meta.dont_deduct else 0)) if reports_meta else 0 }} records
                                </span>
                            </div>
                            <div class="text-muted" style="font-size:0.7rem; line-height:1.25;">
                                Excluded (No Card, Expired, Previous Deductions)
                            </div>
                        </div>
                        <div class="d-flex align-items-center justify-content-between pt-2 border-top mt-2">
                            <a href="{{ url_for('ir_unbill.download_file', target='dont_deduct') }}" 
                               class="btn btn-xs btn-danger fw-semibold {% if not reports_meta or not (reports_meta.dont_deduct_file or reports_meta.dont_deduct) %}disabled{% endif %}" 
                               id="btnDownloadDontDeduct" title="Download Dont_Deduct_File.xlsx">
                                <i class="fa-solid fa-download me-1"></i> Download Excel
                            </a>
                            <button type="button" class="btn btn-xs btn-outline-secondary" onclick="viewInExplorer('dont_deduct')" title="Preview in table">
                                <i class="fa-solid fa-eye me-1"></i> View
                            </button>
                        </div>
                    </div>

                    <!-- 3. Card Expiry File -->
                    <div class="output-card-item card-amber">
                        <div>
                            <div class="d-flex align-items-center justify-content-between mb-1">
                                <span class="fw-bold text-dark" style="font-size:0.83rem;">
                                    <i class="fa-solid fa-calendar-xmark text-warning me-1"></i> Card Expiry
                                </span>
                                <span class="badge {% if reports_meta and (reports_meta.card_expiry_file or reports_meta.card_expiry) and (reports_meta.card_expiry_file.count if reports_meta.card_expiry_file else reports_meta.card_expiry.count) > 0 %}bg-warning text-dark{% else %}bg-secondary{% endif %}" id="badgeCardExpiryCount" style="font-size:0.7rem;">
                                    {{ "{:,}".format(reports_meta.card_expiry_file.count if reports_meta.card_expiry_file else (reports_meta.card_expiry.count if reports_meta.card_expiry else 0)) if reports_meta else 0 }} expired
                                </span>
                            </div>
                            <div class="text-muted" style="font-size:0.7rem; line-height:1.25;">
                                Filtered records with expired credit/debit cards
                            </div>
                        </div>
                        <div class="d-flex align-items-center justify-content-between pt-2 border-top mt-2">
                            <a href="{{ url_for('ir_unbill.download_file', target='card_expiry') }}" 
                               class="btn btn-xs btn-warning text-dark fw-semibold {% if not reports_meta or not (reports_meta.card_expiry_file or reports_meta.card_expiry) %}disabled{% endif %}" 
                               id="btnDownloadCardExpiry" title="Download Card_Expiry_File.xlsx">
                                <i class="fa-solid fa-download me-1"></i> Download Excel
                            </a>
                            <button type="button" class="btn btn-xs btn-outline-secondary" onclick="viewInExplorer('card_expiry')" title="Preview in table">
                                <i class="fa-solid fa-eye me-1"></i> View
                            </button>
                        </div>
                    </div>

                    <!-- 4. Daily Unbill File -->
                    <div class="output-card-item card-blue">
                        <div>
                            <div class="d-flex align-items-center justify-content-between mb-1">
                                <span class="fw-bold text-dark" style="font-size:0.83rem;">
                                    <i class="fa-solid fa-file-invoice-dollar text-primary me-1"></i> Daily Unbill
                                </span>
                                <span class="badge {% if kpi_metrics and kpi_metrics.total_msisdn > 0 %}bg-primary{% elif reports_meta and (reports_meta.daily_unbill_file or reports_meta.daily_unbill) %}bg-primary{% else %}bg-secondary{% endif %}" id="badgeDailyUnbillCount" style="font-size:0.7rem;">
                                    {{ "{:,}".format(kpi_metrics.total_msisdn if kpi_metrics and kpi_metrics.total_msisdn else (reports_meta.daily_unbill_file.count if reports_meta and reports_meta.daily_unbill_file else 0)) }} rows
                                </span>
                            </div>
                            <div class="text-muted" style="font-size:0.7rem; line-height:1.25;">
                                Standardized Daily Unbilled subscriber dataset
                            </div>
                        </div>
                        <div class="d-flex align-items-center justify-content-between pt-2 border-top mt-2">
                            <a href="{{ url_for('ir_unbill.download_file', target='unbill') }}" 
                               class="btn btn-xs btn-primary fw-semibold {% if not (manifest and manifest.sources and manifest.sources.unbill_file) %}disabled{% endif %}" 
                               id="btnDownloadDailyUnbill" title="Download Daily_Unbill_File.xlsx">
                                <i class="fa-solid fa-download me-1"></i> Download Excel
                            </a>
                            <button type="button" class="btn btn-xs btn-outline-secondary" onclick="viewInExplorer('unbill')" title="Preview in table">
                                <i class="fa-solid fa-eye me-1"></i> View
                            </button>
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <!-- ======================================================== -->
        <!-- PHASE 2: SETTLEMENT, BILLING POSTING & DECLINE REPORTS  -->
        <!-- ======================================================== -->
        <div class="phase-card phase-2-card">
            <div class="phase-card-header">
                <div class="phase-header-left">
                    <span class="phase-step-tag bg-primary text-white">Phase 2</span>
                    <div>
                        <h2 class="phase-title">Settlement, Billing Posting &amp; Decline Reports Hub</h2>
                        <p class="phase-subtitle">Input EasyPay deduction results (Paste or Upload) to generate Billing Posting (RIRSBILL), Decline SMS, Corp Mail &amp; Ind Declined List</p>
                    </div>
                </div>

                <div class="d-flex align-items-center gap-2">
                    <button type="button" class="btn btn-sm btn-primary fw-bold text-white px-3 shadow-sm" id="btnExecuteStep2" onclick="executeStep2Process()">
                        <i class="fa-solid fa-bolt me-1"></i> Process EasyPay &amp; Generate Phase 2
                    </button>
                </div>
            </div>

            <div class="phase-card-body">
                <!-- 1. Dedicated EasyPay Settlement Input Hub -->
                <div class="card mb-3 border shadow-none" style="background: #ffffff; border-color: #cbd5e1 !important; border-radius: 6px;">
                    <div class="card-header py-1 px-3 d-flex align-items-center justify-content-between flex-wrap gap-2" style="background: #f8fafc; border-bottom: 1px solid #e2e8f0;">
                        <div class="d-flex align-items-center gap-2">
                            <span class="badge bg-primary text-white fw-bold" style="font-size:0.7rem;">EasyPay Data Input</span>
                            <div class="btn-group btn-group-sm" role="group">
                                <button type="button" class="btn btn-outline-primary active py-0 px-2 fw-semibold" id="btnModePaste" onclick="switchStep2InputMode('paste')" style="font-size:0.72rem;">
                                    <i class="fa-solid fa-paste me-1"></i> Paste Records
                                </button>
                                <button type="button" class="btn btn-outline-primary py-0 px-2 fw-semibold" id="btnModeUpload" onclick="switchStep2InputMode('upload')" style="font-size:0.72rem;">
                                    <i class="fa-solid fa-file-excel me-1"></i> Upload File (.xlsx/.csv)
                                </button>
                            </div>
                        </div>

                        <div>
                            {% if manifest.step2 and manifest.step2.settlement_filename %}
                            <span class="badge bg-white text-dark border px-2 py-1" style="font-size:0.72rem;">
                                <i class="fa-solid fa-circle-check text-success me-1"></i> Current Settlement: <strong>{{ manifest.step2.settlement_filename }}</strong> ({{ manifest.step2.settlement_rows_loaded or manifest.step2.total_settled or 0 }} rows)
                            </span>
                            {% elif manifest.sources and manifest.sources.previous_deduction and manifest.sources.previous_deduction.original_filename %}
                            <span class="badge bg-white text-dark border px-2 py-1" style="font-size:0.72rem;">
                                <i class="fa-solid fa-file-lines text-primary me-1"></i> Source File: <strong>{{ manifest.sources.previous_deduction.original_filename }}</strong> ({{ manifest.sources.previous_deduction.row_count or 0 }} rows)
                            </span>
                            {% else %}
                            <span class="badge bg-white text-muted border px-2 py-1" style="font-size:0.72rem;">
                                <i class="fa-solid fa-circle-info text-secondary me-1"></i> Paste EasyPay results or choose Excel file
                            </span>
                            {% endif %}
                        </div>
                    </div>

                    <div class="card-body p-2 pb-2">
                        <!-- Paste Panel -->
                        <div id="step2PasteSection">
                            <div class="d-flex justify-content-between align-items-center mb-1">
                                <label for="step2PasteInput" class="form-label text-muted mb-0" style="font-size:0.72rem;">
                                    <i class="fa-regular fa-clipboard text-primary me-1"></i> <strong>Paste EasyPay Results:</strong> Copy rows directly from EasyPay web table or Excel and paste here (MSISDN, Amount, Status, A. Code...):
                                </label>
                                <button type="button" class="btn btn-link text-danger p-0 text-decoration-none" style="font-size:0.71rem;" onclick="clearStep2Paste()">
                                    <i class="fa-solid fa-trash-can me-1"></i> Clear
                                </button>
                            </div>
                            <textarea id="step2PasteInput" class="form-control form-control-sm py-1" rows="3" style="font-size:0.75rem; font-family: ui-monospace, SFMono-Regular, Consolas, monospace;" placeholder="Paste EasyPay rows here... e.g.&#10;8801819322442&#9;125.00&#9;Approved&#9;028374&#10;8801817182525&#9;80.50&#9;Declined&#9;Card Inactive"></textarea>
                        </div>

                        <!-- Upload Panel -->
                        <div id="step2UploadSection" style="display:none;">
                            <div class="d-flex align-items-center gap-2 p-2 border rounded bg-light">
                                <input type="file" id="step2FileInput" class="form-control form-control-sm bg-white" accept=".xlsx,.xls,.xlsm,.csv,.txt" style="font-size:0.76rem;">
                                <span class="text-muted" style="font-size:0.71rem; white-space:nowrap;">Supports EasyPay Settlement Excel or CSV</span>
                            </div>
                        </div>

                        <!-- Controls sub-row -->
                        <div class="d-flex flex-wrap align-items-center justify-content-between gap-2 mt-2 pt-2 border-top">
                            <!-- Fixed SMS Recipients -->
                            <div class="d-flex align-items-center gap-2">
                                <span class="text-danger fw-bold" style="font-size:0.74rem; white-space:nowrap;">
                                    <i class="fa-solid fa-phone-volume me-1"></i> Fixed SMS Recipients (স্থায়ী নম্বর):
                                </span>
                                <input type="text" id="inlineFixedRecipientsInput" class="form-control form-control-sm py-0" style="width: 250px; font-size: 0.74rem; font-family: ui-monospace, SFMono-Regular, Consolas, monospace;" placeholder="8801844170355, 8801817182525">
                                <button type="button" class="btn btn-xs btn-outline-danger fw-bold" onclick="saveInlineFixedRecipients()">
                                    <i class="fa-solid fa-floppy-disk me-1"></i> Save
                                </button>
                            </div>

                            <!-- Scope and Process Trigger -->
                            <div class="d-flex align-items-center gap-2">
                                <select id="step2ScopeSelect" class="form-select form-select-sm" style="width: auto; font-size: 0.74rem; font-weight: 600;">
                                    <option value="all">Scope: All Settlement Rows</option>
                                    <option value="unbill">Scope: Current Unbill Batch Only</option>
                                </select>
                                <button type="button" class="btn btn-sm btn-primary fw-bold text-white px-3 shadow-sm" onclick="executeStep2Process()">
                                    <i class="fa-solid fa-bolt me-1"></i> Process EasyPay &amp; Generate Phase 2
                                </button>
                            </div>
                        </div>
                    </div>
                </div>

                <!-- 2. Deliverables Cards Grid (4 Deliverables) -->
                <div class="phase2-deliverables-grid">
                    <!-- Posting File Card -->
                    <div class="phase2-file-card phase2-posting-card">
                        <div>
                            <div class="d-flex align-items-center justify-content-between mb-1">
                                <span class="fw-bold text-success" style="font-size:0.84rem;">
                                    <i class="fa-solid fa-file-invoice me-1"></i> Billing Posting File
                                </span>
                                <span class="badge bg-success rounded-pill" id="badgeStep2Approved" style="font-size:0.68rem;">
                                    <span id="countStep2Approved">{% if manifest.step2 and manifest.step2.approved_count is not none %}{{ manifest.step2.approved_count }}{% else %}0{% endif %}</span> Approved
                                </span>
                            </div>
                            <div class="text-muted" style="font-size:0.71rem;">
                                File Name: <code class="text-dark bg-light px-1 border rounded">RIRSBILL _YYYYMMDD_01</code>
                            </div>
                        </div>

                        <div class="d-flex align-items-center gap-1 flex-wrap pt-2 border-top">
                            <a href="{{ url_for('ir_unbill.download_file', target='posting_xlsx') }}" 
                               class="btn btn-xs btn-success fw-bold {% if not manifest.step2 or not manifest.step2.approved_count %}disabled{% endif %}" 
                               id="btnDownloadPostingXlsx" title="Download RIRSBILL Excel">
                                <i class="fa-solid fa-file-excel me-1"></i> .XLSX
                            </a>
                            <a href="{{ url_for('ir_unbill.download_file', target='posting_csv') }}" 
                               class="btn btn-xs btn-outline-success fw-semibold {% if not manifest.step2 or not manifest.step2.approved_count %}disabled{% endif %}" 
                               id="btnDownloadPostingCsv" title="Download RIRSBILL CSV">
                                <i class="fa-solid fa-file-csv me-1"></i> .CSV
                            </a>
                            <button type="button" 
                                    class="btn btn-xs btn-outline-dark fw-semibold {% if not manifest.step2 or not manifest.step2.approved_count %}disabled{% endif %}" 
                                    id="btnCopyPostingTsv" onclick="copyStep2PostingContent()" title="Copy posting table">
                                <i class="fa-regular fa-copy me-1"></i> Copy
                            </button>
                            <button type="button" class="btn btn-xs btn-outline-primary" onclick="viewInExplorer('posting')" title="View in table">
                                <i class="fa-solid fa-eye me-1"></i> View
                            </button>
                        </div>
                    </div>

                    <!-- Decline SMS Card -->
                    <div class="phase2-file-card phase2-decline-card">
                        <div>
                            <div class="d-flex align-items-center justify-content-between mb-1">
                                <span class="fw-bold text-danger" style="font-size:0.84rem;">
                                    <i class="fa-solid fa-comment-sms me-1"></i> Decline SMS Generator
                                </span>
                                <span class="badge bg-danger rounded-pill" id="badgeStep2Declined" style="font-size:0.68rem;">
                                    <span id="countStep2Declined">{% if manifest.step2 and manifest.step2.declined_count is not none %}{{ manifest.step2.declined_count }}{% else %}0{% endif %}</span> Declined + Fixed
                                </span>
                            </div>
                            <div class="text-muted" style="font-size:0.71rem;">
                                File Name: <code class="text-dark bg-light px-1 border rounded">Decline_SMS_YYYYMMDD_01</code>
                            </div>
                        </div>

                        <div class="d-flex align-items-center gap-1 flex-wrap pt-2 border-top">
                            <a href="{{ url_for('ir_unbill.download_file', target='decline_sms_csv') }}" 
                               class="btn btn-xs btn-danger fw-bold text-white {% if not manifest.step2 or not manifest.step2.declined_count %}disabled{% endif %}" 
                               id="btnDownloadDeclineCsv" title="Download Decline SMS (.csv)">
                                <i class="fa-solid fa-file-csv me-1"></i> .CSV
                            </a>
                            <a href="{{ url_for('ir_unbill.download_file', target='decline_sms_xlsx') }}" 
                               class="btn btn-xs btn-outline-danger fw-semibold {% if not manifest.step2 or not manifest.step2.declined_count %}disabled{% endif %}" 
                               id="btnDownloadDeclineXlsx" title="Download Decline SMS (.xlsx)">
                                <i class="fa-solid fa-file-excel me-1"></i> .XLSX
                            </a>
                            <button type="button" 
                                    class="btn btn-xs btn-outline-dark fw-semibold {% if not manifest.step2 or not manifest.step2.declined_count %}disabled{% endif %}" 
                                    id="btnCopyDeclineTsv" onclick="copyStep2DeclineContent()" title="Copy SMS table">
                                <i class="fa-regular fa-copy me-1"></i> Copy
                            </button>
                            <button type="button" class="btn btn-xs btn-outline-primary" onclick="viewInExplorer('decline_sms')" title="View in table">
                                <i class="fa-solid fa-eye me-1"></i> View
                            </button>
                        </div>
                    </div>

                    <!-- Deliverable 3: Corp Mail Report (Corporate Declined with KAM, ERM, TEAM_LEAD) -->
                    <div class="phase2-file-card phase2-corp-card">
                        <div>
                            <div class="d-flex align-items-center justify-content-between mb-1">
                                <span class="fw-bold text-warning-emphasis" style="font-size:0.84rem;">
                                    <i class="fa-solid fa-building me-1 text-warning"></i> Corp Mail Report
                                </span>
                                <span class="badge bg-warning text-dark rounded-pill" id="badgeStep2Corp" style="font-size:0.68rem;">
                                    <span id="countStep2Corp">{% if manifest.step2 and manifest.step2.corp_declined_count is not none %}{{ manifest.step2.corp_declined_count }}{% else %}0{% endif %}</span> Corporate
                                </span>
                            </div>
                            <div class="text-muted" style="font-size:0.71rem;">
                                KAM, ERM, TEAM_LEAD: <code class="text-dark bg-light px-1 border rounded">Corp Mail_DD_MM_YY.xlsx</code>
                            </div>
                        </div>

                        <div class="d-flex align-items-center gap-1 flex-wrap pt-2 border-top">
                            <a href="{{ url_for('ir_unbill.download_file', target='corp_mail_xlsx') }}" 
                               class="btn btn-xs btn-warning fw-bold text-dark {% if not manifest.step2 or not manifest.step2.corp_declined_count %}disabled{% endif %}" 
                               id="btnDownloadCorpMailXlsx" title="Download Corp Mail Excel">
                                <i class="fa-solid fa-file-excel me-1"></i> .XLSX
                            </a>
                            <button type="button" 
                                    class="btn btn-xs btn-outline-dark fw-semibold {% if not manifest.step2 or not manifest.step2.corp_declined_count %}disabled{% endif %}" 
                                    id="btnCopyCorpTsv" onclick="copyStep2CorpContent()" title="Copy Corp Mail table">
                                <i class="fa-regular fa-copy me-1"></i> Copy
                            </button>
                            <button type="button" class="btn btn-xs btn-outline-primary" onclick="viewInExplorer('corp_mail')" title="View in table">
                                <i class="fa-solid fa-eye me-1"></i> View
                            </button>
                        </div>
                    </div>

                    <!-- Deliverable 4: Ind Declined List (Individual Declined without Master Account) -->
                    <div class="phase2-file-card phase2-ind-card">
                        <div>
                            <div class="d-flex align-items-center justify-content-between mb-1">
                                <span class="fw-bold" style="font-size:0.84rem; color: #4f46e5;">
                                    <i class="fa-solid fa-user me-1"></i> Ind Declined List
                                </span>
                                <span class="badge rounded-pill text-white" id="badgeStep2Ind" style="font-size:0.68rem; background-color: #4f46e5;">
                                    <span id="countStep2Ind">{% if manifest.step2 and manifest.step2.ind_declined_count is not none %}{{ manifest.step2.ind_declined_count }}{% else %}0{% endif %}</span> Individual
                                </span>
                            </div>
                            <div class="text-muted" style="font-size:0.71rem;">
                                Non-Corporate: <code class="text-dark bg-light px-1 border rounded">Ind declined list_DD_MM_YY.xlsx</code>
                            </div>
                        </div>

                        <div class="d-flex align-items-center gap-1 flex-wrap pt-2 border-top">
                            <a href="{{ url_for('ir_unbill.download_file', target='ind_declined_xlsx') }}" 
                               class="btn btn-xs fw-bold text-white {% if not manifest.step2 or not manifest.step2.ind_declined_count %}disabled{% endif %}" 
                               style="background-color: #4f46e5;"
                               id="btnDownloadIndDeclinedXlsx" title="Download Ind Declined Excel">
                                <i class="fa-solid fa-file-excel me-1"></i> .XLSX
                            </a>
                            <button type="button" 
                                    class="btn btn-xs btn-outline-dark fw-semibold {% if not manifest.step2 or not manifest.step2.ind_declined_count %}disabled{% endif %}" 
                                    id="btnCopyIndTsv" onclick="copyStep2IndContent()" title="Copy Ind Declined table">
                                <i class="fa-regular fa-copy me-1"></i> Copy
                            </button>
                            <button type="button" class="btn btn-xs btn-outline-primary" onclick="viewInExplorer('ind_declined')" title="View in table">
                                <i class="fa-solid fa-eye me-1"></i> View
                            </button>
                        </div>
                    </div>
                </div>
            </div>
        </div>
    </div>
</div>

<!-- ======================================================== -->
<!-- TAB 2: DATA EXPLORER & SEARCH                            -->
<!-- ======================================================== -->
<div id="panelExplorer" class="d-none">
    <div class="explorer-panel">
        <div class="explorer-toolbar">
            <div class="explorer-subnav">
                <button type="button" class="subnav-pill active" id="subnav-database" onclick="loadExplorerCategory('database')">
                    Database ({{ database_meta.total_records if database_meta else 0 }})
                </button>
                <button type="button" class="subnav-pill" id="subnav-easypay" onclick="loadExplorerCategory('easypay')">
                    Easy Pay TXT
                </button>
                <button type="button" class="subnav-pill" id="subnav-working" onclick="loadExplorerCategory('working')">
                    Working File
                </button>
                <button type="button" class="subnav-pill" id="subnav-dont_deduct" onclick="loadExplorerCategory('dont_deduct')">
                    Don't Deduct
                </button>
                <button type="button" class="subnav-pill" id="subnav-posting" onclick="loadExplorerCategory('posting')">
                    Billing Posting
                </button>
                <button type="button" class="subnav-pill" id="subnav-decline_sms" onclick="loadExplorerCategory('decline_sms')">
                    Decline SMS
                </button>
                <button type="button" class="subnav-pill" id="subnav-corp_mail" onclick="loadExplorerCategory('corp_mail')">
                    Corp Mail
                </button>
                <button type="button" class="subnav-pill" id="subnav-ind_declined" onclick="loadExplorerCategory('ind_declined')">
                    Ind Declined
                </button>
                <button type="button" class="subnav-pill" id="subnav-card_expiry" onclick="loadExplorerCategory('card_expiry')">
                    Card Expiry
                </button>
                <button type="button" class="subnav-pill" id="subnav-daily_unbill" onclick="loadExplorerCategory('daily_unbill')">
                    Daily Unbill
                </button>
            </div>

            <div class="d-flex align-items-center gap-2">
                <input type="text" id="explorerSearchInput" class="form-control form-control-sm" style="width: 220px; font-size: 0.75rem;" placeholder="Search MSISDN, card, note..." oninput="handleExplorerSearch()">
                <button type="button" class="btn btn-xs btn-outline-secondary" onclick="exportCurrentExplorerTable()">
                    <i class="fa-solid fa-file-arrow-down me-1"></i> Export View
                </button>
            </div>
        </div>

        <div class="enterprise-table-wrapper">
            <table class="enterprise-table" id="explorerTable">
                <thead id="explorerTableHead">
                    <!-- Populated dynamically -->
                </thead>
                <tbody id="explorerTableBody">
                    <tr>
                        <td colspan="10" class="text-center py-4 text-muted">
                            <i class="fa-solid fa-spinner fa-spin me-2"></i> Select a category or run pipeline to view records.
                        </td>
                    </tr>
                </tbody>
            </table>
        </div>
    </div>
</div>

<!-- ======================================================== -->
<!-- TAB 3: RULES & CONFIGURATIONS                            -->
<!-- ======================================================== -->
<div id="panelRules" class="d-none">
    <div class="card p-3 shadow-sm border-0 mb-3">
        <h5 class="fw-bold mb-3"><i class="fa-solid fa-sliders text-warning me-2"></i> Business Rules &amp; Fixed Settings</h5>
        
        <!-- Fixed SMS Recipients Config -->
        <div class="mb-4 p-3 bg-light rounded border">
            <h6 class="fw-bold text-danger mb-2"><i class="fa-solid fa-phone-volume me-2"></i> Fixed Decline SMS Recipients (স্থায়ী নম্বর)</h6>
            <p class="text-muted small mb-2">These numbers are guaranteed to receive every decline SMS broadcast (internal operations/monitoring).</p>
            <div class="d-flex align-items-center gap-2">
                <input type="text" id="settingsFixedRecipientsInput" class="form-control form-control-sm" style="max-width: 450px; font-family: monospace;" placeholder="8801844170355, 8801817182525">
                <button type="button" class="btn btn-sm btn-danger fw-bold" onclick="saveSettingsFixedRecipients()">
                    <i class="fa-solid fa-save me-1"></i> Save Fixed Recipients
                </button>
            </div>
        </div>

        <!-- Passwords & Settings -->
        <div class="row g-3">
            <div class="col-md-6">
                <div class="p-3 bg-light rounded border">
                    <h6 class="fw-bold mb-2"><i class="fa-solid fa-key text-secondary me-2"></i> Robi Database Password</h6>
                    <div class="input-group input-group-sm">
                        <input type="password" id="settingsPwdRobi" class="form-control" value="{{ excel_passwords.robi or '' }}">
                        <button class="btn btn-outline-secondary" type="button" onclick="saveSettingsBrandPassword('robi')">Save</button>
                    </div>
                </div>
            </div>
            <div class="col-md-6">
                <div class="p-3 bg-light rounded border">
                    <h6 class="fw-bold mb-2"><i class="fa-solid fa-key text-secondary me-2"></i> Airtel Database Password</h6>
                    <div class="input-group input-group-sm">
                        <input type="password" id="settingsPwdAirtel" class="form-control" value="{{ excel_passwords.airtel or '' }}">
                        <button class="btn btn-outline-secondary" type="button" onclick="saveSettingsBrandPassword('airtel')">Save</button>
                    </div>
                </div>
            </div>
        </div>
    </div>
</div>

<!-- ======================================================== -->
<!-- MODALS                                                   -->
<!-- ======================================================== -->

<!-- Password Modal -->
<div class="modal fade" id="passwordModal" tabindex="-1">
    <div class="modal-dialog modal-sm">
        <div class="modal-content">
            <div class="modal-header py-2">
                <h6 class="modal-title fw-bold" id="pwdModalTitle"><i class="fa-solid fa-key me-2"></i> Excel Password</h6>
                <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
            </div>
            <div class="modal-body">
                <input type="hidden" id="modalBrandTarget">
                <label class="form-label small fw-semibold">Enter Password:</label>
                <input type="password" id="modalPasswordInput" class="form-control form-control-sm mb-2">
                <button type="button" class="btn btn-sm btn-primary w-100" onclick="submitModalPassword()">Save Password</button>
            </div>
        </div>
    </div>
</div>

<!-- Paste Deductions Modal -->
<div class="modal fade" id="pasteDeductionsModal" tabindex="-1">
    <div class="modal-dialog modal-lg">
        <div class="modal-content">
            <div class="modal-header py-2">
                <h6 class="modal-title fw-bold"><i class="fa-solid fa-paste me-2"></i> Paste Previous Easypay Deductions</h6>
                <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
            </div>
            <div class="modal-body">
                <p class="text-muted small mb-2">Paste copied rows directly from Excel, CSV, or Easypay portal output:</p>
                <textarea id="pasteDeductionsTextarea" class="form-control font-monospace" rows="8" placeholder="Card No&#9;MSISDN&#9;Amount&#9;Status..."></textarea>
            </div>
            <div class="modal-footer py-2">
                <button type="button" class="btn btn-sm btn-secondary" data-bs-dismiss="modal">Cancel</button>
                <button type="button" class="btn btn-sm btn-primary fw-bold" onclick="submitPastedDeductions()">Save Deductions</button>
            </div>
        </div>
    </div>
</div>

<!-- Template Modal -->
<div class="modal fade" id="templateModal" tabindex="-1">
    <div class="modal-dialog modal-lg">
        <div class="modal-content">
            <div class="modal-header py-2">
                <h6 class="modal-title fw-bold"><i class="fa-solid fa-table me-2"></i> IR Unbill Standard Template (27 Columns)</h6>
                <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
            </div>
            <div class="modal-body small">
                <p class="text-muted">The unified pipeline standardizes all data into these 27 official columns:</p>
                <div class="row g-2">
                    {% for col in canonical_columns %}
                    <div class="col-4">
                        <div class="p-1 border rounded bg-light font-monospace small text-truncate">
                            {{ loop.index }}. {{ col }}
                        </div>
                    </div>
                    {% endfor %}
                </div>
            </div>
        </div>
    </div>
</div>

<!-- ======================================================== -->
<!-- SCRIPTS & INTERACTION ENGINE                             -->
<!-- ======================================================== -->
<script>
    let currentMasterTab = 'daily';
    let currentExplorerCategory = 'database';
    let activeTableData = [];

    function switchMasterTab(tabName) {
        currentMasterTab = tabName;
        document.querySelectorAll('.master-tab-btn').forEach(btn => btn.classList.remove('active'));
        document.getElementById('panelDailyOperations').classList.add('d-none');
        document.getElementById('panelExplorer').classList.add('d-none');
        document.getElementById('panelRules').classList.add('d-none');

        if (tabName === 'daily') {
            document.getElementById('tabNavDaily').classList.add('active');
            document.getElementById('panelDailyOperations').classList.remove('d-none');
        } else if (tabName === 'explorer') {
            document.getElementById('tabNavExplorer').classList.add('active');
            document.getElementById('panelExplorer').classList.remove('d-none');
            loadExplorerCategory(currentExplorerCategory);
        } else if (tabName === 'rules') {
            document.getElementById('tabNavRules').classList.add('active');
            document.getElementById('panelRules').classList.remove('d-none');
            loadFixedDeclineNumbers();
        }
    }

    // View specific category in Explorer
    function viewInExplorer(category) {
        currentExplorerCategory = category;
        switchMasterTab('explorer');
        loadExplorerCategory(category);
    }

    // Load Fixed Decline Numbers
    async function loadFixedDeclineNumbers() {
        try {
            const resp = await fetch('/ir-unbill/api/settings/fixed-decline-numbers');
            if (resp.ok) {
                const data = await resp.json();
                const nums = (data.fixed_numbers || []).join(', ');
                const inlineInput = document.getElementById('inlineFixedRecipientsInput');
                const settingsInput = document.getElementById('settingsFixedRecipientsInput');
                if (inlineInput) inlineInput.value = nums;
                if (settingsInput) settingsInput.value = nums;
            }
        } catch (e) {
            console.error('Failed to load fixed numbers:', e);
        }
    }

    async function saveInlineFixedRecipients() {
        const val = document.getElementById('inlineFixedRecipientsInput')?.value || '';
        await submitFixedRecipients(val);
    }

    async function saveSettingsFixedRecipients() {
        const val = document.getElementById('settingsFixedRecipientsInput')?.value || '';
        await submitFixedRecipients(val);
    }

    async function submitFixedRecipients(val) {
        try {
            const resp = await fetch('/ir-unbill/api/settings/fixed-decline-numbers', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                body: JSON.stringify({ numbers: val })
            });
            const data = await resp.json();
            if (resp.ok) {
                showToast(`Fixed numbers saved: ${data.count} numbers active.`);
                loadFixedDeclineNumbers();
            } else {
                alert('Failed to save numbers: ' + data.message);
            }
        } catch (e) {
            alert('Error saving numbers: ' + e.message);
        }
    }

    // Phase 1 Process
    async function executeProcessReports() {
        const btn = document.getElementById('btnProcessReports');
        if (btn) {
            btn.disabled = true;
            btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Generating Reports...';
        }
        try {
            const dollarRate = document.getElementById('dollarRateInput')?.value || '';
            const resp = await fetch('/ir-unbill/process-reports', {
                method: 'POST',
                headers: { 
                    'X-Requested-With': 'XMLHttpRequest',
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({ dollar_rate: dollarRate })
            });
            const data = await resp.json();
            if (resp.ok) {
                showToast(`Success! Generated ${data.working_count || 0} Working rows and ${data.easypay_count || 0} Gateway rows.`);
                setTimeout(() => window.location.reload(), 700);
            } else {
                alert('Pipeline failed: ' + (data.message || 'Error'));
                if (btn) {
                    btn.disabled = false;
                    btn.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Generate All Reports &amp; Deductions';
                }
            }
        } catch (err) {
            alert('Request failed: ' + err.message);
            if (btn) {
                btn.disabled = false;
                btn.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Generate All Reports &amp; Deductions';
            }
        }
    }

    // Phase 2 Input Mode Toggle
    function switchStep2InputMode(mode) {
        const pasteSec = document.getElementById('step2PasteSection');
        const uploadSec = document.getElementById('step2UploadSection');
        const btnPaste = document.getElementById('btnModePaste');
        const btnUpload = document.getElementById('btnModeUpload');

        if (mode === 'paste') {
            if (pasteSec) pasteSec.style.display = 'block';
            if (uploadSec) uploadSec.style.display = 'none';
            btnPaste?.classList.add('active');
            btnUpload?.classList.remove('active');
        } else {
            if (pasteSec) pasteSec.style.display = 'none';
            if (uploadSec) uploadSec.style.display = 'block';
            btnPaste?.classList.remove('active');
            btnUpload?.classList.add('active');
        }
    }

    function clearStep2Paste() {
        const el = document.getElementById('step2PasteInput');
        if (el) el.value = '';
    }

    // Phase 2 Process
    async function executeStep2Process() {
        const btns = document.querySelectorAll('#btnExecuteStep2');
        const scope = document.getElementById('step2ScopeSelect')?.value || 'all';
        const pasteText = document.getElementById('step2PasteInput')?.value?.trim() || '';
        const fileInput = document.getElementById('step2FileInput');
        const hasFile = fileInput && fileInput.files && fileInput.files.length > 0;

        btns.forEach(b => {
            b.disabled = true;
            b.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Processing EasyPay...';
        });

        try {
            let resp;
            if (hasFile) {
                const formData = new FormData();
                formData.append('settlement_file', fileInput.files[0]);
                formData.append('scope', scope);
                if (scope === 'unbill') formData.append('unbill_scope_only', '1');
                resp = await fetch('/ir-unbill/api/step2/generate', {
                    method: 'POST',
                    headers: { 'X-Requested-With': 'XMLHttpRequest' },
                    body: formData,
                });
            } else if (pasteText) {
                const formData = new FormData();
                formData.append('pasted_text', pasteText);
                formData.append('scope', scope);
                if (scope === 'unbill') formData.append('unbill_scope_only', '1');
                resp = await fetch('/ir-unbill/api/step2/generate', {
                    method: 'POST',
                    headers: { 'X-Requested-With': 'XMLHttpRequest' },
                    body: formData,
                });
            } else {
                resp = await fetch('/ir-unbill/api/step2/generate', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                    body: JSON.stringify({ scope: scope, unbill_scope_only: scope === 'unbill' }),
                });
            }

            const contentType = resp.headers.get('content-type') || '';
            let data;
            if (contentType.includes('application/json')) {
                data = await resp.json();
            } else {
                const rawText = await resp.text();
                throw new Error(`Server returned (${resp.status}): ${rawText.slice(0, 150)}`);
            }

            if (resp.ok && data.status === 'success') {
                const d = data.data || {};
                showToast(`Step 2 Done! ${d.approved_count || 0} Approved, ${d.corp_declined_count || 0} Corp Declined, ${d.ind_declined_count || 0} Ind Declined.`);
                setTimeout(() => window.location.reload(), 900);
            } else {
                alert('Step 2 failed: ' + (data.message || 'Unknown error'));
                btns.forEach(b => {
                    b.disabled = false;
                    b.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Process EasyPay &amp; Generate Phase 2';
                });
            }
        } catch (err) {
            alert('Step 2 error: ' + err.message);
            btns.forEach(b => {
                b.disabled = false;
                b.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Process EasyPay &amp; Generate Phase 2';
            });
        }
    }

    // Copy Content Helpers
    async function copyEasyPayContent() {
        try {
            const resp = await fetch('/ir-unbill/download/easypay_txt');
            if (resp.ok) {
                const text = await resp.text();
                navigator.clipboard.writeText(text).then(() => {
                    showToast('Copied Easy Pay Gateway TXT to clipboard!');
                });
            } else {
                alert('Could not fetch Easy Pay TXT.');
            }
        } catch (e) {
            alert('Copy failed: ' + e.message);
        }
    }

    async function copyStep2PostingContent() {
        try {
            const resp = await fetch('/ir-unbill/api/step2/content/posting');
            const data = await resp.json();
            const textToCopy = (data.data && data.data.tsv_text) || data.text || '';
            if (resp.ok && textToCopy) {
                navigator.clipboard.writeText(textToCopy).then(() => {
                    showToast('Copied Billing Posting table to clipboard!');
                });
            } else {
                alert('Posting content not found.');
            }
        } catch (e) {
            alert('Copy error: ' + e.message);
        }
    }

    async function copyStep2DeclineContent() {
        try {
            const resp = await fetch('/ir-unbill/api/step2/content/decline_sms');
            const data = await resp.json();
            const textToCopy = (data.data && data.data.tsv_text) || data.text || '';
            if (resp.ok && textToCopy) {
                navigator.clipboard.writeText(textToCopy).then(() => {
                    showToast('Copied Decline SMS list to clipboard!');
                });
            } else {
                alert('Decline content not found.');
            }
        } catch (e) {
            alert('Copy error: ' + e.message);
        }
    }

    async function copyStep2CorpContent() {
        try {
            const resp = await fetch('/ir-unbill/api/step2/content/corp_mail');
            const data = await resp.json();
            const textToCopy = (data.data && data.data.tsv_text) || data.text || '';
            if (resp.ok && textToCopy) {
                navigator.clipboard.writeText(textToCopy).then(() => {
                    showToast('Copied Corp Mail table to clipboard!');
                });
            } else {
                alert('Corp Mail content not found.');
            }
        } catch (e) {
            alert('Copy error: ' + e.message);
        }
    }

    async function copyStep2IndContent() {
        try {
            const resp = await fetch('/ir-unbill/api/step2/content/ind_declined');
            const data = await resp.json();
            const textToCopy = (data.data && data.data.tsv_text) || data.text || '';
            if (resp.ok && textToCopy) {
                navigator.clipboard.writeText(textToCopy).then(() => {
                    showToast('Copied Ind Declined table to clipboard!');
                });
            } else {
                alert('Ind Declined content not found.');
            }
        } catch (e) {
            alert('Copy error: ' + e.message);
        }
    }

    // Ingestion File Handlers
    function triggerFileInput(slotKey) {
        document.getElementById(`fileInput-${slotKey}`)?.click();
    }

    async function handleFileSelected(slotKey) {
        const input = document.getElementById(`fileInput-${slotKey}`);
        if (!input || !input.files || input.files.length === 0) return;
        const file = input.files[0];
        const formData = new FormData();
        formData.append('file', file);
        formData.append('source_key', slotKey);

        showToast(`Uploading ${file.name}...`);
        try {
            const resp = await fetch(`/ir-unbill/upload/${slotKey}`, {
                method: 'POST',
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
                body: formData,
            });
            const data = await resp.json();
            if (resp.ok) {
                showToast(`Uploaded ${file.name} successfully! Click 'Generate All Reports & Deductions' to refresh.`);
                setTimeout(() => window.location.reload(), 600);
            } else {
                alert('Upload failed: ' + (data.message || 'Error'));
            }
        } catch (err) {
            alert('Upload error: ' + err.message);
        }
    }

    async function deleteSourceFile(slotKey) {
        if (!confirm(`Are you sure you want to remove ${slotKey} file?`)) return;
        try {
            const resp = await fetch(`/ir-unbill/delete/${slotKey}`, {
                method: 'POST',
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
            });
            const data = await resp.json();
            if (resp.ok) {
                showToast(`Removed file.`);
                window.location.reload();
            } else {
                alert('Failed to remove: ' + data.message);
            }
        } catch (err) {
            alert('Failed: ' + err.message);
        }
    }

    // Passwords Modal
    function openPasswordModal(brand) {
        document.getElementById('modalBrandTarget').value = brand;
        document.getElementById('pwdModalTitle').innerHTML = `<i class="fa-solid fa-key me-2"></i> ${brand.toUpperCase()} Excel Password`;
        document.getElementById('modalPasswordInput').value = '';
        const modal = new bootstrap.Modal(document.getElementById('passwordModal'));
        modal.show();
    }

    async function submitModalPassword() {
        const brand = document.getElementById('modalBrandTarget').value;
        const pwd = document.getElementById('modalPasswordInput').value;
        await submitBrandPassword(brand, pwd);
        bootstrap.Modal.getInstance(document.getElementById('passwordModal'))?.hide();
    }

    async function saveSettingsBrandPassword(brand) {
        const inputId = brand === 'robi' ? 'settingsPwdRobi' : 'settingsPwdAirtel';
        const pwd = document.getElementById(inputId)?.value || '';
        await submitBrandPassword(brand, pwd);
    }

    async function submitBrandPassword(brand, password) {
        try {
            const resp = await fetch('/ir-unbill/set-brand-password', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                body: JSON.stringify({ brand, password }),
            });
            if (resp.ok) showToast(`${brand.toUpperCase()} password saved!`);
        } catch (err) {
            alert('Error: ' + err.message);
        }
    }

    async function saveDollarRate() {
        const rate = parseFloat(document.getElementById('dollarRateInput')?.value || 124.7);
        try {
            const resp = await fetch('/ir-unbill/set-dollar-rate', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                body: JSON.stringify({ dollar_rate: rate }),
            });
            if (resp.ok) showToast(`Dollar rate saved: ৳ ${rate}`);
        } catch (err) {
            alert('Error: ' + err.message);
        }
    }

    async function submitPastedDeductions() {
        const text = document.getElementById('pasteDeductionsTextarea')?.value || '';
        if (!text.trim()) {
            alert('Please paste records.');
            return;
        }
        try {
            const resp = await fetch('/ir-unbill/paste-deductions', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                body: JSON.stringify({ pasted_text: text }),
            });
            const data = await resp.json();
            if (resp.ok) {
                showToast('Deductions saved!');
                window.location.reload();
            } else {
                alert('Failed: ' + data.message);
            }
        } catch (err) {
            alert('Error: ' + err.message);
        }
    }

    async function confirmResetDailyData() {
        if (!confirm('Start New Day? This clears Daily Unbill and Previous Easypay while keeping consolidated Subscriber Database intact.')) return;
        try {
            const resp = await fetch('/ir-unbill/new-day-reset', {
                method: 'POST',
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
            });
            if (resp.ok) {
                showToast('New day initialized! Daily files reset.');
                window.location.reload();
            }
        } catch (e) {
            alert('Reset failed: ' + e.message);
        }
    }

    // Explorer Category Loader
    async function loadExplorerCategory(cat) {
        currentExplorerCategory = cat;
        document.querySelectorAll('.subnav-pill').forEach(p => p.classList.remove('active'));
        document.getElementById(`subnav-${cat}`)?.classList.add('active');

        const thead = document.getElementById('explorerTableHead');
        const tbody = document.getElementById('explorerTableBody');
        tbody.innerHTML = `<tr><td colspan="10" class="text-center py-4 text-muted"><i class="fa-solid fa-spinner fa-spin me-2"></i> Loading ${cat}...</td></tr>`;

        try {
            let fetchUrl = `/ir-unbill/api/records?category=${cat}`;
            if (cat === 'corp_mail') fetchUrl = `/ir-unbill/api/records?category=corp_mail`;
            if (cat === 'ind_declined') fetchUrl = `/ir-unbill/api/records?category=ind_declined`;

            const resp = await fetch(fetchUrl);
            const data = await resp.json();
            if (resp.ok && data.records) {
                activeTableData = data.records;
                renderExplorerTable(activeTableData);
            } else {
                tbody.innerHTML = `<tr><td colspan="10" class="text-center py-4 text-muted">No records found.</td></tr>`;
            }
        } catch (e) {
            tbody.innerHTML = `<tr><td colspan="10" class="text-center py-4 text-danger">Failed to load: ${e.message}</td></tr>`;
        }
    }

    function renderExplorerTable(records) {
        const thead = document.getElementById('explorerTableHead');
        const tbody = document.getElementById('explorerTableBody');
        if (!records || records.length === 0) {
            tbody.innerHTML = `<tr><td colspan="10" class="text-center py-4 text-muted">No records matching search.</td></tr>`;
            return;
        }

        const cols = Object.keys(records[0]);
        let thHtml = '<tr>';
        cols.forEach(c => thHtml += `<th>${escapeHtml(c)}</th>`);
        thHtml += '</tr>';
        thead.innerHTML = thHtml;

        let tbHtml = '';
        records.slice(0, 100).forEach(r => {
            tbHtml += '<tr>';
            cols.forEach(c => {
                const val = r[c] !== null && r[c] !== undefined ? String(r[c]) : '';
                tbHtml += `<td>${escapeHtml(val)}</td>`;
            });
            tbHtml += '</tr>';
        });
        tbody.innerHTML = tbHtml;
    }

    function handleExplorerSearch() {
        const term = document.getElementById('explorerSearchInput')?.value.toLowerCase().trim() || '';
        if (!term) {
            renderExplorerTable(activeTableData);
            return;
        }
        const filtered = activeTableData.filter(row => {
            return Object.values(row).some(v => String(v).toLowerCase().includes(term));
        });
        renderExplorerTable(filtered);
    }

    function escapeHtml(str) {
        if (!str) return '';
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }

    function showToast(msg) {
        const toast = document.createElement('div');
        toast.className = 'position-fixed bottom-0 end-0 p-3';
        toast.style.zIndex = '9999';
        toast.innerHTML = `
            <div class="toast show align-items-center text-white bg-dark border-0 shadow-lg" role="alert">
                <div class="d-flex">
                    <div class="toast-body small fw-semibold">
                        <i class="fa-solid fa-circle-check text-success me-2"></i> ${escapeHtml(msg)}
                    </div>
                    <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
                </div>
            </div>`;
        document.body.appendChild(toast);
        setTimeout(() => toast.remove(), 3500);
    }

    document.addEventListener('DOMContentLoaded', () => {
        loadFixedDeclineNumbers();
    });
</script>
{% endblock %}
'''

with open('web/templates/ir_unbill.html', 'w', encoding='utf-8') as f:
    f.write(html_content)

print('Updated web/templates/ir_unbill.html with Corp Mail & Ind Declined cards.')
