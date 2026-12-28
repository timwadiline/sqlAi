"""Diagramme avec beaucoup de tables et exports (ignoré si Playwright n'est pas installé)."""
import sqlite3
import tempfile
import unittest
import xml.dom.minidom

from support import HOME, app

from test_browser import serve, sync_playwright


@unittest.skipUnless(sync_playwright, "playwright absent")
class Diagram(unittest.TestCase):
    def test_large_schema_and_exports(self):
        path = tempfile.mkstemp(suffix=".db", dir=HOME)[1]
        db = sqlite3.connect(path)
        db.execute('CREATE TABLE "racine"(id INTEGER PRIMARY KEY, "a <&> b" TEXT)')
        for i in range(60):
            db.execute(f"CREATE TABLE t{i}(id INTEGER PRIMARY KEY, racine_id REFERENCES racine(id), "
                       f"prev_id REFERENCES t{max(i - 7, 0)}(id), note VARCHAR(20))")
        db.commit()
        db.close()
        server = serve(app.Handler)
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                page = browser.new_page(viewport={"width": 1280, "height": 760}, accept_downloads=True)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_address[1]}/#{app.TOKEN}")
                page.fill("[name=name]", "grand schéma")
                page.fill("[name=database]", path)
                page.uncheck("[name=save]")
                page.click("#form .primary")
                page.wait_for_selector("#side details")
                page.click("#tools")
                page.click("#toolmenu button:text-is('Relations')")
                page.wait_for_selector("#er svg")
                self.assertIn("61 table(s) sur 61", page.inner_text(".erdialog"))
                page.screenshot(path=str(HOME / "diagramme.png"))

                def export(label):
                    with page.expect_download() as download:
                        page.click(f".erdialog button:text-is('{label}')")
                    with open(download.value.path(), "rb") as handle:
                        return download.value.suggested_filename, handle.read()

                name, png = export("PNG")
                self.assertTrue(name.endswith(".png") and png.startswith(b"\x89PNG"))
                for label in ("SVG", "draw.io"):
                    xml.dom.minidom.parseString(export(label)[1])
                mermaid = export("Mermaid")[1].decode()
                self.assertTrue(mermaid.startswith("erDiagram"))
                self.assertIn("racine ||--o{ t0", mermaid)

                page.fill(".erdialog input[placeholder^=Isoler]", "t59")
                self.assertIn("3 table(s) sur 61", page.inner_text(".erdialog"))
                page.click(".erdialog button:text-is('Plein écran')")
                self.assertEqual(page.evaluate("document.querySelector('.erdialog').offsetWidth"), 1280)
                page.locator("#er [data-node]").first.click()
                page.wait_for_selector(".erdialog", state="detached")
                self.assertEqual(errors, [])
                browser.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
