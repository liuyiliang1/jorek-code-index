"""Recompute the stamp and compare it with what build_meta claims.

Run this when you suspect the index is stale, or after copying jorek.db
somewhere. Exit 0 = the file's content is what the stamp describes.

Why a content hash and not a file md5: a SQLite file cannot contain its own
md5 (self-reference), and the previous code hashed the file BEFORE inserting
the stamp rows, so `index_md5` was stale by one write and never matched
(measured 2026-12-10: stamped eda6c5d6a14f..., actual 26408b73f0d8...).
`index_content_md5` hashes table rows in a fixed order, EXCLUDING build_meta,
so rewriting the stamp itself does not change it.
"""
import hashlib, os, sqlite3, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'db', 'jorek.db')


def content_hash(db):
    # ORDER BY every column: some tables are WITHOUT ROWID (no `rowid`).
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


def main():
    if not os.path.exists(DB):
        print('no database at %s' % DB)
        return 2
    db = sqlite3.connect(DB)
    stamped = dict(db.execute('SELECT key,value FROM build_meta'))
    actual = content_hash(db)
    db.close()

    print('stamped content :', stamped.get('index_content_md5', '(none)'))
    print('actual content  :', actual)
    print('build_version   :', stamped.get('build_version', '?'))
    print('built           :', stamped.get('index_built', '?'))
    print('files/calls     :', stamped.get('n_files', '?'), '/',
          stamped.get('n_calls', '?'))
    ok = stamped.get('index_content_md5') == actual
    print()
    print('STAMP OK' if ok else 'STAMP MISMATCH -- the index was modified after '
          'it was stamped, or built by an older stamp_index.py')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
