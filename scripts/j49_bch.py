# SPDX-License-Identifier: GPL-3.0-only
# Ported and modified 2026-12-10 from unfr0zen's j49/nand.rs.
# See third_party/unfr0zen/NOTICE.md and LICENSE for source and warranty notices.
"""OMAP3 j49 BCH4 correction. No device or filesystem access."""

from functools import lru_cache

SECTOR = 512
PAGE = 2048
OOB = 64
PAGE_RAW = PAGE + OOB
ECC_OFFSET = 36
ECC_BYTES = 7
PARITY_BITS = 52
PARITY_MASK = (1 << PARITY_BITS) - 1
CODE_BITS = SECTOR * 8 + PARITY_BITS
FIELD = 8191


@lru_cache(maxsize=1)
def field():
    """GF(2^13), primitive polynomial x^13+x^4+x^3+x+1."""
    exp, log = [0] * (FIELD * 2), [0] * (FIELD + 1)
    x = 1
    for i in range(FIELD):
        exp[i] = exp[i + FIELD] = x
        log[x] = i
        x <<= 1
        if x & 0x2000:
            x ^= 0x201B
    generator, done = [1], set()
    for root in (1, 3, 5, 7):
        if root in done:
            continue
        minimal, j = [1], root
        while j not in done:
            done.add(j)
            minimal.insert(0, 0)
            for k in range(len(minimal) - 1):
                if minimal[k + 1]:
                    minimal[k] ^= exp[log[minimal[k + 1]] + j]
            j = j * 2 % FIELD
        product = [0] * (len(generator) + len(minimal) - 1)
        for a, ga in enumerate(generator):
            for b, mb in enumerate(minimal):
                product[a + b] ^= ga & (mb & 1)
        generator = product
    polynomial = sum(c << i for i, c in enumerate(generator[:PARITY_BITS]))
    table = []
    for byte in range(256):
        remainder = 0
        for bit in range(7, -1, -1):
            feedback = (remainder >> 51 & 1) != (byte >> bit & 1)
            remainder = remainder << 1 & PARITY_MASK
            if feedback:
                remainder ^= polynomial
        table.append(remainder)
    return exp, log, table


def parity(data):
    if len(data) != SECTOR:
        raise ValueError("BCH requires a complete 512-byte sector")
    table = field()[2]
    remainder = 0
    for byte in data:
        remainder = ((remainder << 8) & PARITY_MASK) ^ table[(remainder >> 44) ^ byte]
    return remainder


def locator(remainder):
    exp, log, _ = field()

    def mul(a, b):
        return exp[log[a] + log[b]] if a and b else 0

    syndromes = [0] * 9
    for j in (1, 3, 5, 7):
        for k in range(PARITY_BITS):
            if remainder >> k & 1:
                syndromes[j] ^= exp[j * k % FIELD]
    for j in (2, 4, 6, 8):
        syndromes[j] = mul(syndromes[j // 2], syndromes[j // 2])
    current, previous = [1] + [0] * 8, [1] + [0] * 8
    length, shift, last = 0, 1, 1
    for n in range(8):
        discrepancy = syndromes[n + 1]
        for i in range(1, length + 1):
            discrepancy ^= mul(current[i], syndromes[n + 1 - i])
        if not discrepancy:
            shift += 1
            continue
        scale = exp[(log[discrepancy] + FIELD - log[last]) % FIELD]
        saved = current.copy()
        for i in range(9 - shift):
            current[i + shift] ^= mul(scale, previous[i])
        if 2 * length <= n:
            length, previous, last, shift = n + 1 - length, saved, discrepancy, 1
        else:
            shift += 1
    return current[:length + 1]


def correct_sector(data, stored):
    """Return (corrected data, data bit positions, ECC bit count), or None.

    Data positions are MSB-first, 0..4095. Stored parity's high nibble is unused.
    Corrections are rechecked against the corrected code, unlike a bare locator.
    An all-FF code is erased; more than four stuck data bits fails closed.
    """
    if len(data) != SECTOR or len(stored) != ECC_BYTES:
        raise ValueError("Expected 512 data bytes and 7 ECC bytes")
    if stored == b"\xff" * ECC_BYTES:
        if data == b"\xff" * SECTOR:
            return bytes(data), [], 0
        flips = [i * 8 + b for i, byte in enumerate(data)
                 for b in range(8) if not byte & (0x80 >> b)]
        return (b"\xff" * SECTOR, flips, 0) if len(flips) <= 4 else None
    code = int.from_bytes(stored, "big") & PARITY_MASK
    remainder = parity(data) ^ code
    if not remainder:
        return bytes(data), [], 0
    polynomial = locator(remainder)
    count = len(polynomial) - 1
    if not 1 <= count <= 4 or not polynomial[-1]:
        return None
    exp, log, _ = field()
    terms = [(i, log[c]) for i, c in enumerate(polynomial) if c]
    fixed, positions, ecc_bits = bytearray(data), [], 0
    for error in range(CODE_BITS):
        power = (FIELD - error % FIELD) % FIELD
        value = 0
        for i, c in terms:
            value ^= exp[(c + power * i) % FIELD]
        if value:
            continue
        if error >= PARITY_BITS:
            bit = CODE_BITS - 1 - error
            fixed[bit // 8] ^= 0x80 >> (bit % 8)
            positions.append(bit)
        else:
            code ^= 1 << error
            ecc_bits += 1
    if len(positions) + ecc_bits != count or parity(fixed) != code:
        return None
    return bytes(fixed), positions, ecc_bits
