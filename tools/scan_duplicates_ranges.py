from pathlib import Path
import re
p=Path('modules/leveling.py')
s=p.read_text(encoding='utf-8')
lines=s.splitlines()
pattern=re.compile(r'^(\s*)@commands\.(?:command|hybrid_command)\(')
name_pat=re.compile(r'name\s*=\s*["\']([^"\']+)["\']')
occurrences=[]
for i,l in enumerate(lines):
    m=pattern.match(l)
    if m:
        indent=m.group(1)
        # capture decorator block until closing paren
        j=i
        decor_lines=[lines[j]]
        while j+1<len(lines) and ')' not in lines[j]:
            j+=1
            decor_lines.append(lines[j])
        decor=' '.join(decor_lines)
        nm=name_pat.search(decor)
        name=nm.group(1) if nm else None
        # find end: next line that matches pattern (any decorator) or class definition
        end=len(lines)
        for k in range(j+1,len(lines)):
            if pattern.match(lines[k]) or lines[k].startswith('class '):
                end=k
                break
        occurrences.append((i+1, j+1, name, end))

from collections import defaultdict
byname=defaultdict(list)
for occ in occurrences:
    byname[occ[2]].append(occ)

ranges_to_delete=[]
for name, occs in sorted(byname.items()):
    if len(occs)>1:
        # keep first, delete subsequent
        keep=occs[0]
        for dup in occs[1:]:
            start_line=dup[0]
            end_line=dup[3]
            ranges_to_delete.append((name,start_line,end_line))

for name,s,e in ranges_to_delete:
    print(f"DELETE {name}: lines {s}-{e-1}")
