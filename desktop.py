#!/usr/bin/env python3
"""Fenêtre de bureau (pywebview). Sans pywebview, ouvre le navigateur."""
import sys
import threading
import webbrowser
from http.server import ThreadingHTTPServer

import app


def main():
    app.load_features()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", 8766), app.Handler)  # port fixe : garde favoris et historique
    except OSError:
        server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    url = f"http://127.0.0.1:{server.server_address[1]}/#{app.TOKEN}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if "--check" in sys.argv:
        import urllib.request
        for name in ("", "lot1.js", "lot2.js", "lot3.js", "ai.js", "lot4.js", "lot5.js", "lot6.js"):
            urllib.request.urlopen(url.split("#")[0] + name).read()
        return print("OK")
    try:
        import webview
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.create_window("SQLai", url, width=1280, height=800, text_select=True)
        webview.start(private_mode=False)
    except Exception as error:  # pywebview absent ou sans moteur graphique
        print(f"Fenêtre indisponible ({error}). Ouvrez : {url}\nCtrl+C pour quitter.", flush=True)
        webbrowser.open(url)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
