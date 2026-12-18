#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p dist
out=$(mktemp -d "$PWD/dist/build.XXXXXX")
app="$out/CLX-6260 Fast Setup.app"
osacompile -o "$app" Setup.applescript
/usr/bin/python3 -EBs - "$app" <<'PY'
from pathlib import Path
import plistlib
import shutil
import sys
import install

contents = Path(sys.argv[1]) / "Contents"
plist = contents / "Info.plist"
info = plistlib.loads(plist.read_bytes())
# Remove osacompile's default permission strings for unused services.
info = {k: v for k, v in info.items() if not k.endswith("UsageDescription")}
info.update(
    CFBundleIdentifier="local.clx6260.fast.setup",
    CFBundleVersion="2",
    CFBundleShortVersionString="0.2.0",
    NSLocalNetworkUsageDescription="Find and verify your Samsung CLX-6260 printer.",
    NSBonjourServices=["_ipp._tcp"],
)
plist.write_bytes(plistlib.dumps(info))
resources = contents / "Resources"
shutil.copyfile("install.py", resources / "install.py")
(resources / "driver").mkdir()
for name in (*install.FILES, "__init__.py"):
    shutil.copyfile(install.SRC / name, resources / "driver" / name)
PY
codesign --force --sign - --timestamp=none "$app"
codesign --verify --strict "$app"
cd "$out"
ditto -c -k --norsrc --noextattr --keepParent "$app" CLX-6260-Fast.zip
shasum -a 256 CLX-6260-Fast.zip > SHA256SUMS
echo "$out"
