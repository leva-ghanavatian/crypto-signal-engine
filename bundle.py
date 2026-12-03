import os, pathlib

EXTS = {".py", ".js", ".ts", ".tsx", ".go", ".rs"}
SKIP = {"node_modules", ".git", "dist", "build", "__pycache__", ".venv"}

with open("all_code.txt", "w", encoding="utf-8") as out:
    for dirpath, dirnames, filenames in os.walk("."):
        dirnames[:] = [d for d in dirnames if d not in SKIP]
        for name in sorted(filenames):
            p = pathlib.Path(dirpath) / name
            if p.suffix not in EXTS:
                continue
            out.write(f"\n===== FILE: {p} =====\n")
            with open(p, encoding="utf-8") as f:
                out.write(f.read())
            out.write("\n")