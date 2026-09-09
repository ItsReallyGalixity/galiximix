import json
from pathlib import Path
p=Path('tools/leveling_compare_report.json')
if not p.exists():
    print('report not found')
    raise SystemExit(1)
rep=json.loads(p.read_text(encoding='utf-8'))

dups=[c for c in rep['commands'] if c['in_old'] and c['old_occurrences']>1]
print(f"Found {len(dups)} commands that had duplicates in old file:")
for c in dups:
    print(f" - {c['name']}: old_occurrences={c['old_occurrences']}, new_occurrences={c['new_occurrences']}")
