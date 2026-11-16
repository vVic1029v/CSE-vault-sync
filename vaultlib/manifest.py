#!/usr/bin/env python3
"""Fast sha256 manifest builder for Brightspace/ review diffs.

Output `<prefix>.sums`: lines "<sha256>\\t<./relpath>", sorted by path —
byte-compatible with the old `bs_manifest` bash loop (which forked one
sha256sum per file). Output `<prefix>.stat`: lines
"<size>\\t<mtime_ns>\\t<./relpath>" used as a shortcut cache.

When a previous prefix is given, files whose size+mtime_ns match the
previous stat reuse its sha without rehashing. The vault build wipes
and recopies (fresh mtimes), so equal size+mtime means equal content;
hand edits bump mtime and rehash. Review-only data (rollback restores
from the backup dir, never from manifests), so a missed change would
only affect the review display — and mtime equality without content
change requires deliberate timestamp forgery.

Usage: manifest.py <root> <out_prefix> [prev_prefix]
"""

import hashlib
import locale
import os
import sys

BUF = 1 << 20


def sha_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(BUF), b""):
            h.update(chunk)
    return h.hexdigest()


def scan(root):
    """[(rel, full, size, mtime_ns)] sorted by rel; symlinks skipped."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            if not os.path.isfile(full) or os.path.islink(full):
                continue
            rel = "./" + os.path.relpath(full, root).replace(os.sep, "/")
            st = os.stat(full)
            out.append((rel, full, st.st_size, st.st_mtime_ns))
    return out


def load_prev(prefix):
    """{relpath: (size, mtime_ns, sha)} or {} when unavailable."""
    prev = {}
    try:
        with open(prefix + ".sums", encoding="utf-8") as f:
            sums = dict(
                line.rstrip("\n").split("\t", 1)[::-1]
                for line in f if line.strip()
            )
        with open(prefix + ".stat", encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t", 2)
                if len(parts) != 3 or parts[2] not in sums:
                    continue
                size, mtime_ns, rel = parts
                prev[rel] = (int(size), int(mtime_ns), sums[rel])
    except (OSError, ValueError):
        return {}
    return prev


def main(argv):
    root, out_prefix = argv[1], argv[2]
    # Match the collation of the old `sort` loop (and of comm/join in
    # the review stage): ambient locale, not codepoint order.
    try:
        locale.setlocale(locale.LC_COLLATE, "")
    except locale.Error:
        pass
    prev = load_prev(argv[3]) if len(argv) > 3 else {}
    sums_lines, stat_lines = [], []
    hashed, reused = 0, 0
    for rel, full, size, mtime_ns in scan(root):
        old = prev.get(rel)
        if old is not None and old[0] == size and old[1] == mtime_ns:
            sha = old[2]
            reused += 1
        else:
            sha = sha_of(full)
            hashed += 1
        sums_lines.append(f"{sha}\t{rel}\n")
        stat_lines.append(f"{size}\t{mtime_ns}\t{rel}\n")
    sums_lines.sort(key=lambda ln: locale.strxfrm(ln.split("\t", 1)[1]))
    stat_lines.sort(key=lambda ln: locale.strxfrm(ln.split("\t", 2)[2]))
    with open(out_prefix + ".sums", "w", encoding="utf-8") as f:
        f.writelines(sums_lines)
    with open(out_prefix + ".stat", "w", encoding="utf-8") as f:
        f.writelines(stat_lines)
    print(f"MANIFEST: {len(sums_lines)} files "
          f"({hashed} hashed, {reused} reused)", flush=True)


if __name__ == "__main__":
    main(sys.argv)
