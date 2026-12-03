import os

with open("all_code.txt", "w", encoding="utf-8") as out:
    for dirpath, dirnames, filenames in os.walk("."):
        for name in filenames:
            p = os.path.join(dirpath, name)
            out.write(f"\n===== FILE: {p} =====\n")
            with open(p, encoding="utf-8") as f:
                out.write(f.read())
            out.write("\n")