# Tableau de bord Power BI

Le fichier `stocks_ventes.pbix` se place dans ce dossier. Il lit uniquement les vues du schéma
`bi`, avec le compte PostgreSQL **`bi_reader`** (lecture seule).

## 1. Connexion

1. Lancer l'application : `docker compose up -d` (PostgreSQL est publié sur `127.0.0.1:5440`,
   réglable avec `DB_PORT` dans `.env`).
2. Power BI Desktop → **Obtenir des données** → **Base de données PostgreSQL**.
   - Serveur : `localhost:5440`
   - Base : `stocks_ventes`
   - Mode : **Importer**
   - Identifiants « Base de données » : `bi_reader` / valeur de `BI_READER_PASSWORD` dans `.env`
3. Cocher les 6 vues du schéma `bi` :
   `dim_date`, `dim_produit`, `dim_client`, `fait_ventes`, `fait_stock_jour`, `fait_previsions`.

> Si Power BI demande un chiffrement SSL : décocher « Chiffrer les connexions » (base locale).

## 2. Relations (vue Modèle)

| De (plusieurs)                 | Vers (un)                 |
|--------------------------------|---------------------------|
| `fait_ventes[date]`            | `dim_date[date]`          |
| `fait_ventes[produit_id]`      | `dim_produit[produit_id]` |
| `fait_ventes[client_id]`       | `dim_client[client_id]`   |
| `fait_stock_jour[date]`        | `dim_date[date]`          |
| `fait_stock_jour[produit_id]`  | `dim_produit[produit_id]` |
| `fait_previsions[semaine]`     | `dim_date[date]`          |
| `fait_previsions[produit_id]`  | `dim_produit[produit_id]` |

Marquer `dim_date` comme table de dates (colonne `date`).

## 3. Mesures DAX

```DAX
CA = SUMX(fait_ventes, fait_ventes[quantite] * fait_ventes[prix_unitaire])
Marge = [CA] - SUMX(fait_ventes, fait_ventes[quantite] * fait_ventes[cout_unitaire])
Taux de marge = DIVIDE([Marge], [CA])
Commandes = CALCULATE(DISTINCTCOUNT(fait_ventes[commande_id]), fait_ventes[type_commande] = "VENTE")
Panier moyen = DIVIDE(CALCULATE([CA], fait_ventes[type_commande] = "VENTE"), [Commandes])

-- Stock : valeur au dernier jour de la période filtrée
Valeur du stock =
    CALCULATE(SUM(fait_stock_jour[valeur_stock]), LASTDATE(dim_date[date]))
Valeur moyenne du stock =
    AVERAGEX(VALUES(dim_date[date]), CALCULATE(SUM(fait_stock_jour[valeur_stock])))
Coût des ventes = SUMX(fait_ventes, fait_ventes[quantite] * fait_ventes[cout_unitaire])
Taux de rotation = DIVIDE([Coût des ventes], [Valeur moyenne du stock])
Produits en alerte = CALCULATE(COUNTROWS(dim_produit), dim_produit[en_alerte] = TRUE())

-- Prévisions (filtrer fait_previsions[horizon] = 1 pour comparer semaine par semaine)
Quantité prévue = SUM(fait_previsions[quantite_prevue])
Quantité réelle = SUM(fait_previsions[quantite_reelle])
MAE = AVERAGE(fait_previsions[erreur_absolue])
WAPE = DIVIDE(SUM(fait_previsions[erreur_absolue]), SUM(fait_previsions[quantite_reelle]))
```

## 4. Pages

| Page        | Visuels                                                                                  |
|-------------|------------------------------------------------------------------------------------------|
| Ventes      | Cartes CA, Marge, Taux de marge, Panier moyen ; courbe CA par `dim_date[annee_mois]` ; CA par pays |
| Stock       | Cartes Valeur du stock, Taux de rotation, Produits en alerte ; table des produits en alerte (`dim_produit`) |
| Prévisions  | Courbe réel / prévu par semaine (segment `version_modele`, `horizon` = 1) ; table WAPE par produit |

Ajouter sur chaque page une zone de texte : **« Stock, coûts d'achat et fournisseurs simulés
(graine fixe 2026) — ventes réelles Online Retail II, UCI, CC BY 4.0 »**.

## 5. Contrôle

Le CA de la carte **CA** (sans filtre) doit être égal au résultat de
[`sql/controle_ca.sql`](../sql/controle_ca.sql). Valeur attendue avec le jeu complet :
**18 926 266** (arrondi à l'unité).
