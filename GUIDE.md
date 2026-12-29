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
Dans **Outils > Comparer**, A est toujours la référence et B la base à mettre à jour. Rien n'est modifié :
le script est seulement proposé. Relisez-le, puis exécutez-le sur B.

**Deux structures** : tables, colonnes, types, `NOT NULL`, valeurs par défaut, clés, index, contraintes `CHECK`
et vues. Avec les bases d'exemple, il manque à B une colonne et trois index. Les suppressions sont en commentaire.

**Deux bases (données)** : pour chaque table, le nombre de lignes seulement dans A, seulement dans B et modifiées.
Ouvrez une table pour voir les valeurs. Le script ajoute et modifie ; les `DELETE` sont en commentaire.
- Les lignes sont rapprochées par la clé primaire. Sans clé, une ligne modifiée apparaît « seulement dans A »
  et « seulement dans B ».
- Une table de plus de 100 000 lignes n'est pas comparée (elle est signalée).
- Comparez d'abord les structures : une table ou une colonne absente d'un côté n'est pas comparée.

**Choisir quoi comparer** : décochez des tables, ou tapez des noms à ignorer (`tmp_* log_*`). Pour les données,
vous pouvez aussi ignorer des colonnes (`updated_at`).

**Deux résultats** : écrivez un `SELECT` avant d'ouvrir l'outil. La liste « Clé » permet de voir les lignes modifiées.

Après une comparaison, **Exporter** propose Excel, CSV, un rapport HTML (à imprimer en PDF depuis le navigateur)
et le script SQL.

Les fenêtres de comparaison et l'assistant IA s'étirent par leur coin, se déplacent par leur titre, et ⛶ les met en
plein écran. Le panneau de discussion s'élargit en tirant son bord gauche ; « Copier » reprend un message.

**Lecture seule** est cochée d'office pour une nouvelle connexion. Pour modifier des données ou exécuter un script :
bouton ✎, décochez la case, puis « Appliquer ».

Limites : entre deux moteurs différents, la structure ne donne pas de script. SQLite ne sait pas changer
`NOT NULL`, une valeur par défaut, une clé étrangère ou un `CHECK` sans reconstruire la table : le script le signale.

![Comparaison](docs/4-comparer.png)
