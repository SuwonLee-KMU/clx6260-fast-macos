#!/usr/bin/python3 -B
"""Process one local ippeveprinter job. The printer UUID is pinned during local setup."""

import json
import threading
import qpdl
import os
import re
import signal
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path
from replay import wrap
from compact import choose

BASE = Path(__file__).resolve().parent
URI = None
UUID = None
PAPER = {
    "A4": (21000, 29700),
    "Letter": (21590, 27940),
    "Legal": (21590, 35560),
    "B5": (18200, 25700),
    "A5": (14800, 21000),
}
DUPLEX = {
    "one-sided": "None",
    "two-sided-long-edge": "DuplexNoTumble",
    "two-sided-short-edge": "DuplexTumble",
}
LIMIT = 14_000_000
cancelled = False


def stop(*args):
    global cancelled
    cancelled = True


def note(text):
    print(text, file=sys.stderr, flush=True)


def settings(env):
    if env.get("CONTENT_TYPE") != "application/pdf":
        raise ValueError("PDF input required")
    copies = int(env.get("IPP_COPIES", "1"))
    if not 1 <= copies <= 999:
        raise ValueError("Invalid copy count")
    sides = env.get("IPP_SIDES", "two-sided-long-edge")
    if sides not in DUPLEX:
        raise ValueError("Unknown binding")
    col = env.get("IPP_MEDIA_COL", "")
    match = re.search(r"media-source=([^ }]+)", col)
    source = match[1] if match else "tray-1"
    if source not in ("tray-1", "by-pass-tray", "multi-purpose", "main", "auto"):
        raise ValueError("Unknown tray")
    mp = source in ("by-pass-tray", "multi-purpose")
    size = "A4"
    if "x-dimension=" in col:
        x, y = [int(re.search(k + r"-dimension=(\d+)", col)[1]) for k in ("x", "y")]
        size = next(
            (k for k, (w, h) in PAPER.items() if abs(x - w) < 80 and abs(y - h) < 80),
            None,
        )
    elif env.get("IPP_MEDIA"):
        m = env["IPP_MEDIA"].lower()
        size = next((k for k in PAPER if k.lower() in m), None)
    if not size or (size in ("A5", "B5") and sides != "one-sided"):
        raise ValueError("Unsupported media or binding")
    if mp and sides != "one-sided":
        raise ValueError("Use one-sided for the reused paper tray")
    return copies, sides, size, mp, env.get("IPP_PRINT_COLOR_MODE") == "monochrome"


def prepare(src, folder, options, *, allow_qpdl=False):
    copies, sides, size, mp, gray = options
    duplex = DUPLEX[sides]
    slot = "MultiPurpose" if mp else "Tray1"
    args = [
        "/usr/sbin/cupsfilter",
        "-e",
        "-p",
        str(BASE / "renderer.ppd"),
        "-m",
        "printer/CLXFast-Render",
        "-n",
        "1",
        "-i",
        "application/pdf",
    ]
    for opt in (
        "media=" + size,
        "sides=" + sides,
        "Duplex=" + duplex,
        "InputSlot=" + slot,
        "ColorModel=" + ("Gray" if gray else "RGB"),
        "Collate=True",
    ):
        args += ["-o", opt]
    single = folder / "set.ps"
    with single.open("wb") as f:
        sp.run([*args, str(src)], stdout=f, stderr=sp.DEVNULL, check=True, timeout=600)
    with single.open("rb") as f:
        head = f.read(160000)
        f.seek(max(0, single.stat().st_size - 2048))
        tail = f.read()
    count = re.search(rb"\n%%Trailer\n%%Pages: (\d+)\n", tail)
    if not (
        head.startswith(b"%!PS-Adobe")
        and b"%RBINumCopies: 1\n" in head
        and ("%%BeginFeature: *Duplex " + duplex + "\n").encode() in head
        and ("%%BeginFeature: *InputSlot " + slot + "\n").encode() in head
        and count
        and int(count[1]) > 0
    ):
        raise ValueError("Unrecognized macOS PostScript output")
    pages = int(count[1])
    if allow_qpdl and qpdl.eligible(src, options, pages, single.stat().st_size):
        return single, pages, "qpdl-candidate"
    if copies == 1:
        job = choose(src, single, pages, options)
        return job, pages, "single" if job == single else "shared"
    if sides != "one-sided" and pages % 2:
        # Finish the last sheet before replaying the next set.
        pages += 1
        with single.open("r+b") as f:
            f.seek(-len(tail) + count.start(), 2)
            f.write(
                f"\n%%Page: blank {pages}\nshowpage\n%%Trailer\n%%Pages: {pages}\n".encode()
            )
            f.write(tail[count.end() :])
            f.truncate()
    job = folder / "job.ps"
    if single.stat().st_size <= LIMIT and copies <= 255:
        job.write_bytes(wrap(single.read_bytes(), copies))
        return job, pages, "replay"
    # The printer's reusable stream has limited RAM. For larger documents
    # use a single spool job with independent graphics state for each set.
    with job.open("wb") as f, single.open("rb") as part:
        f.write(b"%!PS-Adobe-3.0\n%%EndComments\n")
        for _ in range(copies):
            if cancelled:
                raise InterruptedError()
            f.write(b"/CLXFastBegin save def\n")
            part.seek(0)
            while chunk := part.read(262144):
                f.write(chunk.replace(b"\x04", b""))
            f.write(b"\nCLXFastBegin restore\n")
        f.write(b"%%EOF\n")
    return job, pages, "stream"


def command(test, attrs=None, file=None, timeout=12, chunked=False):
    cmd = ["/usr/bin/ipptool", "-T", str(timeout), "-tv", "-C" if chunked else "-L"]
    for k, v in (attrs or {}).items():
        cmd += ["-d", f"{k}={v}"]
    if file is not None:
        cmd += ["-f", str(file)]
    return cmd + [URI, str(BASE / test)]


def ipp(test, attrs=None, file=None, timeout=12):
    r = sp.run(
        command(test, attrs, file, timeout),
        stdout=sp.PIPE,
        stderr=sp.DEVNULL,
        timeout=timeout + 600 if file else timeout + 5,
    )
    if r.returncode or b"[PASS]" not in r.stdout:
        raise RuntimeError("IPP request failed")
    return r.stdout.decode(errors="replace")


def stream_qpdl(attrs, first, chunks, log):
    # Do not submit a second job on any error once the first IPP request starts.
    cmd = command("qpdl.test", attrs, "/dev/stdin", 180, chunked=True)
    with (
        tempfile.TemporaryFile() as result,
        sp.Popen(cmd, stdin=sp.PIPE, stdout=result, stderr=sp.DEVNULL) as sender,
    ):
        timer = threading.Timer(780, sender.kill)
        timer.start()
        try:
            total = sender.stdin.write(qpdl.HEADER + first)
            for chunk in chunks:
                if cancelled:
                    raise InterruptedError()
                total += sender.stdin.write(chunk)
            sender.stdin.close()
            log("sent", bytes=total)
            rc = sender.wait(timeout=190)
        finally:
            timer.cancel()
            if sender.poll() is None:
                sender.kill()
        result.seek(0)
        response = result.read()
    if rc or b"[PASS]" not in response:
        raise RuntimeError("QPDL request failed")
    return response.decode(errors="replace")


def try_qpdl(src, pages, options, attrs, log):
    started = False
    try:
        ipp("qpdl-validate.test", attrs)
        with qpdl.render(src, options[3], pages) as chunks:
            first = next(chunks)
            if cancelled:
                raise InterruptedError()
            started = True
            log("sending", mode="qpdl", bytes=None)
            return stream_qpdl(attrs, first, chunks, log)
    except (OSError, sp.SubprocessError, ValueError, RuntimeError, StopIteration):
        if started or cancelled:
            raise
        return None


def send(job, options, log, *, raster_src=None, pages=None):
    copies, sides, size, mp, gray = options
    w, h = PAPER[size]
    target = ipp("/usr/share/cups/ipptool/get-printer-attributes.test")
    if (
        UUID not in target.lower()
        or "Samsung CLX-6260 Series" not in target
        or "printer-is-accepting-jobs (boolean) = true" not in target
    ):
        raise RuntimeError("CLXFast printer unavailable")
    if cancelled:
        raise InterruptedError()
    attrs = dict(
        width=w,
        height=h,
        tray="multi-purpose" if mp else "tray-1",
        sides=sides,
        color="monochrome" if gray else "color",
    )
    result = None
    if raster_src is not None and "application/vnd.samsung-SPL" in target:
        result = try_qpdl(raster_src, pages, options, attrs, log)
    if result is None:
        if raster_src is not None:
            fallback = choose(raster_src, job, pages, options)
            log(
                "prepared",
                mode="single" if fallback == job else "shared",
                bytes=fallback.stat().st_size,
            )
            job = fallback
        if cancelled:
            raise InterruptedError()
        log("sending")
        result = ipp("print.test", attrs, job, timeout=180)
    jid = re.search(r"job-id \(integer\) = (\d+)", result)[1]
    log("accepted", device_job=int(jid))
    failures = 0
    while True:
        if cancelled:
            ipp("cancel.test", dict(jid=jid))
            raise InterruptedError()
        try:
            st = ipp("status.test", dict(jid=jid))
        except (RuntimeError, sp.TimeoutExpired):
            failures += 1
            if failures >= 10:
                raise
            time.sleep(2)
            continue
        failures = 0
        state = re.search(r"job-state \(enum\) = ([a-z-]+)", st)[1]
        count = re.search(r"job-impressions-completed \(integer\) = (\d+)", st)
        if count:
            note("ATTR: job-impressions-completed=" + count[1])
        if state == "completed":
            if pages is not None and count and int(count[1]) != pages:
                raise RuntimeError("Unexpected number of impressions")
            log("completed", sides_done=int(count[1]) if count else None)
            return
        if state in ("aborted", "canceled"):
            raise RuntimeError("Job stopped at device")
        time.sleep(2)


def main():
    global URI, UUID
    os.umask(0o077)
    from device import load

    URI, UUID = load(BASE / "device.json")
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    src = Path(sys.argv[1]).resolve(strict=True)
    if src.parent != BASE / "spool":
        return 1
    record = {"start": int(time.time())}

    def log(status, **fields):
        record.update(status=status, updated=int(time.time()), **fields)
        tmp = BASE / "progress.tmp"
        tmp.write_text(json.dumps(record) + "\n")
        tmp.replace(BASE / "last-job.json")

    try:
        opts = settings(os.environ)
        copies, sides, paper, mp, gray = opts
        log(
            "converting",
            copies=copies,
            binding=sides,
            paper=paper,
            tray="mp" if mp else "tray1",
            gray=gray,
        )
        with tempfile.TemporaryDirectory(dir=BASE / "spool") as td:
            job, pages, mode = prepare(src, Path(td), opts, allow_qpdl=True)
            log("prepared", mode=mode, pages_per_set=pages, bytes=job.stat().st_size)
            note(f"ATTR: job-impressions={pages * copies}")
            send(
                job,
                opts,
                log,
                raster_src=src if mode == "qpdl-candidate" else None,
                pages=pages if mode == "qpdl-candidate" else None,
            )
        return 0
    except Exception as e:
        note("ERROR: CLXFast print failed. Check the device before resubmitting.")
        log("failed", reason=type(e).__name__, stage=record.get("status", "options"))
        return 1
    finally:
        src.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
