"""Record which build of the index a given DB actually is.

Why this exists: during the 2026-12-09 rebuild the DB went 44.9 MB -> 4 KB (empty)
-> 41.8 MB while four audit agents were querying it concurrently. Every one of
them reported different numbers for the same command (use grid_to_wall: 66, then
65, then 64) and NOTHING in the output said "the index is being rewritten right
now". A map that cannot say how old it is cannot be trusted at all.

So: stamp the DB at the end of every rebuild, and make jq.py print that stamp as
the first line of every answer. If the -wal/-shm sidecar files exist, the DB has
an open writer and is probably mid-rebuild -- jq.py flags that too.
"""
import hashlib
import os
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'db', 'jorek.db')


def md5_of(path, blocks=1 << 20):
    h = hashlib.md5()
    with open(path, 'rb') as fh:
        while True:
            b = fh.read(blocks)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def main():
    if not os.path.exists(DB):
        sys.exit('no db at %s' % DB)
    db = sqlite3.connect(DB)
    db.execute('CREATE TABLE IF NOT EXISTS build_meta(key TEXT PRIMARY KEY, '
               'value TEXT)')

    # Counts that a reader would want to sanity-check against, taken from the DB
    # itself rather than remembered from a log line.
    counts = {}
    for label, sql in (
            ('n_files', "SELECT COUNT(*) FROM files"),
            ('n_symbols', "SELECT COUNT(*) FROM symbols"),
            ('n_calls', "SELECT COUNT(*) FROM calls"),
            ('n_nml', "SELECT COUNT(*) FROM nml_vars"),
            ('n_var_uses', "SELECT COUNT(*) FROM var_uses"),
            ('n_var_docs', "SELECT COUNT(*) FROM var_docs"),
    ):
        try:
            counts[label] = db.execute(sql).fetchone()[0]
        except sqlite3.Error:
            counts[label] = 0

    # Fold the WAL back into the main file and switch the database to a plain
    # rollback journal: from here on `jorek.db` is ONE file that a reader can open
    # immutable.  Leaving it in WAL mode made every `jq.py` run create -wal/-shm
    # and print "INDEX MAY BE REBUILDING", i.e. a warning that was always wrong.
    try:
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        db.execute('PRAGMA journal_mode=DELETE')
    except sqlite3.Error as e:
        print('  (could not leave WAL mode: %s)' % e)
    db.commit()

    # ★ A database cannot store the md5 of the file that CONTAINS that md5 -- it
    # is self-referential and can never match. The old code did the next worse
    # thing: it hashed the file, then INSERTed build_meta into the same file, so
    # `index_md5` was stale by one write. Measured 2026-12-10: stamped
    # eda6c5d6a14f..., actual 26408b73f0d8... -- so "is this the DB that was
    # built?" had no verifiable answer and a stale index looked fresh.
    #
    # The fix is a CONTENT hash that excludes the stamp table: hash every
    # table's rows in a fixed order. That is stable (it does not change when
    # build_meta is rewritten) and it still detects any real edit to the
    # index, which is what the md5 was for. `verify_stamp.py` recomputes it.
    #
    # ★ This MUST run while `db` is still open. The first attempt called it
    # after `db.close()` and died with "Cannot operate on a closed database"
    # -- at step 17/19, i.e. after ~13 minutes of rebuild work.
    def content_hash():
        # ORDER BY every column: some tables are WITHOUT ROWID (no `rowid`),
        # and a full-column sort is deterministic regardless.
        parts = []
        for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' "
                              "AND name NOT LIKE 'sqlite_%' AND name <> 'build_meta' "
                              "ORDER BY name"):
            parts.append(t)
            cols = [c[1] for c in db.execute('PRAGMA table_info(%s)' % t)]
            parts.append(','.join(cols))
            order = ','.join('"%s"' % c for c in cols) or '1'
            for row in db.execute('SELECT * FROM %s ORDER BY %s' % (t, order)):
                parts.append(repr(row))
        return hashlib.md5('\n'.join(parts).encode('utf-8')).hexdigest()

    content_md5 = content_hash()
    db.close()

    meta = {
        'index_content_md5': content_md5,
        'index_bytes': str(os.path.getsize(DB)),
        'index_built': time.strftime('%Y-%m-%d %H:%M:%S'),
        'build_version': 'v4-%s' % time.strftime('%Y%m%d-%H%M%S'),
    }
    meta.update({k: str(v) for k, v in counts.items()})

    db = sqlite3.connect(DB)
    db.execute('PRAGMA journal_mode=DELETE')
    db.execute('CREATE TABLE IF NOT EXISTS build_meta(key TEXT PRIMARY KEY, '
               'value TEXT)')
    for k, v in meta.items():
        db.execute('INSERT INTO build_meta(key,value) VALUES (?,?) '
                   'ON CONFLICT(key) DO UPDATE SET value=excluded.value', (k, v))
    # Drop any md5 column left by older builds: storing it was the self-reference
    # bug, and a stale value is worse than an absent one.
    db.execute("DELETE FROM build_meta WHERE key IN "
               "('index_md5','index_file_md5_prestamp')")
    db.commit()
    db.close()

    # The md5 of the file itself CANNOT live inside that file (inserting it
    # rewrites the file). So it goes to a sidecar next to the DB; jq.py uses
    # `index_content_md5` from build_meta, which is stable across later
    # build_meta rewrites.
    final = md5_of(DB)
    with open(DB + '.md5', 'w', encoding='utf-8') as fh:
        fh.write('%s  %s\n' % (final, os.path.basename(DB)))
    meta['index_file_md5'] = final

    print('index stamped:')
    for k in ('build_version', 'index_built', 'index_content_md5',
              'index_file_md5', 'index_bytes', 'n_files', 'n_symbols',
              'n_calls', 'n_nml', 'n_var_uses', 'n_var_docs'):
        print('  %-18s %s' % (k, meta.get(k, '-')))
    print('  (index_content_md5 = hash of every row but build_meta; that is the '
          'durable stamp. index_file_md5 = bytes on disk, also in %s.md5)'
          % os.path.basename(DB))


if __name__ == '__main__':
    main()
