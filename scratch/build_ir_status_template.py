from pathlib import Path

old_template = Path('portable_package/Operations_Automation_Portal/web/templates/database_hub.html').read_text(encoding='utf-8')
marker_start = '<div id="panelIrStatus"'
start = old_template.index(marker_start)
body_start = old_template.index('>', start) + 1
end_marker = '</div> <!-- End panelIrStatus -->'
end = old_template.index(end_marker, body_start)
inner = old_template[body_start:end].strip('\n')
# Normalize indentation to 4 spaces for the extracted block.
inner_lines = []
for line in inner.splitlines():
    if line.startswith('        '):
        inner_lines.append(line[4:])
    else:
        inner_lines.append(line)
inner = '\n'.join(inner_lines)

header_and_cards = r'''{% extends "base.html" %}

{% block title %}IR Status &bull; Operations Automation{% endblock %}

{% block extra_head %}
<link href="{{ url_for('static', filename='css/database_hub.css') }}" rel="stylesheet">
<style>
    .field-mapping-table th {
        font-size: 0.73rem;
        text-transform: uppercase;
        letter-spacing: 0.4px;
        color: #64748b;
        background: #f8fafc;
        white-space: nowrap;
    }
    .field-mapping-table td {
        vertical-align: middle;
        font-size: 0.82rem;
    }
    .field-mapping-table tr.is-current-balance {
        background: #f0f9ff;
    }
    .field-mapping-table tr.is-database {
        background: #ffffff;
    }
    .cb-upload-card {
        border: 1px solid #e2e8f0;
        border-radius: 12px;
        background: #ffffff;
    }
    .cb-meta-box {
        background: #f8fafc;
        border: 1px solid #e2e8f0;
        border-radius: 8px;
        padding: 0.65rem 0.75rem;
        font-size: 0.76rem;
    }
    .mapping-card {
        border: 1px solid #e2e8f0;
        border-radius: 12px;
        background: #ffffff;
    }
</style>
{% endblock %}

{% block content %}
<div class="container-fluid px-0">
    <!-- Header Area -->
    <div class="d-flex align-items-center justify-content-between mb-3 flex-wrap gap-3 pb-3 border-bottom">
        <div class="d-flex align-items-center gap-3">
            <div style="width: 44px; height: 44px; border-radius: 10px; background: #eef2ff; color: #4338ca; display: flex; align-items: center; justify-content: center; font-size: 1.25rem;">
                <i class="fa-solid fa-id-card-clip"></i>
            </div>
            <div>
                <h1 class="h5 fw-bold text-dark mb-0">IR Status Generator</h1>
                <span class="text-muted small">Database lookup merged with uploaded Current Balance report</span>
            </div>
        </div>
        <div class="d-flex align-items-center gap-2 flex-wrap">
            <a href="{{ url_for('database.database_view') }}" class="btn btn-outline-secondary btn-sm px-3 fw-semibold" title="Open Central Database Hub">
                <i class="fa-solid fa-database me-1"></i> Database
            </a>
            <a href="{{ url_for('ir_unbill.ir_unbill') }}" class="btn btn-outline-secondary btn-sm px-3 fw-semibold" title="Go to IR Unbill">
                <i class="fa-solid fa-arrow-up-right-from-square me-1"></i> IR Unbill
            </a>
        </div>
    </div>

    <!-- Current Balance Upload + Mapping Summary -->
    <div class="row g-3 mb-4">
        <div class="col-12 col-lg-5">
            <div class="cb-upload-card shadow-sm h-100">
                <div class="card-header bg-white border-bottom p-3 d-flex align-items-center justify-content-between">
                    <div class="d-flex align-items-center gap-2">
                        <div style="width: 32px; height: 32px; border-radius: 7px; background: #e0f2fe; color: #0369a1; display: flex; align-items: center; justify-content: center;">
                            <i class="fa-solid fa-wallet"></i>
                        </div>
                        <div>
                            <h6 class="fw-bold text-dark mb-0">Current Balance Report</h6>
                            <span class="text-muted" style="font-size: 0.72rem;">Upload the latest Current Balance Excel / CSV report</span>
                        </div>
                    </div>
                    {% if cb_meta %}
                    <span class="source-status-pill status-ready"><i class="fa-solid fa-circle-check"></i> Ready</span>
                    {% else %}
                    <span class="source-status-pill status-missing"><i class="fa-regular fa-circle"></i> Pending</span>
                    {% endif %}
                </div>
                <div class="card-body p-3">
                    {% if cb_meta %}
                    <div class="cb-meta-box mb-3">
                        <div class="fw-semibold text-dark text-truncate mb-1" title="{{ cb_meta.original_filename }}">
                            <i class="fa-solid fa-file-excel text-success me-1"></i> {{ cb_meta.original_filename }}
                        </div>
                        <div class="text-muted">
                            {{ "{:,}".format(cb_meta.unique_count or cb_meta.row_count or 0) }} unique MSISDNs
                            &bull; {{ "{:,}".format(cb_meta.row_count or 0) }} rows
                            {% if cb_meta.size_formatted %}&bull; {{ cb_meta.size_formatted }}{% endif %}
                        </div>
                        <div class="text-muted mt-1">
                            Uploaded: {{ cb_meta.uploaded_at }}
                            {% if cb_meta.msisdn_column %}&bull; MSISDN column: <code>{{ cb_meta.msisdn_column }}</code>{% endif %}
                        </div>
                        {% if cb_meta.columns %}
                        <div class="text-muted mt-1" style="font-size: 0.7rem;">
                            Columns: {{ cb_meta.columns|length }} ({{ cb_meta.columns[:6]|join(', ') }}{% if cb_meta.columns|length > 6 %}...{% endif %})
                        </div>
                        {% endif %}
                        <div class="d-flex gap-2 mt-2">
                            <a href="{{ url_for('ir_status.download_current_balance') }}" class="btn btn-outline-secondary btn-sm py-0 px-2" style="font-size: 0.73rem;">
                                <i class="fa-solid fa-download me-1"></i> Download
                            </a>
                            <button type="button" class="btn btn-outline-danger btn-sm py-0 px-2" style="font-size: 0.73rem;" onclick="deleteCurrentBalance()">
                                <i class="fa-regular fa-trash-can me-1"></i> Remove
                            </button>
                        </div>
                    </div>
                    {% else %}
                    <div class="alert alert-light border small mb-3 py-2">
                        <i class="fa-solid fa-circle-info text-primary me-1"></i>
                        No Current Balance report uploaded yet. Upload an Excel/CSV report containing MSISDN and balance fields.
                    </div>
                    {% endif %}

                    <form id="currentBalanceUploadForm" onsubmit="uploadCurrentBalance(event)">
                        <label for="currentBalanceFile" class="form-label small fw-bold text-dark mb-1">Current Balance Report File (.xlsx, .xls, .csv)</label>
                        <input type="file" id="currentBalanceFile" name="file" class="form-control form-control-sm mb-2" accept=".xlsx,.xls,.xlsm,.csv,.txt,.tsv" required>
                        <div class="input-group input-group-sm mb-2">
                            <span class="input-group-text bg-light text-muted" style="font-size: 0.74rem;">Password</span>
                            <input type="password" id="currentBalancePassword" name="password" class="form-control" placeholder="Optional (encrypted Excel only)" autocomplete="off">
                        </div>
                        <button type="submit" id="btnUploadCurrentBalance" class="btn btn-primary btn-sm px-3 fw-semibold shadow-sm">
                            <i class="fa-solid fa-cloud-arrow-up me-1"></i> Upload Current Balance
                        </button>
                    </form>
                </div>
            </div>
        </div>

        <div class="col-12 col-lg-7">
            <div class="card border-0 shadow-sm rounded-3 h-100">
                <div class="card-header bg-white border-bottom p-3 d-flex align-items-center justify-content-between">
                    <div class="d-flex align-items-center gap-2">
                        <div style="width: 32px; height: 32px; border-radius: 7px; background: #ecfdf5; color: #047857; display: flex; align-items: center; justify-content: center;">
                            <i class="fa-solid fa-database"></i>
                        </div>
                        <div>
                            <h6 class="fw-bold text-dark mb-0">Database Connection Status</h6>
                            <span class="text-muted" style="font-size: 0.72rem;">Existing IR Status lookup connection remains active</span>
                        </div>
                    </div>
                    {% if has_database %}
                    <span class="source-status-pill status-ready"><i class="fa-solid fa-circle-check"></i> Connected</span>
                    {% else %}
                    <span class="source-status-pill status-missing"><i class="fa-regular fa-circle"></i> Not Ready</span>
                    {% endif %}
                </div>
                <div class="card-body p-3">
                    <div class="row g-2 mb-3">
                        <div class="col-6">
                            <div class="cb-meta-box">
                                <div class="text-muted">Database Records</div>
                                <div class="fs-5 fw-bold text-dark">{{ "{:,}".format(db_meta.total_records or 0) }}</div>
                            </div>
                        </div>
                        <div class="col-6">
                            <div class="cb-meta-box">
                                <div class="text-muted">Current Balance Rows</div>
                                <div class="fs-5 fw-bold text-dark">{{ "{:,}".format((cb_meta.unique_count or cb_meta.row_count) if cb_meta else 0) }}</div>
                            </div>
                        </div>
                    </div>
                    <div class="small text-muted mb-2">
                        <strong>Default IR report fields from Current Balance:</strong>
                        IR Service Status, Current Balance BDT, IR Unbilled BDT, Credit Exposure BDT, Initial Credit Limit, Deposit Amount.
                    </div>
                    <div class="small text-muted">
                        Use the field mapping table below to choose which fields come from the <strong>Database</strong> and which come from <strong>Current Balance</strong>, and map their exact source columns — just like Rules Studio.
                    </div>
                </div>
            </div>
        </div>
    </div>

    <!-- Rules-Studio-style Field Mapping Card -->
    <div class="mapping-card shadow-sm mb-4" id="fieldMappingCard">
        <div class="card-header bg-white border-bottom p-3 d-flex align-items-center justify-content-between flex-wrap gap-2">
            <div class="d-flex align-items-center gap-2">
                <div style="width: 32px; height: 32px; border-radius: 7px; background: #fef3c7; color: #b45309; display: flex; align-items: center; justify-content: center;">
                    <i class="fa-solid fa-sliders"></i>
                </div>
                <div>
                    <h6 class="fw-bold text-dark mb-0">IR Status Field Source &amp; Column Mapping</h6>
                    <span class="text-muted" style="font-size: 0.72rem;">Choose Database or Current Balance and map the source column for every IR Status output field</span>
                </div>
            </div>
            <div class="d-flex align-items-center gap-2 flex-wrap">
                <span class="badge bg-light text-secondary border" id="mappingSavedBadge">
                    {% if config_payload.updated_at %}Saved: {{ config_payload.updated_at }}{% else %}Default Mapping{% endif %}
                </span>
                <button type="button" class="btn btn-outline-secondary btn-sm fw-semibold" onclick="resetFieldMapping()">
                    <i class="fa-solid fa-arrow-rotate-left me-1"></i> Reset Defaults
                </button>
                <button type="button" class="btn btn-primary btn-sm px-3 fw-semibold shadow-sm" id="btnSaveFieldMapping" onclick="saveFieldMapping()">
                    <i class="fa-solid fa-floppy-disk me-1"></i> Save Field Mapping
                </button>
            </div>
        </div>
        <div class="card-body p-0">
            <div class="table-responsive" style="max-height: 520px; overflow-y: auto;">
                <table class="table table-hover align-middle mb-0 field-mapping-table" id="irFieldMappingTable">
                    <thead class="table-light sticky-top">
                        <tr>
                            <th style="min-width: 210px;">IR Status Output Field</th>
                            <th style="min-width: 150px;">Take Data From</th>
                            <th style="min-width: 240px;">Source Column</th>
                            <th style="min-width: 140px;">Active Source</th>
                            <th style="min-width: 110px;">Fallback</th>
                        </tr>
                    </thead>
                    <tbody id="irFieldMappingBody">
                        {% for f in fields %}
                        <tr data-field-key="{{ f.key }}" class="{% if f.source == 'current_balance' %}is-current-balance{% else %}is-database{% endif %}">
                            <td>
                                <div class="fw-bold text-dark small">{{ f.label }}</div>
                                <div class="text-muted" style="font-size: 0.7rem;">{{ f.key }}</div>
                            </td>
                            <td>
                                <select class="form-select form-select-sm field-source-select" id="source_{{ f.key }}" data-field-key="{{ f.key }}" onchange="handleFieldSourceChange('{{ f.key }}')">
                                    <option value="database" {% if f.source == 'database' %}selected{% endif %}>Database</option>
                                    <option value="current_balance" {% if f.source == 'current_balance' %}selected{% endif %}>Current Balance</option>
                                </select>
                            </td>
                            <td>
                                {% set cols = database_columns if f.source == 'database' else current_balance_columns %}
                                <select class="form-select form-select-sm field-column-select" id="column_{{ f.key }}" data-field-key="{{ f.key }}">
                                    <option value="">-- Auto-detect / Default --</option>
                                    {% for col in cols %}
                                    <option value="{{ col }}" {% if f.column == col %}selected{% endif %}>{{ col }}</option>
                                    {% endfor %}
                                    {% if f.column and f.column not in cols %}
                                    <option value="{{ f.column }}" selected>{{ f.column }} (not in uploaded file)</option>
                                    {% endif %}
                                </select>
                            </td>
                            <td>
                                <span class="badge {% if f.source == 'current_balance' %}bg-info-subtle text-info border border-info-subtle{% else %}bg-primary-subtle text-primary border border-primary-subtle{% endif %} field-source-badge" data-field-key="{{ f.key }}">{{ f.source_label }}</span>
                            </td>
                            <td class="text-muted small">{{ f.default or '—' }}</td>
                        </tr>
                        {% endfor %}
                    </tbody>
                </table>
            </div>
        </div>
    </div>

    <!-- Sub-Navigation: Single vs Multiple Bulk MSISDN -->
    <div class="d-flex align-items-center justify-content-between mb-4 border-bottom pb-2">
        <div class="d-flex gap-2">
            <button type="button" class="btn btn-sm btn-primary fw-semibold shadow-sm" id="btnSubSingle" onclick="switchIrSubMode('single')">
                <i class="fa-solid fa-mobile-screen me-1"></i> Single MSISDN
            </button>
            <button type="button" class="btn btn-sm btn-outline-secondary fw-semibold" id="btnSubBulk" onclick="switchIrSubMode('bulk')">
                <i class="fa-solid fa-layer-group me-1"></i> Multiple MSISDNs (Bulk)
            </button>
        </div>
        <span id="irModeBadge" class="badge bg-light text-secondary border">Single Mode</span>
    </div>

'''

footer = r'''
</div> <!-- End container-fluid px-0 -->
{% endblock %}

{% block extra_scripts %}
<script>
window.IR_STATUS_BOOTSTRAP = {{ config_payload | tojson }};
</script>
<script src="{{ url_for('static', filename='js/ir_status.js') }}"></script>
{% endblock %}
'''

new_template = header_and_cards + inner + '\n' + footer
Path('web/templates/ir_status.html').write_text(new_template, encoding='utf-8')
print('created web/templates/ir_status.html lines:', len(new_template.splitlines()))
