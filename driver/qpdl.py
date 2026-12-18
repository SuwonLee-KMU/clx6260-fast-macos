"""Single-copy A4 color path for Samsung's installed 600 dpi raster filter."""

import os
from pathlib import Path
import re
import subprocess as sp
import threading
from contextlib import contextmanager

from compact import supported

BASE = Path(__file__).resolve().parent
VENDOR = "CLX-6260-mac.ppd"
PPD = BASE / VENDOR
FILTER = "/Library/Printers/Samsung/UPD/Filters/rastertosec"
START = b"@PJL ENTER LANGUAGE=QPDL\r\n"
END = b"\x09\x1b%-12345X"
# Only these per-job settings are sent. Do not forward vendor defaults or identity.
SETTINGS = (
    b"HOLD=OFF",
    b"XIGNOREFF=OFF",
    b"ESCMSDOCTYPE=STANDARD",
    b"COLORMODE = COLOR",
    b"RESOLUTION = 600",
    b"BITSPERPIXEL = 2",
    b"PAPERTYPE = OFF",
    b"DUPLEX = OFF",
)
HEADER = (
    b"\x1b%-12345X" + b"".join(b"@PJL SET " + x + b"\r\n" for x in SETTINGS) + START
)
MAX_PAGE = 32 * 1024 * 1024


def eligible(src, opts, pages, size):
    copies, binding, paper, _, gray = opts
    if not (
        copies == 1
        and binding == "one-sided"
        and paper == "A4"
        and not gray
        and 3 <= pages <= 100
        and 4_000_000 <= size <= 96_000_000
        and size >= pages * 650_000
        and PPD.is_file()
        and os.access(FILTER, os.X_OK)
    ):
        return False
    try:
        return supported(src, pages)
    except (ValueError, OSError, sp.SubprocessError):
        return False


def page_header(mp):
    # Vendor PPD Upper = MP (3), Middle = Tray 1 (4). Do not rewrite the payload.
    return (
        bytes.fromhex("000600010209af0db4")
        + bytes([3 if mp else 4])
        + bytes.fromhex("0000000005020613")
    )


def split_pages(stream, mp, count):
    expected = page_header(mp)
    page_start = expected[:9]
    pending = bytearray()
    sent = 0
    while START not in pending:
        chunk = stream.read1(65536)
        if not chunk or len(pending) > 8192:
            raise ValueError("Missing vendor header")
        pending.extend(chunk)
    head, pending = pending.split(START, 1)
    lines = head.removeprefix(b"\x1b%-12345X").splitlines()
    if (
        len(head) > 8192
        or any(b"@PJL SET " + key not in lines for key in SETTINGS)
        or re.search(rb"@PJL SET (?:COPIES|QTY)\b", head)
    ):
        raise ValueError("Unexpected vendor settings")
    offset = len(expected)
    while True:
        boundary = pending.find(page_start, offset)
        if boundary < 0:
            if len(pending) > MAX_PAGE:
                raise ValueError("Page size limit")
            offset = max(len(expected), len(pending) - len(page_start) + 1)
            chunk = stream.read1(65536)
            if chunk:
                pending.extend(chunk)
                continue
            if not pending.endswith(END):
                raise ValueError("Truncated QPDL")
            boundary = len(pending) - len(END)
            last = True
        else:
            last = False
        if (
            not pending.startswith(expected)
            or boundary < len(expected) + 3
            or pending[boundary - 3 : boundary] != b"\x01\x00\x01"
            or (last and sent + 1 != count)
            or (not last and sent + 1 >= count)
        ):
            raise ValueError("Unexpected tray, page count or framing")
        yield bytes(pending[:boundary])
        sent += 1
        if last:
            break
        del pending[:boundary]
        offset = len(expected)


@contextmanager
def render(src, mp, count):
    cmd = [
        "/usr/sbin/cupsfilter",
        "-e",
        "-p",
        str(PPD),
        "-m",
        "printer/CLXFast-Offline",
        "-n",
        "1",
    ]
    for opt in (
        "media=A4",
        "Duplex=None",
        "sides=one-sided",
        "InputSlot=" + ("Upper" if mp else "Middle"),
        "Collate=True",
        "SECResolution=Normal",
        "ColorModel=RGBA",
    ):
        cmd += ["-o", opt]
    with sp.Popen(cmd + [str(src)], stdout=sp.PIPE, stderr=sp.DEVNULL) as proc:
        timer = threading.Timer(600, proc.kill)
        timer.start()

        def chunks():
            for page in split_pages(proc.stdout, mp, count):
                yield page
            if proc.wait(timeout=10):
                raise ValueError("Samsung conversion failed")
            yield END

        try:
            yield chunks()
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
