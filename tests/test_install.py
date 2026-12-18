import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
import install
from driver import device


class SetupTests(unittest.TestCase):
    def test_address(self):
        valid = "ipp://printer.example:631/ipp/printer"
        self.assertEqual(device.validate_uri(valid), valid)
        for bad in (
            "http://printer.example/",
            "ipp://user:pw@printer.example/",
            "ipp://example:99999/",
            "ipp://example/?x=1",
            "ipp://example/\nextra",
        ):
            with self.assertRaises(ValueError):
                device.validate_uri(bad)

    def test_localization(self):
        for label in ("device for CLX6260_Fast", "CLX6260_Fast에 대한 기기"):
            with patch.object(
                install.sp,
                "check_output",
                side_effect=[
                    b"CLX6260_Fast\n",
                    (label + ": " + install.LOCAL + "\n").encode(),
                ],
            ):
                self.assertEqual(install.present(), install.LOCAL)
        with patch.object(
            install.sp, "check_output", return_value=b"CLX6260_Fast_Backup\n"
        ):
            self.assertIsNone(install.present())

    def test_stage(self):
        cfg = {"uri": "ipp://printer.example/ipp/printer", "uuid": uuid4().urn}
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "driver"
            install.stage(dest, cfg)
            self.assertEqual(
                device.load(dest / "device.json"), (cfg["uri"], cfg["uuid"])
            )
            self.assertEqual((dest / "device.json").stat().st_mode & 0o777, 0o600)
            self.assertTrue(os.access(dest / "bridge.py", os.X_OK))
            self.assertFalse((dest / "CLX-6260-mac.ppd").exists())
            self.assertIn("localhost", install.agent(dest)["ProgramArguments"])
            with self.assertRaises(FileExistsError):
                install.stage(dest, cfg)
            with self.assertRaises(ValueError):
                install.vendor_data(dest / "CLXFast.ppd")
