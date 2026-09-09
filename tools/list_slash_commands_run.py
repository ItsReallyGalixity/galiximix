import re
from pathlib import Path

root = Path('.').resolve()
pyfiles = list(root.rglob('*.py'))
# Pattern captures the decorator type (command/hybrid/app/tree) and the args
pattern = re.compile(r"@(?P<decor>commands\.hybrid_command|commands\.command|bot\.tree\.command|(?:discord\.)?app_commands\.command)\s*\((.*?)\)", re.S)
name_re = re.compile(r"name\s*=\s*(['\"])(.*?)\1")

results = []
for p in pyfiles:
    # skip common virtualenv dirs and site-packages
    if any(part.lower().startswith(('.venv', 'venv', 'venv_new')) for part in p.parts):
        continue
    if 'site-packages' in str(p).lower():
        continue
    # skip this tools script
    if p.name in ('list_slash_commands.py','list_slash_commands_run.py') and p.parts[-2] == 'tools':
        continue

    try:
        text = p.read_text(encoding='utf-8')
    except Exception:
        continue

    for m in pattern.finditer(text):
        decor = m.group('decor')
        args = m.group(2)
        name = None
        nm = name_re.search(args)
        if nm:
            name = nm.group(2)

        # find position of decorator end
        endpos = m.end()
        sub = text[endpos:endpos+400]
        func_match = re.search(r'(?:async\s+def|def)\s+(\w+)', sub)
        func_name = func_match.group(1) if func_match else None

        # find enclosing class by searching backward for last 'class ' before decorator
        upto = text[:m.start()]
        class_matches = list(re.finditer(r'class\s+(\w+)\s*\([^\)]*\)\s*:', upto))
        cls = class_matches[-1].group(1) if class_matches else None

        results.append({'file': str(p), 'name': name or func_name or '<unknown>', 'function': func_name, 'class': cls, 'decorator': decor})

results_sorted = sorted(results, key=lambda x: (x['file'], x['class'] or '', x['name']))
print('Found', len(results_sorted), 'command decorators:')
for r in results_sorted:
    print(f"{r['name']:30}  | {Path(r['file']).relative_to(root)}  | class={r['class']}  | decor={r.get('decorator')}")

# Count slash-capable decorators (hybrid, app_commands, bot.tree)
slash_count = sum(1 for r in results_sorted if ('hybrid_command' in (r.get('decorator') or '') or 'app_commands.command' in (r.get('decorator') or '') or 'bot.tree.command' in (r.get('decorator') or '')))
print(f"\nSlash-capable decorators (hybrid/app/tree): {slash_count}")

by_cog = {}
for r in results_sorted:
    cog = r['class'] or Path(r['file']).name
    by_cog.setdefault(cog, []).append(r['name'])

print('\nSummary by class/file:')
for cog, names in sorted(by_cog.items(), key=lambda x: x[0].lower()):
    print(f"{cog}: {len(names)} commands")
    for n in names:
        print(f"  - {n}")
