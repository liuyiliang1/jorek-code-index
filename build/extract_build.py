"""Extract the BUILD layer: which .f90 files actually reach an executable.

Why this exists
---------------
The index could answer "where is this procedure" and "who calls it" but not the
one question that decides whether any of it matters: **is this file in the
binary?**  `models/` holds 21 model directories; `Makefile` compiles exactly one
of them (`Makefile:136 DIRS += ... models/$(MODEL) ...`).  So 202/203 of the
model code is dead code for a given build, and nothing in the index said so.

What cannot be known from the checkout
--------------------------------------
`Makefile:12` does `include Makefile.inc`, but **Makefile.inc is not in the
tree** -- it is produced by copying one of the 33 `Make.inc/Makefile.*.inc`
fragments (or by `util/config.sh`, which `sed -i`s it).  Its `MODEL = ...` line
therefore lives outside the source tree.  This extractor takes an explicit
`--model` and records that choice in `build_meta`, so every `compiled` flag
carries its assumption instead of pretending to be absolute.
"""
import argparse
import collections
import json
import os
import re
import sqlite3

ROOT = r"K:\JOREK_code_data\source\JOREK_sputoff_bc53cc561"
DB = r"K:\JOREK_code_data\db\jorek.db"


def parse_dirs(makefile_text):
    """Return (literal DIRS list, conditional prefix dir)."""
    m = re.search(r"DIRS \+=\s*(.*?)\n\nDIRS\+=", makefile_text, re.S)
    block = m.group(1) if m else ""
    dirs = []
    for line in block.splitlines():
        d = line.split("#")[0].strip().rstrip("\\").strip()
        if d:
            dirs.append(d)
    cond = re.search(r"ifneq .*?SINGLE_N_STABILITY.*?\nDIRS := ([^\n]+)\n",
                     makefile_text, re.S)
    return dirs, (cond.group(1).strip() if cond else "")


def resolve(d, model):
    return d.replace("$(MODEL)", model)


def norm(p):
    return p.replace("\\", "/").strip("/")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="model600",
                    help="the value of MODEL in Makefile.inc (model600 default: "
                         "the build target this workspace actually uses)")
    ap.add_argument("--db", default=DB)
    args = ap.parse_args()

    mkt = open(os.path.join(ROOT, "Makefile"), encoding="utf-8",
               errors="replace").read()
    dirs_raw, cond_dir = parse_dirs(mkt)
    resolved = [resolve(d, args.model) for d in dirs_raw]

    # ---- per-directory inventory ------------------------------------
    rows = []
    for raw, d in zip(dirs_raw, resolved):
        p = os.path.join(ROOT, d)
        n = 0
        if os.path.isdir(p):
            n = sum(1 for f in os.listdir(p) if f.lower().endswith(".f90"))
        rows.append((d, 1 if "$" not in raw else 2, n,
                     1 if os.path.isdir(p) else 0,
                     "model-slot" if "$" in raw else
                     ("root" if d == "." else "source")))

    # DIRS is written literally as `models/$(MODEL)`, so the {model} directory is
    # already in the search path whatever MODEL resolves to.  What MODEL chooses
    # is WHICH model dir exists -- that is what decides which 200 files are dead.
    models_on_disk = sorted(d for d in os.listdir(os.path.join(ROOT, "models"))
                            if os.path.isdir(os.path.join(ROOT, "models", d)))
    for dm in re.findall(r"models/\$\(MODEL\)", "".join(dirs_raw)):
        pass  # slot is model-agnostic; correctness comes from models_on_disk

    filedirs = set()
    for d in dirs_raw:                      # raw, so $(MODEL) stays a slot
        filedirs.add(norm(d))

    bfiles = []
    for dirpath, _sub, names in os.walk(ROOT):
        for nm in names:
            if not nm.lower().endswith(".f90"):
                continue
            rel = norm(os.path.relpath(os.path.join(dirpath, nm), ROOT))
            d = norm(os.path.dirname(rel)) or "."
            model_required = ""
            mm = re.match(r"models/(model\w+)/", rel)
            if mm:
                model_required = mm.group(1)
                # a file under models/<X>/ compiles iff <X> is the selected MODEL
                compiled = 1 if (model_required == args.model
                                 and "models/$(MODEL)" in filedirs) else 0
            else:
                compiled = 1 if d in filedirs else 0
            bfiles.append((rel, d, compiled, model_required))

    # ---- basename collision (Makefile:179/248 key objects by basename) ----
    byname = collections.defaultdict(list)
    for rel, d, compiled, _req in bfiles:
        if compiled:
            byname[os.path.basename(rel)].append(rel)
    conflicts = [(n, sorted(v)) for n, v in byname.items() if len(v) > 1]

    # ---- model inventory --------------------------------------------
    mrows = []
    for m in models_on_disk:
        p = os.path.join(ROOT, "models", m)
        fs = [f for f in os.listdir(p) if f.lower().endswith(".f90")]
        lines = 0
        for f in fs:
            with open(os.path.join(p, f), encoding="utf-8",
                      errors="replace") as fh:
                lines += fh.read().count("\n") + 1
        mrows.append((m, len(fs), lines, 1 if m == args.model else 0))

    # ---- write ------------------------------------------------------
    db = sqlite3.connect(args.db)
    db.executescript("""
      DROP TABLE IF EXISTS build_dirs;
      DROP TABLE IF EXISTS build_files;
      DROP TABLE IF EXISTS build_models;
      DROP TABLE IF EXISTS build_conflicts;
      CREATE TABLE IF NOT EXISTS build_meta(key TEXT PRIMARY KEY, value TEXT);
      CREATE TABLE build_dirs(dir TEXT PRIMARY KEY, dir_kind INT, n_f90 INT,
                              present INT, role TEXT);
      CREATE TABLE build_files(path TEXT PRIMARY KEY, dir TEXT, compiled INT,
                               model_required TEXT);
      CREATE TABLE build_models(model TEXT PRIMARY KEY, n_files INT, n_lines INT,
                                selected INT);
      CREATE TABLE build_conflicts(name TEXT, files TEXT);
    """)
    db.executemany("INSERT INTO build_dirs VALUES (?,?,?,?,?)", rows)
    db.executemany("INSERT INTO build_files VALUES (?,?,?,?)", bfiles)
    db.executemany("INSERT INTO build_models VALUES (?,?,?,?)", mrows)
    db.executemany("INSERT INTO build_conflicts VALUES (?,?)",
                   [(n, " | ".join(v)) for n, v in conflicts])
    meta = {
        "active_model": args.model,
        "model_source": "Make.inc/Makefile.*.inc -> Makefile.inc (NOT in the "
                        "tree); util/config.sh writes it",
        "makefile_inc_present": str(os.path.exists(
            os.path.join(ROOT, "Makefile.inc"))),
        "n_dirs": str(len(resolved)),
        "n_dirs_missing": str(sum(1 for r in rows if not r[3])),
        "single_n_conditional_dir": cond_dir,
        "modules_dir_include_line": "Makefile:12",
        "defaults_include_line": "Makefile:72",
        "dirs_list_lines": "Makefile:127-174",
        "object_key": "basename only (Makefile:179 depends, Makefile:248 objs)",
        "duplicate_check_lines": "Makefile:182-187 (prints a warning, does NOT fail)",
        "n_compiled_files": str(sum(1 for b in bfiles if b[2])),
        "n_files": str(len(bfiles)),
    }
    # ★ REPlACE, not plain INSERT: `build_meta` survives the DROP of its
    # siblings now (see the note above the script), so a rebuild would otherwise
    # raise UNIQUE constraint failed on the second run.
    db.executemany("INSERT OR REPLACE INTO build_meta VALUES (?,?)", meta.items())
    db.commit()

    ncomp = sum(1 for b in bfiles if b[2])
    print("model=%s  dirs=%d (missing %d)  files=%d  compiled=%d  dead=%d"
          % (args.model, len(resolved), sum(1 for r in rows if not r[3]),
             len(bfiles), ncomp, len(bfiles) - ncomp))
    print("basename collisions in the compiled set: %d" % len(conflicts))
    for n, v in conflicts:
        print("   %-24s <- %s" % (n, " + ".join(v)))
    db.close()


if __name__ == "__main__":
    main()
