"""Seeded binary DFA and dependency-free PNG renderer for vision-diagram."""

import argparse
import hashlib
import math
import random
import struct
import zlib
from pathlib import Path

WIDTH, HEIGHT = 1100, 850
INK, PAPER = b"\x16\x29\x42", b"\xfa\xfc\xff"
BLUE, TEAL = b"\x24\x56\xb6", b"\x00\x74\x68"
WHITE = b"\xff\xff\xff"

# Each string is a polyline in a 4 by 6 character cell.
GLYPHS = {
    "A": "0602204246 0343", "B": "06003041423303 3344453606",
    "C": "4030100105163646", "D": "06003041453606", "E": "40000646 0333",
    "F": "400006 0333",
    "H": "0006 4046 0343", "K": "0006 400346",
    "P": "06003041423303", "X": "0046 4006",
    "0": "103041453616050110", "1": "012026 0646",
    "2": "01103041420646", "3": "003041423313 3344453606",
    "4": "3036 300444", "5": "4000033344453606",
    "6": "40100105163645443303", "7": "004016",
    "8": "103041423313020110 1304051636454433", "9": "4333130201103041453606",
}


def machine(seed):
    rng = random.Random(seed)
    names = rng.sample(list("ABCDEFHKPX"), 6)
    # A spanning cycle keeps every state reachable. The two interior
    # arrows join opposite vertices, leaving room for two exterior loops.
    a = rng.randrange(3)
    across = {a, a + 3}
    loops = set(rng.sample(sorted(set(range(6)) - across), 2))
    transitions = {}
    for i, name in enumerate(names):
        other = i + 3 if i in across else i if i in loops else i - 1
        targets = [names[(i + 1) % 6], names[other % 6]]
        rng.shuffle(targets)
        transitions[name] = dict(zip("01", targets))
    return {"states": names, "initial": names[rng.choice(sorted(set(range(6)) - loops))],
            "accepting": rng.sample(names, rng.choice([2, 3])), "transitions": transitions}


def receipt(seed, layout):
    key = f"vision-v1/{seed}/{layout}".encode()
    return f"{int.from_bytes(hashlib.sha256(key).digest()[:4], 'big') % 1000000:06d}"


class Canvas:
    def __init__(self):
        self.data = bytearray(PAPER * WIDTH * HEIGHT)

    def disk(self, center, radius, color):
        x, y = round(center.real), round(center.imag)
        for dy in range(-radius, radius + 1):
            half = math.isqrt(radius**2 - dy**2)
            offset = 3 * ((y + dy) * WIDTH + x - half)
            self.data[offset:offset + 6 * half + 3] = color * (2 * half + 1)

    def line(self, start, end, color, pen=2):
        steps = max(1, math.ceil(abs(end - start)))
        for i in range(steps + 1):
            self.disk(start + (end - start) * i / steps, pen, color)

    def text(self, center, char, scale, color, pen=2):
        for stroke in GLYPHS[char].split():
            points = [center + complex(int(x)-2, int(y)-3) * scale
                      for x, y in zip(stroke[::2], stroke[1::2])]
            for p, q in zip(points, points[1:]):
                self.line(p, q, color, pen)

    def arrow(self, path, symbol=None):
        color = {None: INK, "0": BLUE, "1": TEAL}[symbol]
        for p, q in zip(path, path[1:]):
            self.line(p, q, color)
        tip = path[-1]
        direction = (tip - path[-2]) / abs(tip - path[-2])
        for i in range(21):
            self.line(tip - direction * (i + .53j*i), tip - direction * (i - .53j*i), color, 1)
        if symbol is not None:
            center = path[len(path)//2]
            self.disk(center, 22, PAPER)
            self.disk(center, 18, color)
            self.text(center, symbol, 3, WHITE, 1)

    def png(self):
        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data
                    + struct.pack(">I", zlib.crc32(tag + data)))
        header = struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0)
        rows = b"".join(b"\0" + self.data[i:i+WIDTH*3]
                        for i in range(0, len(self.data), WIDTH*3))
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def render(seed, layout=0):
    graph = machine(seed)
    canvas = Canvas()
    center = 550 + 440j
    positions = {}
    for i, name in enumerate(graph["states"]):
        angle = ((i + layout) % 6) * math.pi / 3
        positions[name] = center + complex(370 * math.cos(angle), 274 * math.sin(angle))
    for i, digit in enumerate(receipt(seed, layout)):
        canvas.text(complex(44 + 30 * i, 44), digit, 4, INK)
    for name, pos in positions.items():
        outward = (pos - center) / abs(pos - center)
        if name == graph["initial"]:
            canvas.arrow([pos + outward * 147, pos + outward * 58])
        for bit, target in graph["transitions"][name].items():
            dest = positions[target]
            if dest == pos:
                # Circle around a point outside the state, trimmed at the rim.
                path = [pos + outward * (86 + 52 * complex(math.cos(t), math.sin(t)))
                        for t in (-2.4 + i * .048 for i in range(101))]
            else:
                unit = (dest - pos) / abs(dest - pos)
                paired = name in graph["transitions"][target].values()
                # Leave more separation between adjacent arrows at each rim
                # while keeping paired labels apart at the midpoint.
                shift = 17j * unit if paired else 0j
                trim = 56 if paired else 58
                path = [pos + shift + trim * unit, (pos + dest)/2 + shift * 1.7,
                        dest + shift - trim * unit]
            canvas.arrow(path, bit)
        canvas.disk(pos, 56, INK)
        canvas.disk(pos, 52, WHITE)
        if name in graph["accepting"]:
            canvas.disk(pos, 46, INK)
            canvas.disk(pos, 42, WHITE)
        canvas.text(pos, name, 6, INK, 3)
    return canvas.png()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Render a vision-diagram input")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--layout", type=int, choices=range(6), default=0)
    parser.add_argument("--out", type=Path, default=Path("diagram.png"))
    args = parser.parse_args()
    args.out.write_bytes(render(args.seed, args.layout))
