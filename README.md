# edge-catalogue

Catalogue de mes extensions Edge, publié sur GitHub Pages. Il se reconstruit tout seul : une nouvelle extension n'a **rien à modifier ici**.

Le site contient :
- `index.html` : la page du catalogue (liens d'installation, versions précédentes, config Edge à copier) ;
- `update.xml` : un seul fichier de mise à jour pour toutes les extensions ;
- `crx/` et `icons/` : les fichiers récupérés depuis les releases.

## Inscrire une extension

Dans le repo de l'extension :
1. Ajouter le topic **`edge-extension`**.
2. Mettre dans `manifest.json` :
   `"update_url": "https://<owner>.github.io/edge-catalogue/update.xml"`
3. Créer une clé, la sauvegarder hors de GitHub, et l'envoyer en secret :
   ```bash
   openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out ~/.keys/edge/<nom>.pem
   gh secret set CRX_PRIVATE_KEY -R <owner>/<repo> < ~/.keys/edge/<nom>.pem
   ```
4. Ajouter `.github/workflows/release.yml` :
   ```yaml
   name: Release
   on:
     push:
       branches: [main]
     workflow_dispatch:
   permissions:
     contents: write
   jobs:
     release:
       uses: <owner>/edge-catalogue/.github/workflows/release-extension.yml@main
       with:
         directory: .        # dossier contenant manifest.json après le build
         node-version: ""    # ex. "23" pour installer Node avant le build
         build: ""           # ex. "npm ci && npm run build"
         exclude: |          # motifs exclus du CRX
           README.md
       secrets:
         CRX_PRIVATE_KEY: ${{ secrets.CRX_PRIVATE_KEY }}
         CATALOGUE_TOKEN: ${{ secrets.CATALOGUE_TOKEN }}
   ```

5. Ajouter `.github/workflows/check.yml`, le contrôle de version des PR vers `main` ([check-version.yml](.github/workflows/check-version.yml), règles dans [tools/check_version.py](tools/check_version.py)) :
   ```yaml
   name: Contrôle
   on:
     pull_request:
       branches: [main]
       types: [opened, synchronize, reopened, labeled, unlabeled]
   permissions:
     contents: read
   jobs:
     version:
       uses: <owner>/edge-catalogue/.github/workflows/check-version.yml@main
       with:
         version-file: manifest.json   # ou src/manifest.json, package.json
   ```
   Il bloque la PR si la version ne dépasse pas celle de `main` et la dernière release, sauf avec le label `sans-release` (version alors inchangée). Mode d'emploi côté extension : `VERSIONING.md`.

Publier = augmenter `version` dans la PR, puis merger sur `main`. Le workflow partagé ([release-extension.yml](.github/workflows/release-extension.yml)) fait le build, signe le CRX ([tools/pack_crx.py](tools/pack_crx.py)), crée la release `vX.Y.Z` puis prévient le catalogue. Si la version du manifest n'est pas supérieure à la dernière release, il ne fait rien.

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

## Modifier la page

La page est dans `site/` : `index.html` (structure, textes, doc de configuration de Edge, modèles `<template>` des cartes), `catalogue.js` (affichage des cartes, script de stratégie) et `style.css`. `build.py` ne fait que collecter les données : il copie `site/` et remplace dans `index.html` les repères `__TITLE__` et `__CATALOGUE__` (données JSON lues par `catalogue.js`).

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
