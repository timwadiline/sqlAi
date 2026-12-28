# Prise en main de SQLai

## 1. Essayer sans base à vous
Au lancement, cliquez sur **Essayer avec des bases d'exemple**. Deux bases SQLite s'ouvrent : « Démo » et
« Démo test », volontairement en retard sur la première. Elles sont dans le dossier `sqlai-demo` de votre
dossier personnel ; supprimez-le pour repartir de zéro.

![Fenêtre de connexion](docs/1-connexion.png)

## 2. Lire et interroger
- « Ouvrir » à côté d'une table affiche ses lignes ; la flèche ↗ suit une clé étrangère.
- Écrivez une requête puis **Ctrl + Entrée** (avec **Maj** : seulement l'instruction sous le curseur).
- `WHERE ville = :ville` demande la valeur au moment d'exécuter.

![Table ouverte](docs/2-table.png)

## 3. Les outils
Le bouton **Outils** ne propose que ce qui fonctionne avec la base active.

![Menu des outils](docs/3-outils.png)

## 4. Comparer deux bases
**Outils > Comparer > Deux structures** : A est la référence, B la base à mettre à jour.
Avec les bases d'exemple, il manque à B une colonne et trois index. « Script dans un onglet » prépare le SQL :
relisez-le, puis exécutez-le sur B. Les suppressions sont toujours mises en commentaire.

Après une comparaison (structures ou résultats), **Exporter** propose Excel, CSV et un rapport HTML
(à imprimer en PDF depuis le navigateur), plus le script SQL pour les structures.

![Comparaison](docs/4-comparer.png)
