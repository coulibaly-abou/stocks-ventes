# Stocks et ventes — gestion, API, BI et prévision

Application Django de gestion des stocks et des ventes d'un e-commerce, avec :

- une **API REST** (Django REST Framework) et une interface web avec connexion ;
- des **vues SQL dans un schéma `bi`** pour Power BI, lues par un compte en lecture seule `bi_reader` ;
- une **prévision hebdomadaire des ventes** (LightGBM comparé à une moyenne mobile de 4 semaines).

> ⚠️ **Données en partie simulées.** Les ventes, retours, clients et prix de vente
> viennent du jeu réel *Online Retail II*. Les **stocks** (réceptions fournisseurs),
> les **coûts d'achat**, les **fournisseurs**, les **délais** et les **catégories**
> sont **simulés** avec une graine fixe (voir [Hypothèses de simulation](#hypothèses-de-simulation)).
> Les marges et la valeur du stock sont donc illustratives.

## 1. Problème

Un commerçant en ligne doit répondre à trois questions :

1. **Que puis-je vendre ?** Le stock doit rester juste, même si deux vendeurs valident en même temps.
2. **Quoi recommander, et quand ?** Il faut une alerte sous le seuil et une quantité de réapprovisionnement.
3. **Comment va l'activité ?** Il faut le chiffre d'affaires, la marge, la rotation et la qualité des prévisions dans Power BI.

## 2. Architecture

```
            Online Retail II (xlsx)          seed=2026
                    │                           │
                    ▼                           ▼
   manage.py import_ventes ── nettoyage ──► simulation stock/coûts
                    │  (COPY PostgreSQL)
                    ▼
 ┌──────────────── PostgreSQL 17 (service db) ────────────────┐
 │ schéma public : core_produit, core_commande,               │
 │   core_lignecommande, core_mouvementstock, core_prevision… │
 │ schéma bi (migrations RunSQL) : dim_date, dim_produit,     │
 │   dim_client, fait_ventes, fait_stock_jour, fait_previsions│
 └───────▲──────────────────────▲─────────────────▲───────────┘
         │ ORM / transactions   │ lecture         │ SELECT seul (bi_reader)
 ┌───────┴────────┐     ┌───────┴────────┐   ┌────┴──────┐
 │ Django + DRF   │     │ ml/train.py    │   │ Power BI  │
 │ (service web)  │◄────│ model_v1.joblib│   │  (.pbix)  │
 │ API + pages    │     └────────────────┘   └───────────┘
 └────────────────┘  generer_previsions → core_prevision
```

| Dossier | Contenu |
|---|---|
| `config/` | Réglages Django (lus depuis `.env`), routes |
| `core/` | Modèles, services métier, API, pages, admin |
| `core/management/commands/` | `import_ventes`, `charger_demo`, `generer_previsions`, `configurer_bi_reader` |
| `ml/` | Variables (`features.py`), entraînement (`train.py`), modèle `models/model_v1.joblib` |
| `sql/` | Vues `bi` (exécutées par les migrations) et `controle_ca.sql` |
| `powerbi/` | Guide de connexion, relations, mesures DAX, pages |
| `tests/` | Tests pytest (règles métier, concurrence, API, vues BI, ML, commandes) |
| `docker/` | Script de démarrage du conteneur |

### Règles métier

- **Le stock n'est jamais stocké** : c'est la somme signée des `MouvementStock` (ENTREE +, SORTIE −, RETOUR +, AJUSTEMENT ±).
- **Créer une commande** donne un `BROUILLON` avec les prix du produit. Le stock est vérifié mais pas encore réservé.
- **Valider une commande** se fait dans `transaction.atomic()` avec `select_for_update()` sur la commande et sur ses produits, verrouillés dans l'ordre des id pour éviter les interblocages. Le stock est revérifié, puis une SORTIE est créée par ligne. Si le stock manque, la commande est refusée et **rien n'est écrit**.
- **Annuler une commande validée** crée des mouvements RETOUR, ce qui **remet les quantités en stock**.
- **Contraintes en base** : prix > 0, quantités > 0, signe du mouvement cohérent avec son type, une prévision unique par (produit, origine, horizon, version), etc.
- **Rôles** (groupes Django) : `Gestionnaire` a tout ; `Vendeur` lit le catalogue et gère clients et commandes ; `Direction` a les exports CSV.

## 3. Lancer le projet

Prérequis : Docker Desktop.

```bash
cp .env.example .env          # puis remplacer chaque "a-changer" par une vraie valeur
docker compose up -d --build  # migrations, vues bi, rôle bi_reader et fichiers statiques au démarrage
docker compose exec web python manage.py charger_demo
```

Ensuite, ouvrir <http://127.0.0.1:8100> (port `WEB_PORT`) et se connecter avec
`gestionnaire`, `vendeur`, `direction` ou `admin`. Le mot de passe est celui de `DEMO_PASSWORD` dans `.env`.

`charger_demo` crée les comptes et importe l'extrait versionné
`data/demo/online_retail_ii_extrait.csv.gz` (les 100 produits les plus vendus, 154 208 lignes).
Il calcule ensuite les prévisions.

**Jeu complet** (1 M de lignes, environ 5 min) :

```bash
# télécharge le xlsx UCI dans data/raw/ (une seule fois)
docker compose exec web python manage.py import_ventes --telecharger --remplacer
# ensuite (ou directement si data/raw/online_retail_II.xlsx est déjà présent) :
docker compose exec web python manage.py charger_demo --complet
```

**Ré-entraîner le modèle** (sur la base complète) :

```bash
docker compose exec web python -m ml.train
docker compose exec web python manage.py generer_previsions
```

**Tests** (environ 90 tests, couverture d'environ 92 % sur `core` et `ml`) :

```bash
docker compose run --rm -e SKIP_MIGRATIONS=1 web pytest --cov=core --cov=ml
```

Les mêmes tests tournent sur GitHub Actions (`.github/workflows/tests.yml`) avec PostgreSQL 17 et un seuil de couverture de 80 %.

### Secrets

Aucun mot de passe n'est versionné. `.env` est ignoré par git et `.env.example` ne contient que des valeurs `a-changer`.
Le rôle `bi_reader` est créé sans connexion (`NOLOGIN`) par une migration. Son mot de passe vient de `BI_READER_PASSWORD`,
appliqué à chaque démarrage par `configurer_bi_reader`.
Les ports ne sont ouverts que sur `127.0.0.1`.

## 4. API

Il faut être authentifié (session ou Basic). La pagination est de 50 éléments.

| Méthode | Route | Rôle | Description |
|---|---|---|---|
| GET/POST | `/api/produits/` | lecture G, V · écriture G | Catalogue avec `stock` et `en_alerte`, filtres `?q=` et `?categorie=` |
| GET/PUT/PATCH/DELETE | `/api/produits/{id}/` | idem | Suppression refusée (409) s'il existe un historique |
| GET/POST | `/api/commandes/` | G, V | Création en brouillon, filtre `?statut=` |
| POST | `/api/commandes/{id}/valider/` | G, V | Validation atomique, 400 si le stock est insuffisant |
| POST | `/api/commandes/{id}/annuler/` | G, V | Remise en stock si la commande était validée |
| GET | `/api/alertes/` | G, V | Produits actifs avec stock ≤ seuil |
| GET | `/api/previsions/{produit_id}/` | G | 4 semaines prévues et quantité à commander |
| GET/POST | `/api/mouvements/` | G | Entrées, sorties, ajustements (avec `stock_compte` pour un inventaire) |
| GET/POST | `/api/categories/`, `/api/fournisseurs/`, `/api/clients/` | G (clients : G, V) | Référentiels |
| GET | `/api/export/ventes.csv`, `/api/export/stock.csv` | G, Direction | Exports CSV (séparateur `;`) |

Exemple :

```bash
curl -u vendeur:$DEMO_PASSWORD -H "Content-Type: application/json" \
  -d '{"client": null, "lignes": [{"produit": 1, "quantite": 3}]}' \
  http://127.0.0.1:8100/api/commandes/
curl -u vendeur:$DEMO_PASSWORD -X POST http://127.0.0.1:8100/api/commandes/1/valider/
```

**Réapprovisionnement** : quantité = ⌈ demande hebdo prévue / 7 × (délai fournisseur + 28 j) + seuil − stock ⌉, et jamais moins de 0.

## 5. Données

Source : **Online Retail II**, UCI Machine Learning Repository, Daqing Chen (2019),
<https://doi.org/10.24432/C5CG6D>, licence **CC BY 4.0**. Il couvre les ventes d'un détaillant britannique en ligne
de décembre 2009 à décembre 2011. Le fichier brut n'est pas versionné (`data/raw/`).

### Nettoyage (jeu complet)

| Étape | Lignes |
|---|---:|
| Lues (2 feuilles) | 1 067 371 |
| Doublons exacts retirés | − 34 335 |
| Factures « A » (ajustements de dette) | − 6 |
| Codes non-produit (POST, M, DOT, BANK CHARGES…, motif `^\d{5}[A-Z]{0,2}$`) | − 5 974 |
| Prix ≤ 0 | − 5 928 |
| **Conservées** | **1 021 128** |

Les factures « C » deviennent des commandes de type **RETOUR** (quantité en valeur absolue, mouvement RETOUR).
Le résultat compte 4 721 produits, 5 875 clients (plus « INCONNU » pour les lignes sans client) et 46 921 factures.
Les dates sont en Europe/London, stockées en UTC.

### Hypothèses de simulation

Graine `2026`. Chaque produit a son propre générateur `default_rng([2026, crc32(reference)])`, ce qui rend les résultats reproductibles quel que soit l'ordre d'import.

- **Fournisseurs** : 8 fictifs, avec des délais de 3, 5, 7, 10, 14, 14, 21 et 28 jours.
- **Catégories** : déduites de mots-clés de la description (bougie, sac, carte…), « Divers » par défaut.
- **Coût d'achat** : prix de vente médian × uniforme(0,45 ; 0,70).
- **Stock** : politique hebdomadaire (seuil, cible).
  - seuil = ⌈ demande moyenne × délai / 7 ⌉ et cible = seuil + 4 semaines de demande ;
  - commande livrée au plus tôt la semaine suivante ;
  - réception d'urgence si les ventes de la semaine dépassent le stock, si bien que le stock n'est jamais négatif.
  - Cela donne 81 233 réceptions simulées.
- **Produit actif** : vendu au cours des 90 derniers jours du jeu.

## 6. Prévision

- **Cible** : quantité nette vendue par produit et par semaine (lundi), à 1, 2, 3 et 4 semaines.
- **Périmètre** : les 50 produits les plus vendus avant la période de validation.
- **Découpage par date** : entraînement avant le 2011-06-06, validation du 2011-06-06 au 2011-09-04, **test du 2011-09-05 au 2011-12-04**.
  La semaine partielle du 2011-12-05 est exclue.
- **Variables** : référence (catégorielle), horizon, retards 0 à 7, moyennes sur 4, 8 et 12 semaines, écart-type sur 4 semaines, même semaine l'an passé, semaine et mois.
- **Choix** : l'objectif (`l1` ou `tweedie`) et le nombre d'arbres sont choisis sur la validation. Le modèle est ensuite ré-entraîné sur entraînement et validation, puis évalué **une seule fois** sur le test.

| Test (2 600 prévisions) | MAE | WAPE |
|---|---:|---:|
| Référence : moyenne mobile 4 semaines | 214,5 | 57,1 % |
| **LightGBM (`l1`, 81 arbres)** | **191,4** | **51,0 %** |

LightGBM bat la référence à chaque horizon (WAPE de 50,8 à 51,4 % contre 56,1 à 58,5 %).
Il est donc **retenu** (`"retenu": true` dans `ml/models/rapport_v1.json`). Sinon, `generer_previsions` aurait utilisé la moyenne 4 semaines.
Pour les produits hors des 50, la prévision reste la moyenne 4 semaines. La même comparaison se recalcule dans Power BI depuis `bi.fait_previsions`.

## 7. Power BI

Voir [`powerbi/README.md`](powerbi/README.md) : connexion PostgreSQL `127.0.0.1:5440` avec `bi_reader`, relations, mesures DAX (CA, Marge, Taux de marge…) et pages.
**Contrôle** : la carte CA doit afficher le résultat de `sql/controle_ca.sql`, soit **18 926 266** sur le jeu complet. L'égalité est vérifiée par un test automatique sur un jeu réduit.

## 8. Limites

- **Stocks, coûts, fournisseurs et catégories sont simulés.** Les marges et ruptures ne décrivent pas le vrai commerçant.
- **Erreur de prévision élevée** (WAPE d'environ 51 %) : ventes très irrégulières, grosses commandes de grossistes, et pas de promotions ni de prix futurs. Le gain sur la référence est réel mais modeste (environ 11 %).
- Le modèle ne couvre que 50 produits, et ses prévisions s'arrêtent après la fin des données (décembre 2011).
- Les vues `bi` dépendent des tables `core`. Une migration qui change ces tables doit recréer les vues.
- `fait_stock_jour` est une vue calculée (environ 3 M de lignes sur le jeu complet). En import Power BI cela suffit ; au-delà, il faudrait une vue matérialisée.
- L'interface web est volontairement simple (rendu serveur, sans JavaScript).

## 9. Reste à livrer

- [ ] `powerbi/stocks_ventes.pbix` et captures d'écran (`docs/captures/`)
- [ ] courte vidéo du parcours : commande → validation → alerte → prévision → rapport
