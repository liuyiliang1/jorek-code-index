import sqlite3

db = sqlite3.connect(r"K:\JOREK_code_data\db\jorek.db")
db.execute("UPDATE build_meta SET value=? WHERE key='object_key'",
           ("objects keyed by basename (Makefile:179 depends, Makefile:248 objs)",
            ))
db.execute("UPDATE build_meta SET value=? WHERE key='duplicate_check_lines'",
           ("Makefile:182-187 prints the collision but does NOT fail the build",
            ))
db.commit()
for k, v in db.execute("select key,value from build_meta"):
    print("  %-26s %s" % (k, v))
