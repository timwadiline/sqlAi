# SQLai

## Mode IA (facultatif, désactivé par défaut)
Cochez « IA » en haut du panneau de gauche : le bouton « ✨ IA » apparaît. Décochez pour tout masquer.
Tant que le mode est désactivé, rien n'est envoyé à un service d'IA.

Écrire du SQL à partir d'une phrase, expliquer, corriger une erreur, optimiser.
- Fournisseurs : Anthropic, tout service compatible OpenAI, ou Ollama (modèle local).
- Envoyé : noms des tables et colonnes, types, liens, votre demande, le SQL de l'éditeur et le message
  d'erreur. Les lignes des tables ne sont pas envoyées, mais le SQL et les erreurs peuvent contenir des valeurs.
- Rien n'est exécuté automatiquement : relisez le SQL proposé.
- Clé API : variable ANTHROPIC_API_KEY ou OPENAI_API_KEY, ou saisie dans les réglages. Si vous cochez
  « Enregistrer la clé », elle est écrite en clair dans ~/.sqlai-ai.json.

Client local pour SQLite, PostgreSQL, MySQL/MariaDB, Redis, MongoDB et Redshift.

Débutez avec le [guide illustré](GUIDE.md) : des bases d'exemple sont incluses.

## Lancer
Python 3.9 ou plus récent. Dans ce dossier :

    pip install -r requirements.txt     # inutile pour SQLite seul
    python app.py                       # ou python3 app.py

Le navigateur s'ouvre tout seul. Sinon, copiez l'adresse affichée (avec la partie après #).

## Utilisation
- Ctrl/Cmd + Entrée : exécute la sélection, ou tout l'éditeur.
- Ctrl/Cmd + Maj + F : formate le SQL. Ctrl/Cmd + S : ajoute aux favoris.
- Autocomplétion des tables et colonnes : flèches, puis Tab ou Entrée.
- « Ouvrir » à côté d'une table : parcours par pages de 100 lignes.
- Double-clic sur une cellule : détail. La modification n'est possible que dans une table ouverte
  avec « Ouvrir » et dotée d'une clé primaire. Elle est enregistrée immédiatement, sauf si une
  transaction est en cours (Begin).
- Graphique en barres, filtre des résultats, copie, export CSV et JSON.
- Couleur selon l'environnement. Une confirmation est demandée avant DROP, TRUNCATE, DELETE ou
  UPDATE sans WHERE, et avant les écritures courantes en production. Ce n'est qu'un garde-fou.

## À savoir
- Le serveur n'écoute que sur votre machine (127.0.0.1) et exige un jeton tiré à chaque lancement.
- Les connexions enregistrées sont dans ~/.sqlai.json, sans les mots de passe.
- L'historique, les favoris et les onglets sont enregistrés en clair sur ce PC : n'y laissez pas de secrets.
- « Lecture seule » évite les erreurs, mais le SQL peut la désactiver. Pour une vraie protection,
  utilisez un compte de base qui n'a que le droit de lire.
- La limite de lignes porte sur l'affichage. Sur PostgreSQL et MySQL, tout le résultat est d'abord
  chargé en mémoire : ajoutez LIMIT sur les grosses tables. Filtre, tri, graphique et export portent sur les lignes affichées.
- SSL « exiger » (MySQL) chiffre la connexion sans vérifier le certificat.

## Fonctions avancées
- Grille d'une table ouverte : ajouter, dupliquer, supprimer (clic sur le n° de ligne), importer CSV/JSON.
- Ctrl/Cmd + K : palette. Alt + T / Alt + W : nouvel onglet / fermer.
- Relations, Explain (avec référence pour comparer), Concepteur, Performance.
- Tunnel SSH : par clé ou agent SSH. Connectez-vous une première fois avec `ssh` pour accepter l'hôte.
- Sauvegardes dans ~/sqlai-backups. PostgreSQL et MySQL demandent pg_dump/psql ou mysqldump/mysql.
  Une copie est faite avant chaque restauration, mais elle ne supprime pas les objets créés depuis :
  testez d'abord la restauration sur une base d'essai.

## Discussion avec la base (mode IA)
Bouton « 💬 Discuter » : posez une question, puis affinez-la. La conversation reste en mémoire jusqu'au
rechargement. Seuls les 12 derniers messages sont envoyés, avec la structure des tables.

## Clés étrangères
Dans une table ouverte avec « Ouvrir », la flèche ↗ à côté d'une valeur ouvre la ligne référencée.
Une clé composée de plusieurs colonnes n'est suivie que sur la colonne cliquée.

## Confort
- Paramètres : `WHERE ville = :ville` demande la valeur à l'exécution.
- Ctrl/Cmd + Maj + Entrée : exécute l'instruction sous le curseur.
- Résultats : « Filtres » (texte, `=exact`, `!exclu`, `>10`, `NULL`), « Colonnes » pour masquer, bord d'en-tête à glisser.
- Favoris : « Dossier/Nom » les range ; export et import dans l'onglet Favoris.

## Confort et sécurité
- « Lecture seule » est cochée d'office ; à décocher pour modifier les données.
- Fenêtres de comparaison et assistant IA redimensionnables (plein écran ⛶) ; discussion élargissable et copiable.

## Comparer, copier, documenter
- Outils > « Comparer » :
  - **deux structures** : tables, colonnes, types, `NOT NULL`, valeurs par défaut, clés, index, contraintes `CHECK`, vues ;
  - **deux bases (données)** : résumé par table des lignes ajoutées, en trop et modifiées (rapprochées par la clé primaire, 100 000 lignes au plus par table) ;
  - **deux résultats** de SELECT, avec les lignes modifiées si une colonne sert de clé ;
  - ou copie d'une table.

  Tables et colonnes peuvent être ignorées (`tmp_*`). Les scripts proposés ne sont jamais exécutés seuls ; les suppressions sont commentées. Export Excel, CSV, rapport HTML, SQL.
- « Documentation » : décrivez tables et colonnes, exportez en Markdown. Ces descriptions sont transmises
  à l'IA quand le mode IA est activé.

## Production
Avec l'environnement « Production », un INSERT, UPDATE ou DELETE est d'abord exécuté dans une transaction
à part ; le nombre de lignes est affiché, puis vous validez ou annulez (annulation après 2 minutes).
Pendant ce temps les lignes (ou le fichier SQLite) sont verrouillées. Les tables MySQL MyISAM ne peuvent pas
être annulées. Déclencheurs et séquences peuvent avoir des effets que l'annulation ne défait pas.

## Données enregistrées
Historique, favoris, onglets et descriptions : `~/.sqlai-data.json`, en clair. « Mémoriser le mot de passe »
utilise le coffre du système (Windows, macOS, Secret Service) ; le reste n'écrit jamais de mot de passe.

## Tests
    python -m unittest discover -s tests
Le test dans le navigateur demande `pip install playwright && playwright install chromium`. GitHub lance
les tests à chaque envoi (onglet Actions > Tests).

## Modifier une connexion
Bouton ✎ à côté de la connexion active. Mot de passe laissé vide : l'ancien est repris si le moteur, le
serveur, le port, l'utilisateur, le SSL et le tunnel SSH sont inchangés. L'ancienne connexion n'est
fermée que si la nouvelle réussit. Cela ne change pas le mot de passe du compte dans la base.

## Diagramme des relations
Fenêtre redimensionnable (coin inférieur droit ou « Plein écran »). Molette : zoom. Glisser : déplacer.
La recherche isole une table et ses voisines directes. « Clés seulement » est coché au-delà de 15 tables.
Export PNG, SVG, draw.io et Mermaid : ce qui est exporté est ce qui est affiché (filtre et colonnes).
Une clé étrangère composée apparaît comme un lien par colonne.

## Historique
Propre à chaque connexion (identifiée par son nom), 50 requêtes par connexion. Cochez « Toutes les
connexions » pour tout voir, y compris les requêtes enregistrées avant cette version (« ancien »).
Les favoris restent communs à toutes les connexions.

## Couleurs
Chaque connexion a sa couleur (bandeau, panneau de gauche, onglet actif). Elle suit l'environnement
(vert local, orange test, rouge production) sauf si vous en choisissez une autre. Les confirmations
avant écriture dépendent de l'environnement, pas de la couleur. Cochez « Enregistrer » pour la conserver.

## Diagnostic
Bouton « Diagnostic » : connexions par rapport à la limite, sessions bloquées, transactions oubliées,
index manquants probables et pistes de réglage (SQLite, PostgreSQL, MySQL/MariaDB). Rien n'est appliqué
automatiquement. Certaines vérifications demandent des droits de supervision (pg_monitor, PROCESS).
Le pool d'une application (HikariCP, etc.) se mesure dans l'application.

## Autres moteurs
- Redis : une commande par ligne. MongoDB : une commande JSON, ex. {"find": "clients", "filter": {}}.
- MongoDB a été testé avec un simulateur (mongomock), pas un vrai serveur.
- Redshift n'a pas été testé contre un vrai cluster ; ni diagramme, ni Explain, ni sauvegarde.

## OpenSearch et Elasticsearch
Aucun pilote à installer. Port par défaut : 9200. Deux façons d'écrire :

    GET /clients/_search
    {"query": {"match": {"ville": "Lyon"}}}

    SELECT ville, count(*) FROM clients GROUP BY ville

- Plusieurs requêtes à la suite sont possibles ; sélectionnez-en une pour n'exécuter qu'elle.
- Le SQL utilise `_sql` (Elasticsearch) ou le greffon SQL (`_plugins/_sql`, OpenSearch) : il doit être disponible.
- SSL « exiger » passe en https. Le certificat est toujours vérifié : s'il est auto-signé (installation
  OpenSearch par défaut), indiquez le fichier de son autorité dans « Certificat CA ».
- Sans SSL, l'identifiant circule en clair : à réserver à votre machine ou à un réseau de confiance.
- Clé d'API Elasticsearch : laissez « Utilisateur » vide et collez la clé dans « Mot de passe ».
- « Lecture seule » n'autorise que les lectures connues. Pour une vraie garantie, utilisez un compte en lecture seule.
- Pas de tunnel SSH, de mode IA, de diagramme, de Diagnostic ni de serveur MCP pour ces moteurs.

## Serveur MCP (assistant IA, lecture seule)
    claude mcp add sqlai -- python /chemin/vers/mcp_server.py --allow "nom de connexion"
Connexions SQL enregistrées seulement. Mot de passe : variable SQLAI_PASSWORD.
Les résultats sont transmis à l'assistant. Utilisez un compte de base en lecture seule : une fonction
SQL appelée par un SELECT peut avoir des effets que ce garde-fou ne bloque pas.

## Exécutables Windows, macOS et Linux
PyInstaller ne construit que pour le système sur lequel il tourne.

Avec GitHub :
1. Créez un dépôt et envoyez-y le contenu de ce dossier, y compris le dossier caché .github.
2. Onglet « Actions » > « Construire les exécutables » > « Run workflow ».
3. À la fin, téléchargez les fichiers dans la section « Artifacts » de l'exécution.

Sur votre machine : voir le début de build_desktop.py.

Les exécutables ne sont pas signés. Windows SmartScreen : « Informations complémentaires » puis
« Exécuter quand même ». macOS : clic droit > Ouvrir, ou Réglages > Confidentialité et sécurité
> Ouvrir quand même. Ne le faites que pour des fichiers que vous avez construits ou dont vous
connaissez l'origine.
