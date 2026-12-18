import subprocess as sp
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import install
from driver import device


class QuickSetupTests(unittest.TestCase):
    uri = "ipp://printer.example:631/ipp/printer"

    def test_manual_address(self):
        self.assertEqual(install.address(" printer.example "), self.uri)
        self.assertEqual(install.address(self.uri), self.uri)
        self.assertEqual(
            install.address("192.0.2.1"), "ipp://192.0.2.1:631/ipp/printer"
        )
        for value in ("", "http://other/", "host/path", "-arg", "a; echo b"):
            with self.assertRaises(ValueError):
                install.address(value)

    def test_discovery_only_displays_valid_candidates_once(self):
        other = self.uri.replace("printer.example", "other.example")
        results = [self.uri, "http://invalid/", other, self.uri, "ipp://\x1b/"]
        with patch.object(install.sp, "run") as run:
            run.return_value.stdout = "\n".join(results).encode()
            self.assertEqual(install.discover(), [other, self.uri])
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][0], "/usr/bin/ippfind")

    def test_no_bonjour_allows_manual_entry(self):
        for error in (FileNotFoundError(), sp.TimeoutExpired("ippfind", 6)):
            with patch.object(install.sp, "run", side_effect=error):
                self.assertEqual(install.discover(), [])

    def test_model_must_match_even_if_advertised_name_matches(self):
        data = f"""[PASS]
printer-uuid (uri) = {uuid4().urn}
printer-name (nameWithoutLanguage) = Samsung CLX-6260 Series
printer-make-and-model (textWithoutLanguage) = Another printer
document-format-supported (1setOf mimeMediaType) = application/postscript
printer-is-accepting-jobs (boolean) = true"""
        with patch.object(device.sp, "run") as run:
            run.return_value.stdout = data.encode()
            with self.assertRaises(ValueError):
                device.identify(self.uri)
            run.return_value.stdout = data.replace(
                "Another printer", "Samsung CLX-6260 Series"
            ).encode()
            self.assertEqual(device.identify(self.uri)["uri"], self.uri)

    def test_vendor_must_be_verified(self):
        with (
            patch.object(Path, "glob", return_value=[Path("bad.ppd")]),
            patch.object(install, "vendor_data", side_effect=ValueError()),
        ):
            self.assertIsNone(install.installed_vendor())
        with (
            patch.object(Path, "glob", return_value=[Path("installed.ppd")]),
            patch.object(install, "vendor_data", return_value=b"verified"),
        ):
            self.assertEqual(install.installed_vendor(), b"verified")

    def test_setup_command_checks_before_install(self):
        with (
            patch("sys.argv", ["install.py", "install", "--", "printer.example"]),
            patch.object(install, "run"),
            patch.object(install, "identify", side_effect=ValueError()),
            patch.object(install, "install") as add,
        ):
            with self.assertRaises(ValueError):
                install.main()
            add.assert_not_called()
