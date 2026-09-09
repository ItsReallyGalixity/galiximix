import ast
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "modules" / "leveling.py"
NEW = ROOT / "modules" / "leveling.new.py"


def read_text(p: Path):
    return p.read_text(encoding="utf-8")


def syntax_check(path: Path):
    try:
        source = read_text(path)
        compile(source, str(path), "exec")
        return True, None
    except Exception as e:
        return False, str(e)


def extract_commands(source: str):
    tree = ast.parse(source)
    commands = {}

    # Walk all FunctionDef nodes, including those inside classes
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        # check decorators
        for dec in node.decorator_list:
            # decorator is call e.g. @commands.command(name="x") or @commands.hybrid_command(...)
            func = None
            if isinstance(dec, ast.Call):
                func = dec.func
            elif isinstance(dec, (ast.Attribute, ast.Name)):
                func = dec
            else:
                continue

            # get decorator name text
            decor_text = None
            if isinstance(func, ast.Attribute):
                decor_text = getattr(func, "attr", None)
            elif isinstance(func, ast.Name):
                decor_text = func.id

            if decor_text and decor_text in ("command", "hybrid_command"):
                # determine command name from keywords
                cmd_name = None
                if isinstance(dec, ast.Call):
                    for kw in dec.keywords:
                        if kw.arg == "name":
                            if isinstance(kw.value, ast.Constant):
                                cmd_name = kw.value.value
                            break
                if not cmd_name:
                    cmd_name = node.name

                # extract source for function using lineno/end_lineno
                try:
                    start = node.lineno - 1
                    end = node.end_lineno
                    lines = source.splitlines()
                    snippet = "\n".join(lines[start:end])
                except Exception:
                    snippet = f"def {node.name}(...):\n    <source unavailable>"

                h = hashlib.sha256(snippet.encode("utf-8")).hexdigest()
                commands.setdefault(cmd_name, []).append({
                    "name": cmd_name,
                    "func_name": node.name,
                    "lineno": node.lineno,
                    "end_lineno": getattr(node, "end_lineno", None),
                    "hash": h,
                    "snippet": snippet,
                })

    return commands


def summarize(old_map, new_map):
    all_cmds = sorted(set(list(old_map.keys()) + list(new_map.keys())))
    report = {
        "old_count": sum(len(v) for v in old_map.values()),
        "new_count": sum(len(v) for v in new_map.values()),
        "commands": [],
    }
    for cmd in all_cmds:
        old_entries = old_map.get(cmd, [])
        new_entries = new_map.get(cmd, [])
        equal = False
        diff = False
        details = {"name": cmd, "in_old": bool(old_entries), "in_new": bool(new_entries), "old_occurrences": len(old_entries), "new_occurrences": len(new_entries), "equal": None, "old_sample": None, "new_sample": None}
        if old_entries and new_entries:
            # compare first occurrence hashes
            old_h = old_entries[0]["hash"]
            new_h = new_entries[0]["hash"]
            details["old_sample"] = old_entries[0]["snippet"]
            details["new_sample"] = new_entries[0]["snippet"]
            details["equal"] = old_h == new_h
        report["commands"].append(details)
    return report


def main():
    ok_new, err = syntax_check(NEW)
    print(f"SYNTAX_CHECK_NEW: {ok_new}")
    if not ok_new:
        print(f"ERROR: {err}")

    old_src = read_text(OLD)
    new_src = read_text(NEW)

    old_map = extract_commands(old_src)
    new_map = extract_commands(new_src)

    rep = summarize(old_map, new_map)

    # Print high-level summary
    print('\n=== Summary ===')
    print(f"Commands in old file: {len(old_map)} (distinct names), total occurrences: {rep['old_count']}")
    print(f"Commands in new file: {len(new_map)} (distinct names), total occurrences: {rep['new_count']}")

    diffs = [c for c in rep['commands'] if c['in_old'] and c['in_new'] and not c['equal']]
    only_old = [c for c in rep['commands'] if c['in_old'] and not c['in_new']]
    only_new = [c for c in rep['commands'] if c['in_new'] and not c['in_old']]

    print(f"\nCommands present only in old: {len(only_old)}")
    for c in only_old[:50]:
        print(f" - {c['name']}")
    if len(only_old) > 50:
        print("  (truncated)")

    print(f"\nCommands present only in new: {len(only_new)}")
    for c in only_new[:50]:
        print(f" - {c['name']}")
    if len(only_new) > 50:
        print("  (truncated)")

    print(f"\nCommands that differ (same name, different first-occurrence implementation): {len(diffs)}")
    for c in diffs:
        print('\n---')
        print(f"Command: {c['name']}")
        print(f"Old sample lines (first occurrence):\n{c['old_sample'][:1000]}")
        print('...')
        print(f"New sample lines (first occurrence):\n{c['new_sample'][:1000]}")

    # Also write JSON report
    out = ROOT / "tools" / "leveling_compare_report.json"
    out.write_text(json.dumps(rep, indent=2), encoding="utf-8")
    print(f"\nWrote JSON report to: {out}")

if __name__ == '__main__':
    main()
