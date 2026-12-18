#!/usr/bin/python3 -B
"""Install a user-session IPP bridge and its own non-shared CUPS queue."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import socket
import subprocess as sp
import sys
import time

from driver.device import identify, load, validate_uri

SRC = Path(__file__).resolve().parent / "driver"

HOME = Path.home()
DEST = HOME / ".local/lib/clx6260-fast"
QUEUE = "CLX6260_Fast"
PORT = 49628
LOCAL = f"ipp://localhost:{PORT}/ipp/print"
LABEL = "local.clx6260.fast"
DOMAIN = f"gui/{os.getuid()}"
PLIST = HOME / "Library/LaunchAgents" / (LABEL + ".plist")
VENDOR_SHA = "23c6bca9b4040759f33ee993e91c25111018b34edd885d5aba937dff6379ec78"
FILES = (
    "bridge.py",
    "qpdl.py",
    "replay.py",
    "compact.py",
    "device.py",
    "CLXFast.ppd",
    "renderer.ppd",
    "print.test",
    "status.test",
    "cancel.test",
    "qpdl.test",
    "qpdl-validate.test",
)


def run(*args):
    sp.run(args, check=True)


def vendor_data(path):
    data = path.read_bytes()
    if data.startswith(b"\x1f\x8b"):
        data = gzip.decompress(data)
    if hashlib.sha256(data).hexdigest() != VENDOR_SHA:
        raise ValueError(
            "Unrecognized vendor PPD. Omit --samsung-ppd to use PostScript."
        )
    if not os.access("/Library/Printers/Samsung/UPD/Filters/rastertosec", os.X_OK):
        raise ValueError(
            "Samsung raster filter missing. Omit --samsung-ppd to use PostScript."
        )
    return data


def installed_vendor():
    resources = Path("/Library/Printers/PPDs/Contents/Resources")
    for pattern in ("*6260*.ppd*", "*.lproj/*6260*.ppd*"):
        for path in resources.glob(pattern):
            try:
                return vendor_data(path)
            except (ValueError, OSError, EOFError):
                continue
    return None


def discover():
    # Only display Bonjour advertisements. Probe the selected printer later.
    try:
        result = sp.run(
            [
                "/usr/bin/ippfind",
                "-T",
                "3",
                "_ipp._tcp",
                "(",
                "--txt-ty",
                "CLX[- ]?6260",
                "--or",
                "--name",
                "6260",
                ")",
                "--print",
            ],
            capture_output=True,
            timeout=6,
        )
    except (OSError, sp.TimeoutExpired):
        return []
    found = set()
    for uri in result.stdout.decode(errors="replace").splitlines():
        try:
            found.add(validate_uri(uri))
        except ValueError:
            continue
    return sorted(found)


def address(value):
    value = value.strip()
    if not value or ("://" not in value and any(c in value for c in "/:")):
        raise ValueError("Enter a printer hostname, IPv4 address or IPP URI")
    return validate_uri(value if "://" in value else f"ipp://{value}:631/ipp/printer")


def stage(dest, identity, vendor=None):
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    (dest / "spool").mkdir(mode=0o700)
    for name in FILES:
        shutil.copyfile(SRC / name, dest / name)
        (dest / name).chmod(0o700 if name == "bridge.py" else 0o600)
    (dest / "device.json").write_text(json.dumps(identity) + "\n")
    (dest / "device.json").chmod(0o600)
    if vendor:
        (dest / "CLX-6260-mac.ppd").write_bytes(vendor)
    load(dest / "device.json")


def agent(dest):
    return dict(
        Label=LABEL,
        ProgramArguments=[
            "/usr/bin/ippeveprinter",
            "-n",
            "localhost",
            "-r",
            "off",
            "-p",
            str(PORT),
            "-d",
            str(dest / "spool"),
            "-D",
            "file:///dev/null",
            "-P",
            str(dest / "CLXFast.ppd"),
            "--no-web-forms",
            "-c",
            str(dest / "bridge.py"),
            "CLX-6260 Fast",
        ],
        WorkingDirectory=str(dest),
        RunAtLoad=True,
        KeepAlive=True,
        ThrottleInterval=10,
        Umask=0o077,
        EnvironmentVariables=dict(PATH="/usr/bin:/bin:/usr/sbin:/sbin", LC_ALL="C"),
    )


def present():
    # lpstat localizes -v output even with LC_ALL=C on some macOS versions.
    names = sp.check_output(["/usr/bin/lpstat", "-e"], timeout=10).decode().splitlines()
    if QUEUE.casefold() not in {name.casefold() for name in names}:
        return None
    line = (
        sp.check_output(["/usr/bin/lpstat", "-v", QUEUE], timeout=10).decode().strip()
    )
    if not line or len(line.splitlines()) != 1:
        raise RuntimeError("Cannot verify existing queue")
    return line.split()[-1]


def remove():
    if (
        not PLIST.is_file()
        or PLIST.is_symlink()
        or DEST.is_symlink()
        or plistlib.loads(PLIST.read_bytes()) != agent(DEST)
    ):
        raise RuntimeError("This installation cannot be verified")
    current = present()
    if current:
        if (
            current != LOCAL
            or sp.check_output(["/usr/bin/lpstat", "-o", QUEUE]).strip()
        ):
            raise RuntimeError("Queue changed or jobs still pending")
        run("/usr/sbin/lpadmin", "-x", QUEUE)
    if (
        sp.run(
            ["/bin/launchctl", "print", DOMAIN + "/" + LABEL], capture_output=True
        ).returncode
        == 0
    ):
        run("/bin/launchctl", "bootout", DOMAIN + "/" + LABEL)
    PLIST.unlink()
    # Do not recursively remove a directory that may contain pending jobs.
    if DEST.is_dir():
        for name in (
            *FILES,
            "device.json",
            "CLX-6260-mac.ppd",
            "last-job.json",
            "progress.tmp",
        ):
            (DEST / name).unlink(missing_ok=True)
        for path in (DEST / "spool", DEST):
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()
    if DEST.exists():
        print("Retained unrecognized or pending files in", DEST)


def install(identity, vendor):
    if DEST.exists() or PLIST.exists() or present() is not None:
        raise RuntimeError("Existing installation or queue. No replacement attempted.")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", PORT))
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    stage(DEST, identity, vendor)
    with PLIST.open("xb") as f:
        plistlib.dump(agent(DEST), f)
    run("/usr/bin/plutil", "-lint", PLIST)
    try:
        run("/bin/launchctl", "bootstrap", DOMAIN, PLIST)
        for _ in range(40):
            try:
                with socket.create_connection(("127.0.0.1", PORT), timeout=0.25):
                    break
            except OSError:
                time.sleep(0.25)
        else:
            raise RuntimeError("Local bridge did not start")
        run(
            "/usr/sbin/lpadmin",
            "-p",
            QUEUE,
            "-v",
            LOCAL,
            "-E",
            "-D",
            "CLX-6260 Fast",
            "-P",
            DEST / "CLXFast.ppd",
            "-o",
            "printer-is-shared=false",
            "-o",
            "Duplex=DuplexNoTumble",
            "-o",
            "sides-default=two-sided-long-edge",
            "-o",
            "InputSlot=Tray1",
            "-o",
            "PageSize=A4",
            "-o",
            "printer-error-policy=stop-printer",
        )
    except Exception:
        print(
            "Setup incomplete. Use install.py remove to clean up this installation.",
            file=sys.stderr,
        )
        raise
    print("Installed", QUEUE)


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    for action in ("check", "install"):
        cmd = sub.add_parser(action)
        cmd.add_argument("uri")
        cmd.add_argument("--samsung-ppd", type=Path)
    sub.add_parser("remove")
    sub.add_parser("find")
    args = p.parse_args()
    if sys.platform != "darwin" or os.getuid() == 0:
        p.error("Run as the signed-in macOS user without sudo")
    if args.action == "find":
        for uri in discover():
            print(uri)
        return
    if args.action == "remove":
        remove()
        return
    for name in ("CLXFast.ppd", "renderer.ppd"):
        run("/usr/bin/cupstestppd", SRC / name)
    identity = identify(address(args.uri))
    vendor = vendor_data(args.samsung_ppd) if args.samsung_ppd else installed_vendor()
    print("CLX-6260 Series verified. QPDL", "enabled" if vendor else "off")
    if args.action == "install":
        install(identity, vendor)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, sp.SubprocessError, RuntimeError) as error:
        sys.exit(str(error))
