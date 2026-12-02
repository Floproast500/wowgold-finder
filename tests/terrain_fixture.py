"""A made-up terrain tile in the game's ADT format: flat ground, a ridge (cliffs on both
sides) with one gap, and a plateau with cliffs all round."""
import struct

RIDGE_ROWS = range(60, 68)    # vertex rows of the ridge
GAP_COLS = range(100, 116)    # the way through it
PLATEAU = (range(90, 121), range(30, 61))


def height(r, c):
    """Height at vertex (row, col) of the tile (0..128); inner points are at x.5."""
    pr, pc = PLATEAU
    if pr.start <= r <= pr.stop - 1 and pc.start <= c <= pc.stop - 1:
        return 100.0
    if RIDGE_ROWS.start <= r <= RIDGE_ROWS.stop - 1 and not (GAP_COLS.start <= c <= GAP_COLS.stop - 1):
        return 100.0
    return 0.0


def _chunk(tag, data):
    return tag[::-1] + struct.pack("<I", len(data)) + data


def adt():
    out = _chunk(b"MVER", struct.pack("<I", 18))
    for iy in range(16):
        for ix in range(16):
            header = bytearray(128)
            struct.pack_into("<3I", header, 0, 0, ix, iy)
            struct.pack_into("<3f", header, 0x68, 0.0, 0.0, 0.0)
            hs = []
            for i in range(17):
                if i % 2 == 0:
                    hs += [height(iy * 8 + i // 2, ix * 8 + j) for j in range(9)]
                else:
                    hs += [height(iy * 8 + i // 2 + 0.5, ix * 8 + j + 0.5) for j in range(8)]
            out += _chunk(b"MCNK", bytes(header) + _chunk(b"MCVT", struct.pack("<145f", *hs)))
    return out


def wdt(tile_id, row=32, col=32):
    ids = [0] * (4096 * 8)
    ids[(row * 64 + col) * 8] = tile_id
    return _chunk(b"MVER", struct.pack("<I", 18)) + _chunk(b"MAID", struct.pack(f"<{len(ids)}I", *ids))
