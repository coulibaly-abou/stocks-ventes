-- Requête de contrôle : le CA affiché par Power BI doit être égal à ces valeurs.
-- À lancer avec le compte bi_reader (lecture seule) ou le compte de l'application.

-- 1. CA, coût et marge sur toute la période (retours déduits)
SELECT
    ROUND(SUM(quantite * prix_unitaire), 2)                               AS ca,
    ROUND(SUM(quantite * cout_unitaire), 2)                               AS cout,
    ROUND(SUM(quantite * (prix_unitaire - cout_unitaire)), 2)             AS marge,
    ROUND(SUM(quantite * (prix_unitaire - cout_unitaire))
          / NULLIF(SUM(quantite * prix_unitaire), 0), 4)                  AS taux_marge
FROM bi.fait_ventes;

-- 2. CA par mois (à comparer au visuel « évolution mensuelle »)
SELECT TO_CHAR(date, 'YYYY-MM') AS mois, ROUND(SUM(quantite * prix_unitaire), 2) AS ca
FROM bi.fait_ventes
GROUP BY 1
ORDER BY 1;
