"""
qr_render.py — Generador de códigos QR (ISO/IEC 18004, nivel L, modo Byte) en Python puro.
No requiere librerías externas: dibuja la matriz QR directamente en un tk.Canvas.
"""
from __future__ import annotations

import tkinter as tk

# Exponencial y logaritmo en GF(2^8) con polinomio primitivo 0x11D (285)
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
    return _GF_EXP[(_GF_LOG[a] + _GF_LOG[b]) % 255]


def _rs_generator_poly(nsym: int) -> list[int]:
    g = [1]
    for i in range(nsym):
        nxt = [0] * (len(g) + 1)
        term = _GF_EXP[i]
        for j, c in enumerate(g):
            nxt[j] ^= c
            nxt[j + 1] ^= _gf_mul(c, term)
        g = nxt
    return g


def _rs_encode(data: list[int], nsym: int) -> list[int]:
    gen = _rs_generator_poly(nsym)
    res = [0] * nsym
    for b in data:
        factor = b ^ res[0]
        res = res[1:] + [0]
        for i in range(nsym):
            res[i] ^= _gf_mul(gen[i + 1], factor)
    return res


# Versiones Byte-mode (ECC nivel L): (version, size, total_data_bytes, ec_bytes_per_block, num_blocks)
_VERSIONS = [
    (1, 21, 17, 7, 1),
    (2, 25, 32, 10, 1),
    (3, 29, 53, 15, 1),
    (4, 33, 78, 20, 1),
    (5, 37, 106, 26, 1),
    (6, 41, 134, 18, 2),
]

_ALIGNMENT_CENTERS = {
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
}


def _bit_len_count(version: int) -> int:
    return 8 if version <= 9 else 16


def _build_codewords(text: str) -> tuple[int, int, list[int]]:
    raw = text.encode("utf-8")
    n_bytes = len(raw)
    chosen = None
    for ver, size, cap, ec_len, n_blocks in _VERSIONS:
        # 4 bits mode (0100) + count bits + 8*n_bytes bits
        needed_bits = 4 + _bit_len_count(ver) + 8 * n_bytes
        if (needed_bits + 7) // 8 <= cap:
            chosen = (ver, size, cap, ec_len, n_blocks)
            break
    if chosen is None:
        raise ValueError("Texto demasiado largo para el codificador QR local.")

    ver, size, cap, ec_len, n_blocks = chosen
    bits: list[int] = []

    def push_bits(val: int, length: int) -> None:
        for b in range(length - 1, -1, -1):
            bits.append((val >> b) & 1)

    push_bits(0b0100, 4)  # Byte mode
    push_bits(n_bytes, _bit_len_count(ver))
    for byte in raw:
        push_bits(byte, 8)

    # Terminator hasta 4 bits
    max_bits = cap * 8
    term = min(4, max_bits - len(bits))
    push_bits(0, term)

    # Pad a byte boundary
    while len(bits) % 8 != 0:
        bits.append(0)

    cws: list[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for b in range(8):
            val = (val << 1) | bits[i + b]
        cws.append(val)

    pad_toggle = 0
    while len(cws) < cap:
        cws.append(0xEC if pad_toggle % 2 == 0 else 0x11)
        pad_toggle += 1

    # Dividir en bloques y calcular ECC
    base_sz = cap // n_blocks
    extra = cap % n_blocks
    data_blocks: list[list[int]] = []
    ecc_blocks: list[list[int]] = []
    idx = 0
    for b in range(n_blocks):
        sz = base_sz + (1 if b >= n_blocks - extra else 0)
        blk = cws[idx : idx + sz]
        idx += sz
        data_blocks.append(blk)
        ecc_blocks.append(_rs_encode(blk, ec_len))

    stream: list[int] = []
    max_d = max(len(x) for x in data_blocks)
    for i in range(max_d):
        for blk in data_blocks:
            if i < len(blk):
                stream.append(blk[i])
    for i in range(ec_len):
        for blk in ecc_blocks:
            stream.append(blk[i])

    all_bits: list[int] = []
    for cw in stream:
        for b in range(7, -1, -1):
            all_bits.append((cw >> b) & 1)
    # Remainder bits para versiones 2..6
    rem = {1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 0}[ver]
    all_bits.extend([0] * rem)
    return ver, size, all_bits


def _place_finder(grid: list[list[int | None]], reserved: list[list[bool]], r0: int, c0: int) -> None:
    size = len(grid)
    for dr in range(-1, 8):
        for dc in range(-1, 8):
            r, c = r0 + dr, c0 + dc
            if 0 <= r < size and 0 <= c < size:
                if 0 <= dr <= 6 and 0 <= dc <= 6:
                    on_border = (dr in (0, 6)) or (dc in (0, 6))
                    in_center = (2 <= dr <= 4) and (2 <= dc <= 4)
                    val = 1 if (on_border or in_center) else 0
                else:
                    val = 0
                grid[r][c] = val
                reserved[r][c] = True


def _place_alignment(grid: list[list[int | None]], reserved: list[list[bool]], rc: int, cc: int) -> None:
    for dr in range(-2, 3):
        for dc in range(-2, 3):
            r, c = rc + dr, cc + dc
            val = 1 if (abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)) else 0
            grid[r][c] = val
            reserved[r][c] = True


def _reserve_format_areas(size: int, reserved: list[list[bool]]) -> None:
    for i in range(9):
        if i < size:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
        reserved[size - 1 - i][8] = True
    reserved[size - 8][8] = True


def _apply_format_info(grid: list[list[int | None]], size: int, mask: int) -> None:
    # ECC nivel L = 01; mask = 3 bits (0..7)
    data_bits = (0b01 << 3) | (mask & 0x7)
    rem = data_bits << 10
    poly = 0x537
    for bit in range(14, 9, -1):
        if (rem >> bit) & 1:
            rem ^= poly << (bit - 10)
    fmt = ((data_bits << 10) | rem) ^ 0x5412
    bits = [(fmt >> i) & 1 for i in range(14, -1, -1)]

    # Coordenadas estándar de los 15 bits de formato (ISO/IEC 18004)
    coords_a = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    coords_b = [
        (size - 1, 8), (size - 2, 8), (size - 3, 8), (size - 4, 8),
        (size - 5, 8), (size - 6, 8), (size - 7, 8),
        (8, size - 8), (8, size - 7), (8, size - 6), (8, size - 5),
        (8, size - 4), (8, size - 3), (8, size - 2), (8, size - 1),
    ]
    for idx, b in enumerate(bits):
        ra, ca = coords_a[idx]
        rb, cb = coords_b[idx]
        grid[ra][ca] = b
        grid[rb][cb] = b


def _mask_fn(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _penalty_score(grid: list[list[int]]) -> int:
    size = len(grid)
    score = 0
    # Regla 1: corridas consecutivas >= 5
    for r in range(size):
        run = 1
        for c in range(1, size):
            if grid[r][c] == grid[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for c in range(size):
        run = 1
        for r in range(1, size):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)

    # Regla 2: bloques 2x2 iguales
    for r in range(size - 1):
        for c in range(size - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    return score


def generar_matriz_qr(texto: str) -> list[list[int]]:
    """Construye la matriz cuadrada de 0s y 1s para `texto`."""
    ver, size, data_bits = _build_codewords(texto)
    base_grid: list[list[int | None]] = [[None] * size for _ in range(size)]
    reserved: list[list[bool]] = [[False] * size for _ in range(size)]

    _place_finder(base_grid, reserved, 0, 0)
    _place_finder(base_grid, reserved, 0, size - 7)
    _place_finder(base_grid, reserved, size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        val = 1 if i % 2 == 0 else 0
        if not reserved[6][i]:
            base_grid[6][i] = val
            reserved[6][i] = True
        if not reserved[i][6]:
            base_grid[i][6] = val
            reserved[i][6] = True

    # Alignment patterns
    centers = _ALIGNMENT_CENTERS.get(ver, [])
    for rc in centers:
        for cc in centers:
            if not reserved[rc][cc]:
                _place_alignment(base_grid, reserved, rc, cc)

    _reserve_format_areas(size, reserved)

    # Llenar bits de datos en zig-zag de derecha a izquierda
    bit_idx = 0
    n_bits = len(data_bits)
    col = size - 1
    going_up = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if going_up else range(size)
        for r in rows:
            for c_off in (0, -1):
                c = col + c_off
                if not reserved[r][c]:
                    base_grid[r][c] = data_bits[bit_idx] if bit_idx < n_bits else 0
                    bit_idx += 1
        col -= 2
        going_up = not going_up

    # Elegir la mejor máscara (0..7)
    best_grid: list[list[int]] | None = None
    best_pen = 10**12
    for mask in range(8):
        cand = [[(base_grid[r][c] or 0) for c in range(size)] for r in range(size)]
        for r in range(size):
            for c in range(size):
                if not reserved[r][c] and _mask_fn(mask, r, c):
                    cand[r][c] ^= 1
        _apply_format_info(cand, size, mask)
        pen = _penalty_score(cand)
        if pen < best_pen:
            best_pen = pen
            best_grid = cand

    return best_grid or [[0] * size for _ in range(size)]


def dibujar_qr_en_canvas(canvas: tk.Canvas, texto: str, tam_px: int = 188, margen: int = 10) -> None:
    """Dibuja el código QR con zona silenciosa blanca en un tk.Canvas."""
    canvas.delete("all")
    canvas.configure(width=tam_px, height=tam_px, bg="#ffffff", highlightthickness=0)
    if not texto:
        return
    try:
        matrix = generar_matriz_qr(texto)
    except Exception as exc:
        canvas.create_text(tam_px // 2, tam_px // 2, text=f"QR no disp.\n{exc}", fill="#111111", font=("Sans", 8))
        return

    n = len(matrix)
    usable = max(20, tam_px - 2 * margen)
    mod_sz = usable / n
    offset = (tam_px - mod_sz * n) / 2.0

    canvas.create_rectangle(0, 0, tam_px, tam_px, fill="#ffffff", outline="")
    for r in range(n):
        for c in range(n):
            if matrix[r][c] == 1:
                x0 = offset + c * mod_sz
                y0 = offset + r * mod_sz
                x1 = x0 + mod_sz + 0.35
                y1 = y0 + mod_sz + 0.35
                canvas.create_rectangle(x0, y0, x1, y1, fill="#000000", outline="")
