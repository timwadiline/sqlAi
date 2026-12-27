"""Parcours dans un vrai navigateur (ignoré si Playwright n'est pas installé)."""
import threading
import unittest
from http.server import ThreadingHTTPServer

from support import HOME, app, database

from test_ai import Fake, SEEN

import ai

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.embed = False
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@unittest.skipUnless(sync_playwright, "playwright absent")
class Browser(unittest.TestCase):
    def test_chat_and_foreign_keys(self):
        SEEN.clear()
        server, fake = serve(app.Handler), serve(Fake)
        ai.toggle({"enabled": False})
        ai.save_settings({"provider": "anthropic", "model": "m", "key": "k",
                          "base": f"http://127.0.0.1:{fake.server_address[1]}/v1"})
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                page = browser.new_page(viewport={"width": 1280, "height": 760})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_address[1]}/#{app.TOKEN}")
                page.fill("[name=name]", "t")
                page.fill("[name=database]", str(database()))
                page.select_option("[name=env]", "prod")
                self.assertEqual(page.input_value("[name=color]"), "#dc2626")
                page.fill("[name=color]", "#0ea5e9")
                page.select_option("[name=env]", "test")  # un choix personnel est conservé
                self.assertEqual(page.input_value("[name=color]"), "#0ea5e9")
                page.uncheck("[name=save]")
                page.click("#form .primary")
                page.wait_for_selector("#side details")
                self.assertEqual(page.evaluate("document.body.style.getPropertyValue('--env')"), "#0ea5e9")
                page.screenshot(path=str(HOME / "couleur.png"))

                self.assertTrue(page.is_hidden("text=💬 Discuter"))
                page.check("#aion")
                page.click("text=💬 Discuter")
                for question in ("les ventes", "seulement à Lyon"):
                    page.fill("#chatinput", question)
                    page.press("#chatinput", "Enter")
                    page.wait_for_function("!document.querySelector('#chat .primary').disabled")
                self.assertEqual([m["role"] for m in SEEN[-1]["messages"]], ["user", "assistant", "user"])
                page.click("text=Ouvrir le SQL dans un onglet >> nth=0")
                self.assertEqual(page.input_value("#sql"), "SELECT 1;")
                page.uncheck("#aion")
                page.wait_for_selector("#chat", state="hidden")

                page.locator("#side summary", has_text="commandes").locator("button").click()
                page.locator("#out .fk").nth(1).click()
                page.wait_for_function("document.querySelector('#sql').value.includes('WHERE')")
                page.wait_for_selector("#out td >> text=SECRET-LIGNE")
                self.assertIn('FROM "clients" WHERE "id" = 2', page.input_value("#sql"))
                self.assertEqual(page.locator("#out tbody tr").count(), 1)
                page.click("#edit")
                page.fill("[name=name]", "renommée")
                page.select_option("[name=env]", "prod")
                page.click("#submit")
                page.wait_for_selector("#badge >> text=PRODUCTION")
                self.assertEqual(page.locator("#conns option").all_inner_texts(), ["renommée"])
                page.click("#new")
                self.assertEqual(page.inner_text("#dlgtitle"), "Nouvelle connexion")
                self.assertEqual(page.input_value("[name=name]"), "")
                page.click("#dlg [data-close]")
                # historique : propre à chaque connexion, et il suit un renommage
                def history():
                    page.click("[data-view=history]")
                    return page.locator("#side .item button").all_inner_texts()

                def connect(name):
                    page.click("#new")
                    page.fill("[name=name]", name)
                    page.fill("[name=database]", str(database()))
                    page.uncheck("[name=save]")
                    page.click("#submit")
                    page.wait_for_selector("#dlg", state="hidden")

                def execute(sql):
                    page.fill("#sql", sql)
                    page.click("#run")
                    page.wait_for_selector(f"#side .item button >> text={sql}")

                history()
                execute("select 111")
                connect("autre")
                self.assertEqual(history(), [])
                execute("select 222")
                self.assertEqual(history(), ["select 222"])
                page.check("#allhistory")
                self.assertEqual(history(), ["[autre] select 222", "[renommée] select 111"])
                page.uncheck("#allhistory")
                page.select_option("#conns", label="renommée")
                self.assertEqual(history(), ["select 111"])
                page.click("#edit")
                page.fill("[name=name]", "finale")
                page.click("#submit")
                page.wait_for_selector("#where >> text=finale")
                self.assertEqual(history(), ["select 111"])
                self.assertEqual(errors, [])
                browser.close()
        finally:
            for item in (server, fake):
                item.shutdown()
                item.server_close()


if __name__ == "__main__":
    unittest.main()
