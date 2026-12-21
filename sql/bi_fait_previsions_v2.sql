-- v2 de bi.fait_previsions (migration core/0005).
-- Correction : le « réel » n'est comparé que jusqu'à la dernière semaine COMPLÈTE. La semaine
-- du dernier jour de données est partielle (sauf si ce jour est un dimanche).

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
dernier_jour AS (
    SELECT MAX((date AT TIME ZONE 'Europe/Paris')::date) AS jour
    FROM core_commande
    WHERE statut = 'VALIDEE'
),
derniere_semaine AS (
    SELECT CASE WHEN EXTRACT(ISODOW FROM jour) = 7
                THEN DATE_TRUNC('week', jour)::date
                ELSE DATE_TRUNC('week', jour)::date - 7
           END AS semaine
    FROM dernier_jour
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
