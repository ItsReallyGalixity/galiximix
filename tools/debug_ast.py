import ast
from pathlib import Path
p=Path('modules/leveling.py')
s=p.read_text(encoding='utf-8')

tree=ast.parse(s)
count=0
funcs=[]
for node in ast.walk(tree):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for dec in node.decorator_list:
            if isinstance(dec, ast.Call):
                func=dec.func
            elif isinstance(dec, (ast.Attribute, ast.Name)):
                func=dec
            else:
                continue
            decor_text=None
            if isinstance(func, ast.Attribute):
                decor_text=getattr(func,'attr',None)
            elif isinstance(func,ast.Name):
                decor_text=func.id
            if decor_text and decor_text in ('command','hybrid_command'):
                count+=1
                funcs.append((node.name,node.lineno,decor_text))

print('found',count,'decorated functions')
print('sample first 10:')
for f in funcs[:10]:
    print(f)
