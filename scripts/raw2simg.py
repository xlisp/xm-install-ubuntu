#!/usr/bin/env python3
"""Minimal raw -> Android sparse image converter (img2simg replacement).

Scans a raw ext4 image, emits RAW chunks for data runs and FILL(0) chunks
for zero runs, so `fastboot flash userdata` streams chunk-by-chunk instead
of downloading the whole image into device RAM (a 12G raw download fails:
"device does not support downloads of that size").

Usage: raw2simg.py <raw.img> <sparse.img> [chunk_mb]
"""
import struct
import sys

SPARSE_MAGIC = 0xED26FF3A
RAW = 0xCAC1
FILL = 0xCAC2
DONT_CARE = 0xCAC3
BLK = 4096
SCAN = 4 * 1024 * 1024  # zero-run granularity (4 MiB)


def main():
    raw_path, out_path = sys.argv[1], sys.argv[2]
    chunk_mb = int(sys.argv[3]) if len(sys.argv) > 3 else 64
    chunk = chunk_mb * 1024 * 1024

    total = 0
    chunks = []
    zero_start = None
    buf_start = 0
    pos = 0
    with open(raw_path, "rb") as f:
        while True:
            data = f.read(SCAN)
            if not data:
                break
            if data.count(0) == len(data):
                # zero run: flush pending raw first
                if zero_start is None:
                    if pos > buf_start:
                        chunks.append((RAW, raw_path, buf_start, pos))
                    zero_start = pos
                # extend while still zero (also flush big raw accumulation)
            else:
                if zero_start is not None:
                    chunks.append((FILL, None, zero_start, pos))
                    zero_start = None
                    buf_start = pos
                elif pos == 0:
                    buf_start = 0
            pos += len(data)
            # guard: if raw buffer too big, flush
            if zero_start is None and pos - buf_start >= chunk:
                chunks.append((RAW, raw_path, buf_start, pos))
                buf_start = pos
    if zero_start is not None:
        chunks.append((FILL, None, zero_start, pos))
    elif pos > buf_start:
        chunks.append((RAW, raw_path, buf_start, pos))
    total = pos
    if total % BLK:
        pad = BLK - (total % BLK)
        chunks.append((FILL, None, total, total + pad))
        total += pad

    out_chunks = []
    for kind, path, start, end in chunks:
        n = (end - start) // BLK
        if kind == RAW:
            for s in range(start, end, chunk):
                e = min(s + chunk, end)
                out_chunks.append((RAW, path, s, e))
        else:
            out_chunks.append((kind, path, start, end))
    # recompute block counts per chunk
    nblocks = sum((e - s) // BLK for _, _, s, e in out_chunks)
    assert nblocks == total // BLK, (nblocks, total // BLK)

    with open(out_path, "wb") as out:
        hdr = struct.pack("<IIIHHIIII", SPARSE_MAGIC, 1, 0, 28, 12,
                          total // BLK, len(out_chunks), BLK, 0)
        out.write(hdr)
        for kind, path, s, e in out_chunks:
            n = (e - s) // BLK
            if kind == RAW:
                out.write(struct.pack("<HhII", RAW, 0, 0, n))
                with open(path, "rb") as f:
                    f.seek(s)
                    left = e - s
                    while left:
                        b = f.read(min(left, 8 * 1024 * 1024))
                        out.write(b)
                        left -= len(b)
            elif kind == FILL:
                out.write(struct.pack("<HhII", FILL, 0, 0, n))
                out.write(struct.pack("<I", 0))
            else:
                out.write(struct.pack("<HhII", kind, 0, 0, n))
    print(f"sparse written: {total // 1024 // 1024} MiB image, "
          f"{len(out_chunks)} chunks")


if __name__ == "__main__":
    main()
