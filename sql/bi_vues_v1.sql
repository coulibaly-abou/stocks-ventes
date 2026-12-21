-- Vues du schéma bi lues par Power BI (compte bi_reader).
-- Appliqué par la migration core/0003_vues_bi. Ne pas exécuter à la main :
-- pour changer une vue, créer bi_vues_v2.sql et une nouvelle migration.
-- Dates : converties en date locale Europe/Paris.

CREATE SCHEMA IF NOT EXISTS bi;

-- Calendrier : du premier jour de vente à 5 semaines après le dernier (pour les prévisions)
CREATE OR REPLACE VIEW bi.dim_date AS
SELECT
    d::date                                   AS date,
    EXTRACT(YEAR FROM d)::int                 AS annee,
    EXTRACT(QUARTER FROM d)::int              AS trimestre,
    EXTRACT(MONTH FROM d)::int                AS mois,
    TO_CHAR(d, 'YYYY-MM')                     AS annee_mois,
    EXTRACT(ISODOW FROM d)::int               AS jour_semaine,
    EXTRACT(WEEK FROM d)::int                 AS semaine_iso,
    DATE_TRUNC('week', d)::date               AS lundi_semaine
FROM GENERATE_SERIES(
    (SELECT MIN((date AT TIME ZONE 'Europe/Paris')::date) FROM core_commande),
    (SELECT MAX((date AT TIME ZONE 'Europe/Paris')::date) + 35 FROM core_commande),
    INTERVAL '1 day'
) AS d;

CREATE OR REPLACE VIEW bi.dim_produit AS
WITH stock AS (
    SELECT produit_id, SUM(quantite) AS stock_actuel
    FROM core_mouvementstock
    GROUP BY produit_id
)
SELECT
    p.id                                      AS produit_id,
    p.reference,
    p.nom,
    c.nom                                     AS categorie,
    f.nom                                     AS fournisseur,
    f.delai_livraison_jours,
    p.prix_vente,
    p.cout_achat,
    p.seuil_alerte,
    p.actif,
    COALESCE(s.stock_actuel, 0)               AS stock_actuel,
    COALESCE(s.stock_actuel, 0) * p.cout_achat AS valeur_stock,
    (p.actif AND COALESCE(s.stock_actuel, 0) <= p.seuil_alerte) AS en_alerte
FROM core_produit p
JOIN core_categorie c ON c.id = p.categorie_id
JOIN core_fournisseur f ON f.id = p.fournisseur_id
LEFT JOIN stock s ON s.produit_id = p.id;

-- client_id 0 = ventes sans client identifié
CREATE OR REPLACE VIEW bi.dim_client AS
SELECT id AS client_id, code, pays FROM core_client
UNION ALL
SELECT 0, 'INCONNU', 'Inconnu';

-- Une ligne par ligne de commande validée. Les retours (avoirs) ont une quantité négative,
-- donc SUM(quantite * prix_unitaire) donne le CA net des retours.
CREATE OR REPLACE VIEW bi.fait_ventes AS
SELECT
    l.id                                       AS ligne_id,
    c.id                                       AS commande_id,
    c.numero,
    (c.date AT TIME ZONE 'Europe/Paris')::date AS date,
    c.date                                     AS date_heure,
    COALESCE(c.client_id, 0)                   AS client_id,
    l.produit_id,
    c.type                                     AS type_commande,
    CASE WHEN c.type = 'RETOUR' THEN -l.quantite ELSE l.quantite END AS quantite,
    l.prix_unitaire,
    l.cout_unitaire
FROM core_lignecommande l
JOIN core_commande c ON c.id = l.commande_id
WHERE c.statut = 'VALIDEE';

-- Stock de fin de journée, pour chaque produit et chaque jour depuis son premier mouvement
CREATE OR REPLACE VIEW bi.fait_stock_jour AS
WITH variations AS (
    SELECT produit_id,
           (date AT TIME ZONE 'Europe/Paris')::date AS date,
           SUM(quantite) AS variation
    FROM core_mouvementstock
    GROUP BY 1, 2
),
bornes AS (
    SELECT produit_id, MIN(date) AS debut,
           (SELECT MAX((date AT TIME ZONE 'Europe/Paris')::date) FROM core_mouvementstock) AS fin
    FROM variations
    GROUP BY produit_id
),
jours AS (
    SELECT b.produit_id, d::date AS date
    FROM bornes b
    CROSS JOIN LATERAL GENERATE_SERIES(b.debut, b.fin, INTERVAL '1 day') AS d
)
SELECT
    j.date,
    j.produit_id,
    COALESCE(v.variation, 0) AS variation,
    SUM(COALESCE(v.variation, 0)) OVER (
        PARTITION BY j.produit_id ORDER BY j.date
    ) AS stock_fin_jour,
    SUM(COALESCE(v.variation, 0)) OVER (
        PARTITION BY j.produit_id ORDER BY j.date
    ) * p.cout_achat AS valeur_stock
FROM jours j
JOIN core_produit p ON p.id = j.produit_id
LEFT JOIN variations v ON v.produit_id = j.produit_id AND v.date = j.date;

-- Prévisions comparées aux ventes réelles de la semaine (ventes brutes, hors retours).
-- quantite_reelle est NULL pour les semaines futures.
CREATE OR REPLACE VIEW bi.fait_previsions AS
WITH reel AS (
    SELECT l.produit_id,
           DATE_TRUNC('week', (c.date AT TIME ZONE 'Europe/Paris'))::date AS semaine,
           SUM(l.quantite) AS quantite
    FROM core_lignecommande l
    JOIN core_commande c ON c.id = l.commande_id
    WHERE c.statut = 'VALIDEE' AND c.type = 'VENTE'
    GROUP BY 1, 2
),
derniere_semaine AS (
    SELECT DATE_TRUNC('week', MAX(c.date AT TIME ZONE 'Europe/Paris'))::date AS semaine
    FROM core_commande c
    WHERE c.statut = 'VALIDEE'
)
SELECT
    pr.id                AS prevision_id,
    pr.produit_id,
    pr.origine,
    pr.semaine,
    pr.horizon,
    pr.version_modele,
    pr.quantite_prevue,
    CASE WHEN pr.semaine <= ds.semaine THEN COALESCE(r.quantite, 0) END AS quantite_reelle,
    CASE WHEN pr.semaine <= ds.semaine
         THEN ABS(pr.quantite_prevue - COALESCE(r.quantite, 0)) END   AS erreur_absolue
FROM core_prevision pr
CROSS JOIN derniere_semaine ds
LEFT JOIN reel r ON r.produit_id = pr.produit_id AND r.semaine = pr.semaine;
