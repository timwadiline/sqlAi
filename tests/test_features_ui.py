"""Les nouveautés, dans un vrai navigateur (ignoré si Playwright n'est pas installé)."""
import sqlite3
import unittest

from support import HOME, app, database

from test_browser import serve, sync_playwright

import extras


@unittest.skipUnless(sync_playwright, "playwright absent")
class Features(unittest.TestCase):
    def test_everything(self):
        extras.DATA.unlink(missing_ok=True)
        server = serve(app.Handler)
        other = database()
        import sqlite3
        db = sqlite3.connect(other)
        db.executescript("ALTER TABLE clients ADD COLUMN age INTEGER; DELETE FROM commandes WHERE id=3; CREATE TABLE extra(a TEXT);")
        db.commit()
        db.close()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                page = browser.new_page(viewport={"width": 1280, "height": 760}, accept_downloads=True)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                url = f"http://127.0.0.1:{server.server_address[1]}/#{app.TOKEN}"
                page.goto(url)

                def connect(name, path, env="local"):
                    if page.locator("#dlg").is_hidden():
                        page.click("#new")
                    page.fill("#form [name=name]", name)
                    page.fill("#form [name=database]", str(path))
                    page.select_option("#form [name=env]", env)
                    page.uncheck("#form [name=save]")
                    page.uncheck("#form [name=readonly]")  # ce scénario écrit dans la base
                    page.click("#submit")
                    page.wait_for_selector("#dlg", state="hidden")
                    page.wait_for_selector("#side details")

                def run(sql, key="Control+Enter"):
                    page.fill("#sql", sql)
                    page.press("#sql", key)

                def cells():
                    return page.locator("#out tbody tr td:nth-child(2)").all_inner_texts()

                def close():
                    page.locator("dialog[open] >> text=Fermer").last.click()

                connect("dev", database())
                # paramètres : « :: » et les chaînes ne sont pas des paramètres
                run("SELECT nom, ':x' FROM clients WHERE ville = :ville")
                page.fill("dialog[open] [name=ville]", "Lyon")
                page.click("dialog[open] >> text=Exécuter")
                page.wait_for_selector("#out td >> text=Alice")
                self.assertEqual(cells(), ["Alice"])
                self.assertEqual(page.evaluate("findParameters(\"select a::text, b[1:n], ':c' -- :d\\n, :e\").map(p => p.name)"), ["e"])

                # un paramètre négatif ne doit pas devenir un commentaire « -- »
                page.evaluate("parameterValues.set('n', ['-5', false])")
                run("SELECT 10-:n AS r, 'fin'")
                page.click("dialog[open] >> text=Exécuter")
                page.wait_for_selector("#out td >> text=15")
                self.assertTrue(page.evaluate("ambiguous('SELECT 1 # x; DELETE FROM t', 'mysql')"))

                # instruction sous le curseur
                page.fill("#sql", "SELECT 'un';\nSELECT 'deux;';\nSELECT 'trois';")
                page.evaluate("const b = document.querySelector('#sql'); b.focus(); b.setSelectionRange(18, 18)")
                page.press("#sql", "Control+Shift+Enter")
                page.wait_for_selector("#out td >> text=deux;")
                self.assertEqual(cells(), ["deux;"])
                page.evaluate("const b = document.querySelector('#sql'); b.setSelectionRange(12, 12)")
                page.press("#sql", "Control+Shift+Enter")
                page.wait_for_selector("#out td >> text=un")

                # filtres et colonnes
                run("SELECT id, nom, ville FROM clients")
                page.wait_for_selector("#out td >> text=Paris")
                page.click("text=Filtres")
                page.locator(".colfilter").nth(2).press_sequentially("=par")
                self.assertEqual(page.locator("#out tbody tr").count(), 0)
                page.locator(".colfilter").nth(2).press_sequentially("is")
                self.assertEqual(page.locator("#out tbody tr").count(), 1)
                page.click("button:text-is('Colonnes')")
                page.locator("dialog[open] label", has_text="ville").locator("input").uncheck()
                close()
                self.assertEqual(page.evaluate("exported(result()).columns"), ["id", "nom"])
                self.assertTrue(page.locator("#out thead th", has_text="ville").first.is_hidden())
                page.click("text=Filtres")

                # bibliothèque
                page.fill("#sql", "SELECT 42")
                page.click("#star")
                page.fill("dialog[open] input", "Rapports/Ventes")
                page.click("dialog[open] >> text=OK")
                page.click("[data-view=saved]")
                page.click("#side >> text=📁 Rapports")
                self.assertTrue(page.is_visible("#side >> text=★ Ventes"))
                page.click("[data-view=tables]")

                # documentation
                page.click("#tools")
                page.click("#toolmenu >> text=Documentation")
                page.locator("dialog[open] input").first.fill("Les acheteurs")
                page.click("dialog[open] >> text=Enregistrer")
                close()
                self.assertEqual(page.get_attribute("#side summary >> nth=0", "title"), "Les acheteurs")

                # comparaisons et copie
                connect("prod", other, "prod")
                page.select_option("#conns", label="dev")
                page.click("#tools")
                page.click("#toolmenu button:text-is('Comparer')")
                page.click("text=Deux structures")
                page.click("dialog[open] button:text-is('Comparer')")
                page.wait_for_selector("dialog[open] >> text=Table en trop dans B")
                self.assertTrue(page.is_visible("dialog[open] >> text=Colonne en trop dans B"))
                def export(label):
                    with page.expect_download() as info:
                        page.click(f"dialog[open] button:text-is('{label}')")
                    return info.value.suggested_filename, open(info.value.path(), "rb").read()

                name, content = export("CSV")
                self.assertRegex(name, r"^structures dev - prod \d{4}-\d\d-\d\d\.csv$")
                self.assertIn("Table en trop dans B", content.decode("utf-8-sig"))
                self.assertEqual(export("Excel")[1][:2], b"PK")
                self.assertIn("<h2>Différences : ", export("Rapport HTML")[1].decode())
                self.assertIn('-- DROP TABLE "extra"', export("Script SQL")[1].decode())
                page.click("text=Script dans un onglet")
                self.assertIn('-- DROP TABLE "extra"', page.input_value("#sql"))

                page.select_option("#conns", label="dev")
                page.fill("#sql", "SELECT id, total FROM commandes")
                page.click("#tools")
                page.click("#toolmenu button:text-is('Comparer')")
                page.click("text=Deux résultats")
                page.click("dialog[open] button:text-is('Comparer')")
                page.wait_for_selector("dialog[open] >> text=Lignes seulement dans A : 1")
                self.assertIn("Seulement dans A (dev)", export("CSV")[1].decode("utf-8-sig"))
                self.assertIn("Requête : SELECT id, total FROM commandes", export("Rapport HTML")[1].decode())
                self.assertEqual(export("Excel")[1][:2], b"PK")
                self.assertFalse(page.is_visible("dialog[open] button:text-is('Script SQL')"))
                close()

                page.click("#tools")
                page.click("#toolmenu button:text-is('Comparer')")
                page.click("text=Copier une table")
                page.locator("dialog[open] label", has_text="Nom à l’arrivée").locator("input").fill("copie")
                page.click("dialog[open] button:text-is('Copier')")
                page.click("dialog.ask button:text-is('OK')")
                page.wait_for_selector("dialog[open] >> text=2 ligne(s) copiée(s)")
                close()

                # production : annuler puis valider
                page.select_option("#conns", label="prod")
                for answer, left in (("Annuler", ["1", "2"]), ("OK", ["1"])):
                    run("DELETE FROM commandes WHERE id = 2")
                    page.wait_for_selector("dialog.ask >> text=→ 1 ligne(s)")
                    page.click(f"dialog.ask button:text-is('{answer}')")
                    page.wait_for_selector("#status >> text=" + ("Annulé" if answer == "Annuler" else "validées"))
                    run("SELECT id FROM commandes")
                    page.wait_for_function(f"document.querySelectorAll('#out tbody tr').length === {len(left)}")
                    self.assertEqual(cells(), left)

                # tout revient après un redémarrage sur un autre port
                page.wait_for_timeout(900)
                second = serve(app.Handler)
                fresh = browser.new_page()
                fresh.on("pageerror", lambda error: errors.append(str(error)))
                fresh.goto(f"http://127.0.0.1:{second.server_address[1]}/#{app.TOKEN}")
                fresh.wait_for_selector("#dlg[open]")
                self.assertEqual(fresh.evaluate("read('favorites', [])[0].name"), "Rapports/Ventes")
                self.assertTrue(fresh.evaluate("read('history', []).some(h => h.sql.includes(':ville'))"))
                second.shutdown()
                second.server_close()
                page.screenshot(path=str(HOME / "nouveautes.png"))
                self.assertEqual(errors, [])
                browser.close()
        finally:
            server.shutdown()
            server.server_close()

    def test_data_comparison(self):
        """Message de test en vert, lignes modifiées, comparaison des données de toute la base."""
        reference, late = database(), database()
        db = sqlite3.connect(late)
        db.executescript("UPDATE clients SET ville='Nice' WHERE id=1; DELETE FROM commandes WHERE id=3;"
                         "INSERT INTO commandes VALUES(9,1,1); CREATE TABLE tmp_x(a)")
        db.close()
        server = serve(app.Handler)
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                page = browser.new_page(viewport={"width": 1280, "height": 800}, accept_downloads=True)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_address[1]}/#{app.TOKEN}")
                page.wait_for_selector("#dlg[open]")

                def colour():
                    return page.eval_on_selector("#ferr", "e => getComputedStyle(e).color")

                page.fill("#form [name=name]", "dev")
                page.fill("#form [name=database]", str(HOME / "absent.db"))
                page.click("#form button:text-is('Tester')")
                page.wait_for_selector("#ferr >> text=introuvable")
                red = colour()
                page.fill("#form [name=database]", str(reference))
                page.click("#form button:text-is('Tester')")
                page.wait_for_selector("#ferr >> text=Connexion réussie")
                self.assertNotEqual(colour(), red)
                self.assertIn(colour(), ("rgb(26, 127, 55)", "rgb(74, 222, 128)"))  # thème clair ou sombre

                for name, path in (("dev", reference), ("test", late)):
                    if page.locator("#dlg").is_hidden():
                        page.click("#new")
                    page.fill("#form [name=name]", name)
                    page.fill("#form [name=database]", str(path))
                    page.uncheck("#form [name=save]")
                    page.click("#submit")
                    page.wait_for_selector("#dlg", state="hidden")
                    page.wait_for_selector("#side details")
                page.select_option("#conns", label="dev")

                def compare(what):
                    page.click("#tools")
                    page.click("#toolmenu button:text-is('Comparer')")
                    page.click(f"dialog[open] button:text-is('{what}')")

                def export(label):
                    with page.expect_download() as info:
                        page.click(f"dialog[open] button:text-is('{label}')")
                    return open(info.value.path(), "rb").read()

                page.fill("#sql", "SELECT id, nom, ville FROM clients")
                compare("Deux résultats")
                page.click("dialog[open] button:text-is('Comparer')")
                page.wait_for_selector("dialog[open] >> text=Lignes modifiées (1)")
                self.assertTrue(page.is_visible("dialog[open] th:text-is('A (dev)')"))
                self.assertIn("Modifiée · valeurs de B (test)", export("CSV").decode("utf-8-sig"))
                page.select_option("dialog[open] label:has-text('Clé') select", "")
                page.wait_for_selector("dialog[open] >> text=Lignes seulement dans B : 1")
                page.click("dialog[open] >> text=Fermer")

                compare("Deux bases (données)")
                page.fill("dialog[open] label:has-text('Tables à ignorer') input", "tmp_*")
                self.assertIn("2 sur 3", page.inner_text("dialog[open] summary"))
                page.click("dialog[open] button:text-is('Comparer')")
                page.wait_for_selector("dialog[open] >> text=2 table(s) comparée(s), 2 avec des différences.")
                page.wait_for_selector("dialog[open] button:text-is('Script SQL')")
                page.screenshot(path=str(HOME / "donnees.png"))
                text = export("CSV").decode("utf-8-sig")
                self.assertIn("clients,Modifiée,1,ville,Lyon,Nice", text.replace('"', ""))
                self.assertEqual(export("Excel")[:2], b"PK")
                self.assertIn("Résumé par table", export("Rapport HTML").decode())
                script = export("Script SQL").decode()
                self.assertIn('UPDATE "clients" SET "ville" = \'Lyon\' WHERE "id" = 1;', script)
                self.assertIn('-- DELETE FROM "commandes" WHERE "id" = 9;', script)
                page.click("dialog[open] button:text-is('Script dans un onglet')")
                self.assertEqual(page.input_value("#sql").strip(), script.strip())
                self.assertEqual(page.eval_on_selector("#conns", "s => s.selectedOptions[0].textContent"), "test")

                # B vide : le dire clairement
                page.evaluate("""async path => {
                  const cfg = {name:'vide', kind:'sqlite', database:path, create:true};
                  const {id} = await api('connect', cfg);
                  conns.set(id, {cfg}); $('#conns').append(new Option('vide', id)); await loadSchema(id);
                }""", str(HOME / "vide.db"))
                page.select_option("#conns", label="dev")
                compare("Deux bases (données)")
                self.assertEqual(page.eval_on_selector_all("dialog[open] select",
                                 "s => s.map(x => x.selectedOptions[0].textContent)"), ["dev (local)", "test (local)"])
                page.locator("dialog[open] select").nth(1).select_option(label="vide (local)")
                self.assertIn("0 table(s)", page.inner_text("dialog[open]"))
                page.click("dialog[open] button:text-is('Comparer')")
                page.wait_for_selector("dialog[open] >> text=elle est vide")
                page.screenshot(path=str(HOME / "vide.png"))
                page.click("dialog[open] >> text=Fermer")

                # une table ignorée n'est ni lue ni mentionnée comme différente
                page.select_option("#conns", label="dev")
                compare("Deux structures")
                page.click("dialog[open] button:text-is('Comparer')")
                page.wait_for_selector("dialog[open] >> text=Structures identiques")
                page.fill("dialog[open] label:has-text('Tables à ignorer') input", "")
                page.click("dialog[open] button:text-is('Comparer')")
                page.wait_for_selector("dialog[open] >> text=Table en trop dans B")
                page.screenshot(path=str(HOME / "structures.png"))
                self.assertEqual(errors, [])
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            app.SESSIONS.clear()

    def test_readonly_and_windows(self):
        """Lecture seule d'office, fenêtres qu'on agrandit, discussion élargie et copiable."""
        server = serve(app.Handler)
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                context = browser.new_context(viewport={"width": 1280, "height": 800},
                                              permissions=["clipboard-read", "clipboard-write"])
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_address[1]}/#{app.TOKEN}")
                page.wait_for_selector("#dlg[open]")
                readonly = page.locator("#form [name=readonly]")
                self.assertTrue(readonly.is_checked())
                page.check("#form [name=create]")  # une base à créer doit pouvoir être écrite
                self.assertFalse(readonly.is_checked())
                page.uncheck("#form [name=create]")
                page.check("#form [name=readonly]")
                page.fill("#form [name=name]", "a")
                page.fill("#form [name=database]", str(database()))
                page.uncheck("#form [name=save]")
                page.click("#submit")
                page.wait_for_selector("#dlg", state="hidden")
                page.wait_for_selector("#side details")
                page.fill("#sql", "UPDATE clients SET ville='x' WHERE id=1")
                page.click("#run")
                if page.locator("dialog.ask[open]").count():
                    page.click("dialog.ask button:text-is('OK')")
                page.wait_for_selector("#out >> text=Cette connexion est en lecture seule")

                page.click("#new")
                self.assertTrue(readonly.is_checked())
                page.fill("#form [name=name]", "b")
                page.fill("#form [name=database]", str(database()))
                page.uncheck("#form [name=save]")
                page.click("#submit")
                page.wait_for_selector("#dlg", state="hidden")

                def box(selector):
                    return page.locator(selector).bounding_box()

                page.click("#tools")
                page.click("#toolmenu button:text-is('Comparer')")
                page.click("dialog[open] button:text-is('Deux structures')")
                dialog = "dialog.sizable[open]"
                before = box(dialog)
                # tirer le coin : la fenêtre suit la souris
                page.mouse.move(before["x"] + before["width"] - 4, before["y"] + before["height"] - 4)
                page.mouse.down()
                page.mouse.move(before["x"] + before["width"] + 150, before["y"] + before["height"] - 154, steps=5)
                page.mouse.up()
                after = box(dialog)
                self.assertAlmostEqual(after["width"] - before["width"], 154, delta=8)
                self.assertAlmostEqual(before["height"] - after["height"], 150, delta=8)
                page.click("dialog[open] button[title^='Plein écran']")
                self.assertEqual((box(dialog)["width"], box(dialog)["height"]), (1280, 800))
                page.click("dialog[open] button[title^='Plein écran']")
                self.assertAlmostEqual(box(dialog)["width"], after["width"], delta=2)
                # déplacer par le titre
                title = box("dialog.sizable[open] h3")
                page.mouse.move(title["x"] + 20, title["y"] + 8)
                page.mouse.down()
                page.mouse.move(title["x"] - 40, title["y"] + 38, steps=4)
                page.mouse.up()
                self.assertAlmostEqual(box(dialog)["x"], after["x"] - 60, delta=3)
                page.click("dialog[open] >> text=Fermer")
                # la taille est retenue
                page.click("#tools")
                page.click("#toolmenu button:text-is('Comparer')")
                page.click("dialog[open] button:text-is('Deux structures')")
                self.assertAlmostEqual(box(dialog)["width"], after["width"], delta=2)
                page.click("dialog[open] >> text=Fermer")

                # discussion : le panneau s'élargit, son texte se copie
                page.evaluate("""() => {
                  chats.set($('#conns').value, {messages:[{role:'user', content:'les ventes ?'},
                    {role:'assistant', content:'Voici :\\nSELECT 1;'}]});
                  openChat();
                }""")
                width = box("#chat")["width"]
                grip = box("#chatgrip")
                page.mouse.move(grip["x"] + 3, 400)
                page.mouse.down()
                page.mouse.move(grip["x"] - 200, 400, steps=4)
                page.mouse.up()
                self.assertAlmostEqual(box("#chat")["width"], width + 203, delta=6)
                page.click("#chatlog .copy >> nth=1")
                self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "Voici :\nSELECT 1;")
                page.click("#chat button:text-is('Tout copier')")
                self.assertIn("Moi :\nles ventes ?", page.evaluate("navigator.clipboard.readText()"))
                page.click("#chat button[title='Agrandir ou réduire']")
                self.assertEqual(box("#chat")["width"], 1280)
                page.screenshot(path=str(HOME / "discussion.png"))
                self.assertEqual(errors, [])
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            app.SESSIONS.clear()


if __name__ == "__main__":
    unittest.main()
