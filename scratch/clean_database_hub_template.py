from pathlib import Path

p = Path('web/templates/database_hub.html')
s = p.read_text(encoding='utf-8')

start = s.index('    <!-- Navigation Tabs: Database Hub vs IR Status -->')
end = s.index('        <!-- Quick Stats Overview -->', start)
replacement = '''    <!-- ==================================================================== -->
    <!-- MASTER DATABASE HUB & REPOSITORY                                     -->
    <!-- ==================================================================== -->
    <div id="panelDbHub">
'''
s = s[:start] + replacement + s[end:]

start = s.index('        <!-- ==================================================================== -->\n    <!-- TAB 2: IR STATUS GENERATOR & LOOKUP WORKSPACE')
end = s.index('    </div> <!-- End panelIrStatus -->', start)
end += len('    </div> <!-- End panelIrStatus -->')
# Also remove the leading indentation/newline left behind cleanly.
s = s[:start] + '    <!-- IR Status is now rendered by the standalone /ir-status section -->' + s[end:]
p.write_text(s, encoding='utf-8')
print('database_hub.html updated; has IR Status table markup:', 'fieldIrService' in s)
