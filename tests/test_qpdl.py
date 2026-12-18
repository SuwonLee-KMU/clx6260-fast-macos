import contextlib
import io
from pathlib import Path
import unittest
from unittest.mock import patch
import bridge
import qpdl

OPT = (1, "one-sided", "A4", True, False)


def page(mp=True):
    return qpdl.page_header(mp) + b"payload\x01\x00\x01"


class TinyReads(io.BytesIO):
    def read1(self, size):
        return super().read1(min(5, size))


class QpdlTests(unittest.TestCase):
    def test_frames(self):
        for mp in (False, True):
            data = qpdl.HEADER + page(mp) * 4 + qpdl.END
            self.assertEqual(
                list(qpdl.split_pages(TinyReads(data), mp, 4)), [page(mp)] * 4
            )
            for invalid in [
                data[:-1],
                data.replace(b"DUPLEX = OFF", b"DUPLEX = ON"),
                data.replace(b"600", b"300"),
                data.replace(page(mp), page(not mp)),
            ]:
                with self.assertRaises(ValueError):
                    list(qpdl.split_pages(io.BytesIO(invalid), mp, 4))
            for n in (3, 5):
                with self.assertRaises(ValueError):
                    list(qpdl.split_pages(io.BytesIO(data), mp, n))

    def test_options(self):
        with (
            patch.object(qpdl, "supported", return_value=True),
            patch.object(qpdl, "PPD") as ppd,
            patch.object(qpdl.os, "access", return_value=True),
        ):
            ppd.is_file.return_value = True
            for idx, val in [
                (0, 2),
                (1, "two-sided-long-edge"),
                (1, "two-sided-short-edge"),
                (2, "Letter"),
                (4, True),
            ]:
                opts = list(OPT)
                opts[idx] = val
                self.assertFalse(qpdl.eligible("source", opts, 6, 22_000_000))
            self.assertTrue(qpdl.eligible("source", OPT, 6, 22_000_000))
            self.assertFalse(qpdl.eligible("source", OPT, 6, 1_000_000))
            self.assertFalse(qpdl.eligible("source", OPT, 90, 5_000_000))

    @patch.object(bridge, "UUID", "urn:uuid:mock")
    def test_no_resubmit(self):
        @contextlib.contextmanager
        def fake(*args):
            yield iter([page(), page(), page(), qpdl.END])

        def mock_ipp(test, *args, **kwargs):
            if test == "qpdl-validate.test":
                return "ok"
            if test.startswith("/usr/share/"):
                return (
                    "urn:uuid:mock"
                    + " Samsung CLX-6260 Series printer-is-accepting-jobs (boolean) = true application/vnd.samsung-SPL"
                )
            self.fail("submitted twice")

        with (
            patch.object(qpdl, "render", fake),
            patch.object(bridge, "ipp", side_effect=mock_ipp),
            patch.object(bridge, "stream_qpdl", side_effect=BrokenPipeError),
        ):
            with self.assertRaises(BrokenPipeError):
                bridge.send(
                    Path("native"), OPT, lambda *a, **k: None, raster_src="src", pages=3
                )

    def test_unsupported_before_submit(self):
        with patch.object(bridge, "ipp", side_effect=RuntimeError):
            self.assertIsNone(bridge.try_qpdl("src", 3, OPT, {}, None))
