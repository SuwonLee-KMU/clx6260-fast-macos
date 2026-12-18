"""Optional shared-resource encoding for large A4 color PostScript jobs."""

import os
from pathlib import Path
import re
import subprocess as sp

BIN = Path("/opt/homebrew/bin")
MIN_SIZE = 4_000_000
MAX_SIZE = 96_000_000
DEVICE_SETUP = b"false pdfSetup\n595 842 pdfSetupPaper\n%%EndSetup\n"


def run(tool, *args, timeout=10):
    result = sp.run(
        [str(BIN / tool), *args],
        check=True,
        capture_output=True,
        timeout=timeout,
        env={**os.environ, "LC_ALL": "C"},
    )
    if result.stderr.strip():
        raise ValueError("PDF converter issued a warning")
    return result.stdout


def supported(src, pages):
    info = run("pdfinfo", "-box", "-f", "1", "-l", str(pages), str(src))
    if not all(
        re.search(pattern, info, re.M)
        for pattern in (
            rb"^Form:\s+none$",
            rb"^Encrypted:\s+no$",
            rb"^Pages:\s+" + str(pages).encode() + rb"$",
        )
    ):
        return False
    rotations = re.findall(rb"^Page +\d+ rot: +(-?\d+)$", info, re.M)
    boxes = re.findall(rb"^Page +\d+ (?:Crop|Media)Box: +(.+)$", info, re.M)
    if rotations != [b"0"] * pages or len(boxes) != 2 * pages:
        return False
    for box in boxes:
        x, y, w, h = map(float, box.split())
        if x or y or abs(w - 595.28) > 0.5 or abs(h - 841.89) > 0.5:
            return False
    fonts = run("pdffonts", str(src)).splitlines()[2:]
    return all(
        re.search(rb"\s+yes\s+(?:yes|no)\s+(?:yes|no)\s+\d+\s+\d+\s*$", row)
        for row in fonts
    )


def schedule_fonts(resources, body):
    """Move independent embedded fonts before first use, outside page saves."""
    marker = b"%%BeginResource: font "
    preface, *blocks = resources.split(marker)
    if len(blocks) < 2 or not preface.endswith(b"xpdf begin\n"):
        return resources, body
    pages = re.split(rb"(?m)(?=^%%Page: )", body)
    if pages[0] or len(pages) < 3:
        return resources, body
    pages = pages[1:]
    first = {}
    for idx, page in enumerate(pages):
        for key in re.findall(rb"/F\d+_\d+\b", page):
            first.setdefault(key, idx)
    chunks = [[] for _ in pages]
    seen = set()
    names = set()
    for block in blocks:
        if block.count(b"%%EndResource\n") != 1:
            return resources, body
        base = block.split(b"\n", 1)[0]
        entry = block.split(b"%%EndResource\n")[1]
        reg = re.fullmatch(
            rb"(/F\d+_\d+) /([^\s]+) (?:[01] pdfMakeFont16L3|1 1\n\[[^\]]*\]\npdfMakeFont)\n?",
            entry,
        )
        if not reg or reg[2] != base or base in names or reg[1] in seen:
            return resources, body
        seen.add(reg[1])
        names.add(base)
        # Keep unknown indirect references in the prologue.
        chunks[first.get(reg[1], 0)].append(marker + block.rstrip(b"\n") + b"\n")
    if not first.keys() <= seen or not any(chunks[1:]):
        return resources, body
    return preface, b"".join(
        b"".join(group) + page for group, page in zip(chunks, pages)
    )


def combine(native, converted, pages):
    # Keep the verified native tray and simplex setup. Share embedded fonts.
    # Retain the original cover only if Poppler rasterized that page.
    start = b"\n%%Page: 2 2\n"
    end = b"\n%%Trailer\n"
    if (
        native.count(start) != 1
        or native.count(b"\n%%Page: 1 1\n") != 1
        or native.count(end) != 1
        or not native.startswith(b"%!PS-Adobe-3.0\n")
        or not native.endswith(b"%%EOF\n\x04")
    ):
        raise ValueError("Unexpected Quartz layout")
    prefix, remainder = native.split(start, 1)
    if not prefix.endswith(b"\nep\nend") or prefix.count(b"\n%%Page: ") != 1:
        raise ValueError("Unexpected cover")
    trailer = remainder.rsplit(end, 1)[1]
    if (
        not converted.startswith(b"%!PS-Adobe-3.0\n%%Creator: poppler pdftops ")
        or not converted.endswith(b"%%EOF\n")
        or b"\x04" in converted
        or converted.count(DEVICE_SETUP) != 1
        or converted.count(b"\n%%BeginProlog\n") != 1
        or converted.index(b"\n%%BeginProlog\n") > converted.index(DEVICE_SETUP)
        or converted.count(b"\n%%Trailer\nend\n") != 1
    ):
        raise ValueError("Unexpected Poppler layout")
    resources, body = converted.split(DEVICE_SETUP)
    resources = resources.split(b"\n%%BeginProlog\n")[1]
    resources = resources.replace(b"%%EndProlog\n%%BeginSetup\n", b"")
    body = body.split(b"%%Trailer\nend\n")[0]
    markers = re.findall(rb"^%%Page: (\d+) (\d+)$", body, re.M)
    if (
        len(markers) != pages
        or body.count(b"\nshowpage\n%%PageTrailer\npdfEndPage\n") != pages
        or any(int(a) != i or int(b) != i for i, (a, b) in enumerate(markers, 1))
        or body.count(b"%%PageOrientation: Portrait\n") != pages
    ):
        raise ValueError("Unexpected page count or orientation")
    raster = b"%%EndPageSetup\ngsave\n["
    cover, rest = body.split(start, 1)
    if raster in rest:
        raise ValueError("Whole-page rasterization")
    if raster in cover:
        body = start[1:] + rest
    else:
        prefix = prefix.split(b"\n%%Page: 1 1\n", 1)[0]
    resources, body = schedule_fonts(resources, body)
    return b"".join((prefix, b"\n", resources, body, b"end", end, trailer))


def choose(src, native, pages, opts):
    copies, sides, paper, _mp, gray = opts
    size = native.stat().st_size
    if (
        copies != 1
        or sides != "one-sided"
        or paper != "A4"
        or gray
        or not 3 <= pages <= 100
        or not MIN_SIZE <= size <= MAX_SIZE
    ):
        return native
    candidate = native.with_name("shared.ps")
    try:
        if not supported(src, pages):
            return native
        # Bounded read: if compression cannot pay off, keep the original job.
        with native.open("rb") as stream:
            first = stream.read(2_000_000).find(b"\n%%Page: 2 2\n")
        if first < 0:
            return native
        run(
            "pdftops",
            "-level3",
            "-paper",
            "A4",
            "-noshrink",
            "-nocenter",
            "-r",
            "600",
            "-processcolorformat",
            "RGB8",
            str(src),
            str(candidate),
            timeout=20,
        )
        if candidate.stat().st_size > size * 0.75:
            return native
        data = combine(native.read_bytes(), candidate.read_bytes(), pages)
        if len(data) > size * 0.75:
            return native
        candidate.write_bytes(data)
        return candidate
    except (OSError, sp.SubprocessError, ValueError):
        # No job was sent. Use the already generated, known-good native file.
        return native
