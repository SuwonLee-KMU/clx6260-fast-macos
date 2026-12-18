"""Level 3 PostScript collated replay for the CLX-6260."""

import base64
import zlib


def wrap(data, copies):
    if not 1 <= copies <= 255:
        raise ValueError("Expected 1 to 255 copies.")
    encoded = base64.a85encode(zlib.compress(data, 5), wrapcol=100)
    # Read one complete document into a temporary Level 3 stream. Reset the
    # interpreter state between sets. The printer queue must send this job once.
    return (
        b"%!PS-Adobe-3.0\n%%LanguageLevel: 3\n%%EndComments\n"
        b"{ /CLXFastJob currentfile /ASCII85Decode filter /FlateDecode filter "
        b"/ReusableStreamDecode filter def CLXFastJob flushfile } exec\n"
        + encoded
        + b"~>\n"
        + str(copies).encode("ascii")
        + b" {\n/CLXFastBegin save def\nCLXFastJob 0 setfileposition\nCLXFastJob cvx exec\n"
        b"CLXFastBegin restore\n} repeat\nCLXFastJob closefile\n%%EOF\n"
    )
