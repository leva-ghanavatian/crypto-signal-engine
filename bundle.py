import os, pathlib

EXTS = {".py", ".js", ".ts", ".tsx", ".go", ".rs"}

with open("all_code.txt", "w", encoding="utf-8") as out:
    for dirpath, dirnames, filenames in os.walk("."):
        for name in filenames:
            p = pathlib.Path(dirpath) / name
            if p.suffix not in EXTS:
                continue
            out.write(f"\n===== FILE: {p} =====\n")
            with open(p, encoding="utf-8") as f:
                out.write(f.read())
            out.write("\n")