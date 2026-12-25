import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR / "scripts"))

from report_pipeline import pdf_fonts


class PdfFontTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "cache" / "test.ttf"
        self.data = b"test font"
        self.lock = {
            "version": "fixed",
            "file": "test.ttf",
            "url": "https://example.test/test.ttf",
            "sha256": hashlib.sha256(self.data).hexdigest(),
        }
        self.lock_path = self.root / "font.json"
        self.lock_path.write_text(json.dumps(self.lock), encoding="utf-8")
        patcher = patch.object(pdf_fonts, "FONT_LOCK", self.lock_path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cache_miss_downloads_once_and_cache_hit_never_downloads(self):
        def fake_download(args, *, check):
            self.assertTrue(check)
            self.assertEqual(self.lock["url"], args[-1])
            Path(args[args.index("--output") + 1]).write_bytes(self.data)

        with patch.object(pdf_fonts.subprocess, "run", side_effect=fake_download) as download:
            pdf_fonts.prepare_pdf_font(self.path)
            pdf_fonts.prepare_pdf_font(self.path)
        download.assert_called_once()
        self.assertEqual(self.data, self.path.read_bytes())

    def test_invalid_cache_fails_without_downloading_or_using_the_font(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b"corrupt")
        with patch.object(pdf_fonts.subprocess, "run") as download:
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                pdf_fonts.prepare_pdf_font(self.path)
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                pdf_fonts.pdf_font_face(self.path)
        download.assert_not_called()

    def test_download_failure_does_not_leave_a_cache_file(self):
        with patch.object(pdf_fonts.subprocess, "run", side_effect=subprocess.CalledProcessError(22, "curl")):
            with self.assertRaises(subprocess.CalledProcessError):
                pdf_fonts.prepare_pdf_font(self.path)
        self.assertFalse(self.path.exists())

    def test_font_verification_rejects_fallback_or_missing_glyphs(self):
        for family, custom, count in (
            ("Malgun Gothic", False, 6),
            (pdf_fonts.PDF_FONT_FAMILY, False, 6),
            (pdf_fonts.PDF_FONT_FAMILY, True, 0),
        ):
            with self.subTest(family=family, custom=custom, count=count):
                page, session = self.mock_browser(family, custom, count)
                with self.assertRaisesRegex(RuntimeError, "글꼴 렌더링 검증 실패"):
                    pdf_fonts.verify_pdf_font(page)
                session.detach.assert_called_once()
                self.assertIn("remove()", page.evaluate.call_args.args[0])

    def test_font_verification_checks_every_report_weight(self):
        page, session = self.mock_browser(pdf_fonts.PDF_FONT_FAMILY, True, 6)
        pdf_fonts.verify_pdf_font(page)
        selectors = [
            call.args[1]["selector"]
            for call in session.send.call_args_list if call.args[0] == "DOM.querySelector"
        ]
        self.assertEqual(
            [f"#gkj-pdf-font-probe-{weight}" for weight in (400, 700, 800, 900)], selectors,
        )

    @staticmethod
    def mock_browser(family, custom, count):
        page = Mock()
        session = page.context.new_cdp_session.return_value
        session.send.side_effect = lambda method, *_: {
            "DOM.getDocument": {"root": {"nodeId": 1}},
            "DOM.querySelector": {"nodeId": 2},
            "CSS.getPlatformFontsForNode": {
                "fonts": [{"familyName": family, "isCustomFont": custom, "glyphCount": count}],
            },
        }.get(method)
        return page, session
