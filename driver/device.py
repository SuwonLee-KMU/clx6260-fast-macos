"""Read only the installed printer identity. No device information ships in source."""

import json
from pathlib import Path
import re
import subprocess as sp
from uuid import UUID


def validate_uri(uri):
    if not isinstance(uri, str) or not re.fullmatch(
        r"ipps?://[a-zA-Z0-9][a-zA-Z0-9.\-]{0,252}(?::[0-9]{1,5})?/[a-zA-Z0-9_./-]+",
        uri,
    ):
        raise ValueError(
            "Use an IPP URI with a hostname or IPv4 address and a printer path"
        )
    from urllib.parse import urlsplit

    if urlsplit(uri).port == 0:
        raise ValueError("Invalid IPP port")
    return uri


def identify(uri):
    result = sp.run(
        [
            "/usr/bin/ipptool",
            "-T",
            "6",
            "-tv",
            validate_uri(uri),
            "/usr/share/cups/ipptool/get-printer-attributes.test",
        ],
        check=True,
        timeout=15,
        capture_output=True,
    )
    text = result.stdout.decode(errors="replace")
    match = re.search(
        r"(?im)^\s*printer-uuid \(uri\) = urn:uuid:([a-f0-9-]+)\s*$", text
    )
    if (
        not match
        or "[PASS]" not in text
        or not re.search(
            r"(?im)^\s*printer-make-and-model \([^)]+\) = Samsung CLX-6260 Series\s*$",
            text,
        )
        or "application/postscript" not in text
        or "printer-is-accepting-jobs (boolean) = true" not in text
    ):
        raise ValueError(
            "Expected an available Samsung CLX-6260 Series PostScript printer"
        )
    return {"uri": uri, "uuid": UUID(match[1]).urn}


def load(path: Path):
    cfg = json.loads(path.read_text())
    return validate_uri(cfg["uri"]), UUID(cfg["uuid"]).urn
