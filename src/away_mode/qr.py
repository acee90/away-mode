"""Pure-Python QR Code generator (Byte mode, ECC Level L, Versions 1-8) for terminal output."""

from __future__ import annotations

# Capacity in bytes for ECC Level L, Versions 1..8
_BYTE_CAP_L = {
    1: 17,
    2: 32,
    3: 53,
    4: 78,
    5: 106,
    6: 134,
    7: 154,
    8: 192,
}

# (total_codewords, ec_codewords_per_block, num_blocks_g1, data_cw_g1, num_blocks_g2, data_cw_g2)
_RS_BLOCKS_L = {
    1: (26, 7, 1, 19, 0, 0),
    2: (44, 10, 1, 34, 0, 0),
    3: (70, 15, 1, 55, 0, 0),
    4: (100, 20, 1, 80, 0, 0),
    5: (134, 26, 1, 108, 0, 0),
    6: (172, 18, 2, 68, 0, 0),
    7: (196, 20, 2, 78, 0, 0),
    8: (242, 24, 2, 97, 0, 0),
}

_ALIGNMENT_POS = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
    7: [6, 22, 38],
    8: [6, 24, 42],
}

# GF(256) with primitive polynomial 0x11D
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        next_poly = [0] * (len(poly) + 1)
        root = _GF_EXP[i]
        for j, coef in enumerate(poly):
            next_poly[j] ^= coef
            next_poly[j + 1] ^= _gf_mul(coef, root)
        poly = next_poly
    return poly


def _rs_remainder(data: list[int], degree: int) -> list[int]:
    gen = _rs_generator(degree)
    buf = list(data) + [0] * degree
    for i in range(len(data)):
        coef = buf[i]
        if coef != 0:
            for j in range(len(gen)):
                buf[i + j] ^= _gf_mul(gen[j], coef)
    return buf[len(data):]


def _choose_version(length: int) -> int:
    for v, cap in _BYTE_CAP_L.items():
        if length <= cap:
            return v
    raise ValueError(f"Data too long for QR (max {_BYTE_CAP_L[8]} bytes, got {length})")


def _encode_data(raw: bytes, version: int) -> list[int]:
    _, ec_len, b1, d1, b2, d2 = _RS_BLOCKS_L[version]
    total_data_cw = b1 * d1 + b2 * d2

    bits: list[int] = []

    def push_bits(val: int, count: int) -> None:
        for shift in range(count - 1, -1, -1):
            bits.append((val >> shift) & 1)

    # Mode: Byte (0100) + 8-bit char count (for versions 1..9)
    push_bits(0b0100, 4)
    push_bits(len(raw), 8)
    for b in raw:
        push_bits(b, 8)

    # Terminator & byte padding
    max_bits = total_data_cw * 8
    term = min(4, max_bits - len(bits))
    push_bits(0, term)
    while len(bits) % 8 != 0:
        bits.append(0)

    cw: list[int] = []
    for i in range(0, len(bits), 8):
        byte = 0
        for b in bits[i : i + 8]:
            byte = (byte << 1) | b
        cw.append(byte)

    pad_bytes = (0xEC, 0x11)
    idx = 0
    while len(cw) < total_data_cw:
        cw.append(pad_bytes[idx % 2])
        idx += 1

    # Split into blocks and compute RS ECC
    blocks_data: list[list[int]] = []
    blocks_ec: list[list[int]] = []
    pos = 0
    for count, size in ((b1, d1), (b2, d2)):
        for _ in range(count):
            blk = cw[pos : pos + size]
            pos += size
            blocks_data.append(blk)
            blocks_ec.append(_rs_remainder(blk, ec_len))

    interleaved: list[int] = []
    max_d = max(d1, d2)
    for i in range(max_d):
        for blk in blocks_data:
            if i < len(blk):
                interleaved.append(blk[i])
    for i in range(ec_len):
        for ec in blocks_ec:
            interleaved.append(ec[i])
    return interleaved


def _make_matrix(version: int, codewords: list[int]) -> list[list[int]]:
    size = version * 4 + 17
    grid: list[list[int | None]] = [[None] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    def set_mod(r: int, c: int, val: int, lock: bool = True) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = val
            if lock:
                reserved[r][c] = True

    # Finder patterns + separators
    for fr, fc in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = fr + dr, fc + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    set_mod(r, c, 0)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    set_mod(r, c, 1)
                else:
                    set_mod(r, c, 0)

    # Alignment patterns
    pos = _ALIGNMENT_POS[version]
    for ar in pos:
        for ac in pos:
            if reserved[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)) else 0
                    set_mod(ar + dr, ac + dc, val)

    # Timing patterns
    for i in range(8, size - 8):
        bit = 1 if i % 2 == 0 else 0
        if not reserved[6][i]:
            set_mod(6, i, bit)
        if not reserved[i][6]:
            set_mod(i, 6, bit)

    # Dark module & reserve format info areas
    set_mod(size - 8, 8, 1)
    for i in range(9):
        if not reserved[8][i]:
            reserved[8][i] = True
        if not reserved[i][8]:
            reserved[i][8] = True
    for i in range(size - 8, size):
        if not reserved[8][i]:
            reserved[8][i] = True
    for i in range(size - 7, size):
        if not reserved[i][8]:
            reserved[i][8] = True

    if version >= 7:
        for i in range(6):
            for j in range(3):
                reserved[size - 11 + j][i] = True
                reserved[i][size - 11 + j] = True

    # Place data bits
    bit_stream = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            bit_stream.append((cw >> shift) & 1)

    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for c in (col, col - 1):
                if not reserved[r][c]:
                    b = bit_stream[bit_idx] if bit_idx < len(bit_stream) else 0
                    bit_idx += 1
                    # Apply mask 0: (r + c) % 2 == 0
                    grid[r][c] = b ^ (1 if (r + c) % 2 == 0 else 0)
        col -= 2
        upward = not upward

    # Format info for ECC L (01) + Mask 0 (000) -> 0b01000 = 8 -> BCH(15,5) ^ 0x5412 = 0x77C4
    fmt_bits = 0x77C4
    for i in range(15):
        bit = (fmt_bits >> (14 - i)) & 1
        # Horizontal/vertical around top-left
        if i < 6:
            grid[8][i] = bit
        elif i == 6:
            grid[8][7] = bit
        elif i == 7:
            grid[8][8] = bit
        elif i == 8:
            grid[7][8] = bit
        else:
            grid[14 - i][8] = bit

        # The second copy uses seven vertical modules and eight horizontal modules.
        if i < 7:
            grid[size - 1 - i][8] = bit
        else:
            grid[8][size - 15 + i] = bit

    # Version info for v7..v8 (BCH(18,6))
    if version >= 7:
        rem = version
        for _ in range(12):
            rem = (rem << 1) ^ (0x1F25 if (rem & 0x20000) else 0)
        # Precomputed version info for 7 and 8
        ver_bits = 0x07C94 if version == 7 else 0x085BC
        for i in range(18):
            bit = (ver_bits >> i) & 1
            a, b = divmod(i, 3)
            grid[a][size - 11 + b] = bit
            grid[size - 11 + b][a] = bit

    return [[int(cell or 0) for cell in row] for row in grid]


def encode_qr_matrix(text: str) -> list[list[int]]:
    """Return a 2D QR code matrix (1=dark, 0=light) for the given text."""
    raw = text.encode("utf-8")
    version = _choose_version(len(raw))
    codewords = _encode_data(raw, version)
    return _make_matrix(version, codewords)


def render_qr_ansi(text: str, border: int = 4) -> str:
    """Render a compact UTF-8 half-block QR code for terminal display."""
    matrix = encode_qr_matrix(text)
    size = len(matrix)
    padded_size = size + border * 2

    def get(r: int, c: int) -> int:
        mr, mc = r - border, c - border
        if 0 <= mr < size and 0 <= mc < size:
            return matrix[mr][mc]
        return 0

    lines: list[str] = []
    # Invert for dark terminal readability (white background module = 0 -> light block)
    for r in range(0, padded_size, 2):
        row_chars: list[str] = []
        for c in range(padded_size):
            top = get(r, c)
            bot = get(r + 1, c) if (r + 1) < padded_size else 0
            # Dark module = space (terminal bg), Light module = block
            if top == 0 and bot == 0:
                row_chars.append("█")
            elif top == 0 and bot == 1:
                row_chars.append("▀")
            elif top == 1 and bot == 0:
                row_chars.append("▄")
            else:
                row_chars.append(" ")
        lines.append("".join(row_chars))
    return "\n".join(lines)
