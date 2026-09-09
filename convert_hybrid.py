import pathlib, re

base = pathlib.Path(r"C:\Users\Galix\Downloads\Galiximix Release Branch Beta")
files = [base / "bot.py"] + list((base / "modules").glob("*.py"))
for f in files:
    text = f.read_text(encoding="utf-8")
    new_text = re.sub(r"@commands\.hybrid_command", "@commands.slash_command", text)
    new_text = re.sub(r"@bot\.hybrid_command", "@bot.slash_command", new_text)
    if new_text != text:
        f.write_text(new_text, encoding="utf-8")
        print(f"Updated {f.name}")
    else:
        print(f"Skipped {f.name} (no changes)")
