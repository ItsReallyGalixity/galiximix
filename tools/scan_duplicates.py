from pathlib import Path
import re
p=Path('modules/leveling.py')
s=p.read_text(encoding='utf-8')
lines=s.splitlines()
pattern=re.compile(r'^(\s*)@commands\.(?:command|hybrid_command)\((.*?)\)')
name_pat=re.compile(r'name\s*=\s*["\']([^"\']+)["\']')
occurrences=[]
for i,l in enumerate(lines):
    m=pattern.match(l)
    if m:
        indent=m.group(1)
        inside=m.group(2)
        if ')' not in l:
            j=i+1
            cont=l
            while j<len(lines) and ')' not in lines[j]:
                cont+=lines[j]
                j+=1
            if j<len(lines):
                cont+=lines[j]
            inside=cont
        nm=name_pat.search(inside)
        name=nm.group(1) if nm else None
        end=i+1
        for j in range(i+1,len(lines)):
            if lines[j].startswith(indent+'@commands.') or lines[j].startswith(indent+'async def') or lines[j].startswith(indent+'def ') or lines[j].startswith('class '):
                end=j
                break
        else:
            end=len(lines)
        occurrences.append((i+1,name,indent.strip(),i,end))

from collections import defaultdict
byname=defaultdict(list)
for occ in occurrences:
    byname[occ[1]].append(occ)

for name, occs in sorted(byname.items()):
    if len(occs)>1:
        print(f"DUP: {name} -> {len(occs)} occurrences")
        for o in occs:
            print(f"  decorator_line={o[0]} start_line={o[3]+1} end_line={o[4]}")
        print('')
