with open('web/templates/dashboard.html', 'r', encoding='utf-8') as f:
    text = f.read()

# 1. Extract modal HTML from {% block title %}
s_modal = text.find('<!-- ========================================================\n<!-- MODAL: INSTANT REPORT DOWNLOAD MANAGER')
if s_modal == -1:
    s_modal = text.find('id="reportDownloadModal"')
    s_modal = text.rfind('<div class="modal fade"', 0, s_modal)

e_modal = text.find('{% endblock %}', s_modal)
modal_html = text[s_modal:e_modal].strip()

# Clean {% block title %}
title_block = """{% extends "base.html" %}

{% block title %}
    {% if selected_team == 'ir' %}IR Team Operations Hub
    {% elif selected_team == 'payment' %}Payment Operations (Planned)
    {% elif selected_team == 'reconciliation' %}Reconciliation Operations (Planned)
    {% else %}Operations Dashboard{% endif %}
{% endblock %}"""

head_block_start = text.find('{% block extra_head %}')
text_cleaned = title_block + '\n\n' + text[head_block_start:]

# 2. Insert modal_html right before {% endblock %} closing {% block content %}
idx_content_end = text_cleaned.find('{% block extra_scripts %}')
idx_endblock_content = text_cleaned.rfind('{% endblock %}', 0, idx_content_end)

text_with_modal = text_cleaned[:idx_endblock_content] + '\n' + modal_html + '\n\n' + text_cleaned[idx_endblock_content:]

# 3. Update download button in modules
old_btn = '''<button type="button" class="btn-launch-module" style="background-color: #0284c7; border: none;" onclick="openDownloadModal('{{ module.generate_action }}', '{{ module.title | escape }}', '{{ module.source_required or "prebar" }}', true)" title="Instant Download Manager (CSV / Excel / ZIP)">'''
new_btn = '''<button type="button" class="btn-launch-module btn-module-download" style="background-color: #0284c7; border: none;" data-action="{{ module.generate_action }}" data-title="{{ module.title }}" data-slot="{{ module.source_required or 'prebar' }}" title="Instant Download Manager (CSV / Excel / ZIP)">'''

text_with_modal = text_with_modal.replace(old_btn, new_btn)

# 4. In scripts, attach click listener to .btn-module-download
js_listener = '''
        // Attach click to dashboard module download buttons
        document.querySelectorAll('.btn-module-download').forEach(btn => {
            btn.addEventListener('click', function(e) {
                e.preventDefault();
                const action = this.getAttribute('data-action');
                const title = this.getAttribute('data-title');
                const slot = this.getAttribute('data-slot') || 'prebar';
                openDownloadModal(action, title, slot, true);
            });
        });
'''

idx_docready = text_with_modal.find("document.addEventListener('DOMContentLoaded', function() {")
if idx_docready != -1:
    idx_brace = text_with_modal.find('{', idx_docready)
    text_with_modal = text_with_modal[:idx_brace+1] + js_listener + text_with_modal[idx_brace+1:]

with open('web/templates/dashboard.html', 'w', encoding='utf-8') as f:
    f.write(text_with_modal)
print("Successfully fixed dashboard.html modal placement and button listener!")
