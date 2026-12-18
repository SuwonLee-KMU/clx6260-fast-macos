"""Offline regression checks for the CLX-6260 single-copy path."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import subprocess as sp
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.pagesizes import A4

import bridge
import compact
from test_bridge import render

OPTIONS = (1, "one-sided", "A4", False, False)


class SharedTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.folder = Path(td.name)
        self.native = self.folder / "set.ps"
        self.src = self.folder / "test.pdf"
        self.native.write_bytes(b"job")

    def test_preserve_existing_options(self):
        with (
            patch.object(compact, "MIN_SIZE", 0),
            patch.object(compact, "supported") as probe,
        ):
            for pos, val in enumerate((2, "two-sided-long-edge", "Letter", True, True)):
                if pos == 3:
                    continue
                opts = list(OPTIONS)
                opts[pos] = val
                self.assertEqual(
                    compact.choose(self.src, self.native, 4, opts), self.native
                )
            for pages in (1, 2, 101):
                self.assertEqual(
                    compact.choose(self.src, self.native, pages, OPTIONS), self.native
                )
            probe.assert_not_called()

    def test_fallback(self):
        for e in (FileNotFoundError(), sp.TimeoutExpired("pdftops", 20), ValueError()):
            with (
                patch.object(compact, "MIN_SIZE", 0),
                patch.object(compact, "supported", side_effect=e),
            ):
                self.assertEqual(
                    compact.choose(self.src, self.native, 4, OPTIONS), self.native
                )
                self.assertEqual(self.native.read_bytes(), b"job")

    @unittest.skipUnless((compact.BIN / "pdftops").exists(), "Requires Poppler")
    def test_combine(self):
        # Geometric vector pages with different colors, no unembedded fonts.
        c = Canvas(str(self.src), pagesize=A4, initialFontName=None)
        for i in range(4):
            c.setFillColorRGB(0.1 * i, 0.2, 0.8)
            c.rect(100, 130 + i * 64, 100 + i * 25, 100, fill=True, stroke=False)
            c.showPage()
        c.save()
        native, n, _ = bridge.prepare(self.src, self.folder, OPTIONS)
        self.assertEqual(n, 4)
        pop = compact.run(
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
            str(self.src),
            "-",
        )
        data = native.read_bytes()
        hybrid = compact.combine(data, pop, n)
        path = self.folder / "hybrid.ps"
        path.write_bytes(hybrid)
        self.assertEqual(hybrid.count(b"\n%%Page: "), n)
        self.assertIn(b"*Duplex None", hybrid)
        self.assertIn(b"*InputSlot Tray1", hybrid)
        self.assertEqual(render(self.src), render(path))
        for damaged in (
            pop[:-25],
            pop.replace(b"%%Page: 2 2", b"%%Page: 1 1"),
            pop.replace(b"%%EndPageSetup\n", b"%%EndPageSetup\ngsave\n["),
        ):
            with self.assertRaises(ValueError):
                compact.combine(data, damaged, n)
