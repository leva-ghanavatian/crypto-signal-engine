import os, pathlib

ROOT = "."
EXTS = {".py", ".js", ".ts", ".tsx", ".go", ".rs"}
SKIP = {"node_modules", ".git", "dist", "build", "__pycache__", ".venv"}
OUT = "all_code.txt"

with open(OUT, "w", encoding="utf-8") as out:
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP]
        for name in sorted(filenames):
            p = pathlib.Path(dirpath) / name
            if p.suffix not in EXTS:
                continue
            out.write(f"\n===== FILE: {p} =====\n")
            try:
                out.write(p.read_text(encoding="utf-8"))
            except UnicodeDecodeError:
                continue
            out.write("\n")