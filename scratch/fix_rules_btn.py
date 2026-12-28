with open('web/templates/rules_studio.html', 'r', encoding='utf-8') as f:
    text = f.read()

target = """                <!-- Direct Generate & Download with Instant Modal -->
                <button type="button" class="btn-rule-download" onclick="openDownloadModal('{{ rule.id }}', '{{ rule.title | escape }}', '{{ rule.source_slot }}', {{ 'true' if rule.has_source_file else 'false' }})" title="Instant Download Manager (Fast CSV / Excel / ZIP)">
                    <i class="fa-solid fa-cloud-arrow-down"></i>
                    <span>Download</span>
                </button>"""

replacement = """                <!-- Direct Generate & Download with Instant Modal -->
                <button type="button" 
                        class="btn-rule-download" 
                        data-action="{{ rule.id }}" 
                        data-title="{{ rule.title | escape }}" 
                        data-slot="{{ rule.source_slot }}" 
                        data-hasfile="{{ 'true' if rule.has_source_file else 'false' }}"
                        onclick="openDownloadModal(this.getAttribute('data-action'), this.getAttribute('data-title'), this.getAttribute('data-slot'), this.getAttribute('data-hasfile') === 'true')" 
                        title="Instant Download Manager (Fast CSV / Excel / ZIP)">
                    <i class="fa-solid fa-cloud-arrow-down"></i>
                    <span>Download</span>
                </button>"""

text = text.replace(target.replace('\n', '\r\n'), replacement.replace('\n', '\r\n'))
text = text.replace(target, replacement)

with open('web/templates/rules_studio.html', 'w', encoding='utf-8') as f:
    f.write(text)
print("Updated rules_studio download button successfully!")
