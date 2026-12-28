# SQLai pour VS Code
1. Installez Python 3.9+ (sous Windows : python.org, en cochant « Add python.exe to PATH »).
2. Pour autre chose que SQLite : `py -m pip install "psycopg[binary]" "PyMySQL[rsa]" redis pymongo certifi keyring`
   (hors Windows : `python3 -m pip ...`).
3. Installez le .vsix : vue Extensions > menu « … » > « Install from VSIX… ».
4. Cliquez sur « SQLai » dans la barre du bas, ou Ctrl/Cmd+Maj+P > « SQLai : Ouvrir ».

En cas de problème : vue « Sortie » > « SQLai ».

Les exports et profils exportés sont écrits dans votre dossier Downloads.
