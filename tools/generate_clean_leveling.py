from pathlib import Path
import re
p=Path('modules/leveling.py')
s=p.read_text(encoding='utf-8')
lines=s.splitlines()
pattern=re.compile(r'^(\s*)@commands\.(?:command|hybrid_command)\(')
name_pat=re.compile(r'name\s*=\s*["\']([^"\']+)["\']')
keep=set()
out=[]
i=0
while i<len(lines):
    line=lines[i]
    m=pattern.match(line)
    if m:
        # capture full decorator block
        j=i
        decor_lines=[lines[j]]
        while j+1<len(lines) and ')' not in lines[j]:
            j+=1
            decor_lines.append(lines[j])
        decor=' '.join(decor_lines)
        nm=name_pat.search(decor)
        name=nm.group(1) if nm else None
        if name and name in keep:
            # skip this decorator+function block: find next decorator or class
            k=j+1
            while k<len(lines):
                if pattern.match(lines[k]) or lines[k].startswith('class '):
                    break
                k+=1
            i=k
            continue
        else:
            if name:
                keep.add(name)
            out.extend(lines[i:j+1])
            i=j+1
            continue
    else:
        out.append(line)
        i+=1
# write cleaned file
Path('modules/leveling.new.py').write_text('\n'.join(out), encoding='utf-8')
print('wrote modules/leveling.new.py')
