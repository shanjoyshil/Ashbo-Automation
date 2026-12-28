with open('web/routes/reports_engine.py', 'r', encoding='utf-8') as f:
    text = f.read()

# 1. Add from typing import Optional
if 'from typing import Optional' not in text:
    text = text.replace('from pathlib import Path', 'from pathlib import Path\nfrom typing import Optional')

# 2. Add _resolve_slot_file helper
helper_fn = '''
def _resolve_slot_file(slot_key: str) -> Optional[Path]:
    """Resolve file path for slot, allowing interchangeability only for prebar / skytech."""
    file_path = source_manager.get_file_path(slot_key)
    if not file_path:
        if slot_key == "prebar":
            file_path = source_manager.get_file_path("prebar_skytech")
        elif slot_key == "prebar_skytech":
            file_path = source_manager.get_file_path("prebar")
    if file_path and file_path.exists():
        return file_path
    return None
'''

if '_resolve_slot_file' not in text:
    text = text.replace('def _get_timestamp() -> str:\n    return datetime.now().strftime("%Y%m%d_%H%M%S")',
                        'def _get_timestamp() -> str:\n    return datetime.now().strftime("%Y%m%d_%H%M%S")\n' + helper_fn)

# 3. Replace fallback in inspect_slot_data
old_inspect_fallback = '''    file_path = source_manager.get_file_path(slot_key)
    if not file_path:
        if slot_key == "prebar":
            file_path = source_manager.get_file_path("prebar_skytech")
        elif slot_key.startswith("dunning_"):
            file_path = (
                source_manager.get_file_path("dunning_class_individual")
                or source_manager.get_file_path("dunning_class_corporate")
                or source_manager.get_file_path("dunning_class_others")
            )
        elif slot_key.startswith("current_balance_"):
            file_path = (
                source_manager.get_file_path("current_balance_individual")
                or source_manager.get_file_path("current_balance_corporate")
                or source_manager.get_file_path("current_balance_others")
            )'''

new_inspect_fallback = '    file_path = _resolve_slot_file(slot_key)'
text = text.replace(old_inspect_fallback, new_inspect_fallback)

# 4. Replace fallback in preview_rule
old_prev_fallback = '''    file_path = source_manager.get_file_path(slot_key)
    if not file_path:
        if slot_key == "prebar":
            file_path = source_manager.get_file_path("prebar_skytech")
        elif slot_key.startswith("dunning_"):
            file_path = (
                source_manager.get_file_path("dunning_class_individual")
                or source_manager.get_file_path("dunning_class_corporate")
                or source_manager.get_file_path("dunning_class_others")
            )'''

new_prev_fallback = '    file_path = _resolve_slot_file(slot_key)'
text = text.replace(old_prev_fallback, new_prev_fallback)

# 5. Replace fallback in api_generate_report
old_api_fallback = '''    slot_key = rule.get("source_slot", "prebar")
    source_path = source_manager.get_file_path(slot_key)
    if not source_path:
        if slot_key == "prebar":
            source_path = source_manager.get_file_path("prebar_skytech")
        elif slot_key.startswith("dunning_"):
            source_path = (
                source_manager.get_file_path("dunning_class_individual")
                or source_manager.get_file_path("dunning_class_corporate")
                or source_manager.get_file_path("dunning_class_others")
            )'''

new_api_fallback = '''    slot_key = rule.get("source_slot", "prebar")
    source_path = _resolve_slot_file(slot_key)'''
text = text.replace(old_api_fallback, new_api_fallback)

# 6. Replace fallback in generate_report
old_gen_fallback = '''        slot_key = rule.get("source_slot", "prebar")
        source_path = source_manager.get_file_path(slot_key)

        # Fallbacks for convenient operation
        if not source_path:
            if slot_key == "prebar":
                source_path = source_manager.get_file_path("prebar_skytech")
            elif slot_key.startswith("dunning_"):
                source_path = (
                    source_manager.get_file_path("dunning_class_individual")
                    or source_manager.get_file_path("dunning_class_corporate")
                    or source_manager.get_file_path("dunning_class_others")
                )'''

new_gen_fallback = '''        slot_key = rule.get("source_slot", "prebar")
        source_path = _resolve_slot_file(slot_key)'''
text = text.replace(old_gen_fallback, new_gen_fallback)

with open('web/routes/reports_engine.py', 'w', encoding='utf-8') as f:
    f.write(text)
print("Updated web/routes/reports_engine.py with clean _resolve_slot_file!")
