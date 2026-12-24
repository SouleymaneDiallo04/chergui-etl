-- La règle doit tenir en une seule ligne : sinon le CROSS JOIN multiplierait les jours.
select count(*) as n_lignes from {{ ref('chergui_rule') }} having count(*) <> 1
