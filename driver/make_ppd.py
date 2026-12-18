"""Derive the PostScript renderer options from the local PDF queue definition."""

from pathlib import Path
import re

base = Path(__file__).parent
s = (base / "CLXFast.ppd").read_text()
s = re.sub(r"^\*cupsFilter2: .*\n", "", s, flags=re.M)
s = s.replace("/MediaPosition", "/ManualFeed false /MediaPosition")
s = re.sub(
    r"^(\*ColorModel Gray/[^:]+: ).*",
    r'\1"<</ProcessColorModel /DeviceGray>>setpagedevice"',
    s,
    flags=re.M,
)
s = re.sub(r"^(\*ColorModel RGB/[^:]+: ).*", r'\1""', s, flags=re.M)
(base / "renderer.ppd").write_text(s)
