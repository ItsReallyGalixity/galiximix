from pathlib import Path
root=Path('.').resolve()
old=root/ 'modules' / 'leveling.py'
new=root/ 'modules' / 'leveling.new.py'
for p in (old,new):
    s=p.read_text(encoding='utf-8')
    print(p.name)
    print('len',len(s.splitlines()))
    for token in ['@commands.command','@commands.hybrid_command','@commands.hybrid_command(','@commands.command(']:
        print('  ',token, s.count(token))
