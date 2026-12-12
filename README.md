# edge-catalogue

Catalogue de mes extensions Edge, publié sur GitHub Pages. Il se reconstruit tout seul : une nouvelle extension n'a **rien à modifier ici**.

Le site contient :
- `index.html` : la page du catalogue (liens d'installation, versions précédentes, config Edge à copier) ;
- `update.xml` : un seul fichier de mise à jour pour toutes les extensions ;
- `crx/` et `icons/` : les fichiers récupérés depuis les releases.

## Inscrire une extension

Dans le repo de l'extension :
1. Ajouter le topic **`edge-extension`**.
2. Publier une **release** avec le `.crx` signé en asset.
3. Mettre dans `manifest.json` :
   `"update_url": "https://<owner>.github.io/edge-catalogue/update.xml"`

Le catalogue lit l'ID, le nom, la description, la version et l'icône directement dans le CRX.

## Quand le catalogue se reconstruit

- toutes les 6 h (cron) ;
- à chaque push sur `main` ;
- manuellement : onglet Actions → *Run workflow*, ou `gh workflow run deploy.yml` ;
- immédiatement si l'extension envoie un événement en fin de release :
  ```bash
  gh api repos/<owner>/edge-catalogue/dispatches -f event_type=extension-released
  ```
  Il faut alors un jeton (fine-grained PAT, repo `edge-catalogue`, permission *Contents: read and write*) en secret dans le repo de l'extension.

GitHub suspend le cron d'un repo public sans activité depuis 60 jours : les autres déclencheurs continuent de marcher.

## Configuration

`catalogue.env` : topic, nombre de versions gardées par extension, pré-releases, titre. Une variable d'environnement du même nom a priorité.

## Déployer

Une seule fois, après le premier push : activer Pages en mode « GitHub Actions ».
```bash
gh api -X POST repos/<owner>/edge-catalogue/pages -f build_type=workflow
```

## Tester en local

```bash
OWNER=<owner> GITHUB_TOKEN=$(gh auth token) python3 build.py
python3 -m http.server -d _site 8080
```
Aperçu visuel uniquement : ce serveur n'envoie pas le bon type MIME pour les `.crx`.
