"""Actual offline HTML entry-point roundtrip, without API or live network."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from test_human_review import fixture
from playwright.sync_api import sync_playwright

BROWSER=shutil.which("chromium") or shutil.which("google-chrome") or shutil.which("chromium-browser")

class HumanReviewBrowserTests(unittest.TestCase):
    def test_click_label_download_reload_import_and_reject_wrong_run(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d);p=fixture(path)
            url=(path/"human-review-public/review.html").as_uri()
            with sync_playwright() as pw:
                executable=pw.chromium.executable_path
                if Path(executable).is_file():
                    browser=pw.chromium.launch(args=["--no-sandbox"])
                elif BROWSER:
                    browser=pw.chromium.launch(executable_path=BROWSER,args=["--no-sandbox"])
                else:
                    self.skipTest("No installed Chromium browser")
                page=browser.new_page(accept_downloads=True)
                errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
                page.goto(url)
                self.assertEqual(page.locator("#head").inner_text(),"모의 리포트")
                self.assertIn("원문 열기",page.locator("#sources").inner_text())
                page.locator("#verdict").select_option("PASS")
                page.locator("#comment").fill("허용할 수 있는 반올림")
                page.locator("#focus").click()
                self.assertEqual(page.locator("#article mark").count(),1)
                self.assertEqual(page.locator("#progress").inner_text(),f"1/{len(p['cases'])} 검토 완료")
                page.locator("#next").click()
                page.locator("#verdict").select_option("REVISE")
                with page.expect_download() as event:
                    page.locator("#export").click()
                downloaded=path/"labels.json";event.value.save_as(downloaded)
                exported=json.loads(downloaded.read_text())
                self.assertEqual(len(exported["labels"]),2)
                self.assertEqual(exported["labels"][0]["human"]["comment"],"허용할 수 있는 반올림")
                self.assertEqual(exported["packet_id"],p["packet_id"])
                page.reload()
                self.assertEqual(page.locator("#verdict").input_value(),"")
                page.locator("#file").set_input_files(downloaded)
                page.wait_for_function("document.getElementById('message').textContent.includes('불러왔습니다')")
                self.assertEqual(page.locator("#verdict").input_value(),"PASS")
                self.assertEqual(page.locator("#comment").input_value(),"허용할 수 있는 반올림")
                self.assertEqual(page.locator("#progress").inner_text(),f"2/{len(p['cases'])} 검토 완료")
                bad=path/"bad.json";exported["labels"][0]["claim"]="changed";bad.write_text(json.dumps(exported))
                page.locator("#file").set_input_files(bad)
                page.wait_for_function("document.getElementById('message').textContent.includes('변경된')")
                self.assertEqual(page.locator("#verdict").input_value(),"PASS")
                self.assertEqual(errors,[])
                browser.close()
