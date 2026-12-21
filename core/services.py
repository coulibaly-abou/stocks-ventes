"""Règles métier : toute écriture qui touche au stock passe par ce module.

Le stock d'un produit est la somme de ses mouvements. Pour qu'aucune vente simultanée ne
prenne le même article, la validation verrouille les produits (select_for_update), toujours
dans le même ordre (par id) pour éviter les interblocages.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum

from .models import Client, Commande, LigneCommande, MouvementStock, Produit

TypeMouvement = MouvementStock.Type
Statut = Commande.Statut


@dataclass(frozen=True)
class LigneDemandee:
    produit_id: int
    quantite: int


def stocks(produit_ids: Iterable[int]) -> dict[int, int]:
    """Stock actuel de chaque produit demandé (0 s'il n'a aucun mouvement)."""
    ids = list(produit_ids)
    totaux = (
        MouvementStock.objects.filter(produit_id__in=ids)
        .values("produit_id")
        .annotate(total=Sum("quantite"))
    )
    resultat = dict.fromkeys(ids, 0)
    resultat.update({ligne["produit_id"]: ligne["total"] for ligne in totaux})
    return resultat


def _verrouiller_produits(produit_ids: Iterable[int]) -> dict[int, Produit]:
    produits = Produit.objects.select_for_update().filter(pk__in=set(produit_ids)).order_by("pk")
    return {produit.pk: produit for produit in produits}


def _controler_disponibilite(
    quantites: Counter, produits: dict[int, Produit], stock: dict[int, int]
) -> None:
    erreurs = []
    for produit_id, quantite in quantites.items():
        produit = produits.get(produit_id)
        if produit is None:
            erreurs.append(f"Produit {produit_id} introuvable.")
        elif not produit.actif:
            erreurs.append(f"{produit.reference} n'est plus en vente.")
        elif quantite > stock[produit_id]:
            erreurs.append(
                f"Stock insuffisant pour {produit.reference} : "
                f"{stock[produit_id]} disponible(s), {quantite} demandé(s)."
            )
    if erreurs:
        raise ValidationError(erreurs)


def _quantites_par_produit(lignes: Sequence[LigneDemandee]) -> Counter:
    if not lignes:
        raise ValidationError("Une commande doit contenir au moins une ligne.")
    if any(ligne.quantite < 1 for ligne in lignes):
        raise ValidationError("Chaque quantité doit être d'au moins 1.")
    quantites = Counter()
    for ligne in lignes:
        quantites[ligne.produit_id] += ligne.quantite
    return quantites


@transaction.atomic
def creer_commande(
    lignes: Sequence[LigneDemandee], client_id: int | None = None, utilisateur=None
) -> Commande:
    """Crée une commande en brouillon. Refusée tout de suite si le stock est insuffisant."""
    quantites = _quantites_par_produit(lignes)
    if client_id is not None and not Client.objects.filter(pk=client_id).exists():
        raise ValidationError(f"Client {client_id} introuvable.")
    produits = Produit.objects.in_bulk(list(quantites))
    _controler_disponibilite(quantites, produits, stocks(quantites))

    commande = Commande.objects.create(client_id=client_id, cree_par=utilisateur)
    LigneCommande.objects.bulk_create(
        LigneCommande(
            commande=commande,
            produit_id=ligne.produit_id,
            quantite=ligne.quantite,
            prix_unitaire=produits[ligne.produit_id].prix_vente,
            cout_unitaire=produits[ligne.produit_id].cout_achat,
        )
        for ligne in lignes
    )
    return commande


def _verrouiller_commande(commande_id: int) -> Commande:
    try:
        return Commande.objects.select_for_update().get(pk=commande_id)
    except Commande.DoesNotExist as erreur:
        raise ValidationError(f"Commande {commande_id} introuvable.") from erreur


@transaction.atomic
def valider_commande(commande_id: int) -> Commande:
    """Contrôle le stock sous verrou, fige les prix et sort les quantités du stock."""
    commande = _verrouiller_commande(commande_id)
    if commande.statut != Statut.BROUILLON or commande.type != Commande.Type.VENTE:
        raise ValidationError("Seule une commande de vente en brouillon peut être validée.")

    lignes = list(commande.lignes.all())
    quantites = Counter()
    for ligne in lignes:
        quantites[ligne.produit_id] += ligne.quantite
    produits = _verrouiller_produits(quantites)
    _controler_disponibilite(quantites, produits, stocks(quantites))

    for ligne in lignes:
        ligne.prix_unitaire = produits[ligne.produit_id].prix_vente
        ligne.cout_unitaire = produits[ligne.produit_id].cout_achat
    LigneCommande.objects.bulk_update(lignes, ["prix_unitaire", "cout_unitaire"])
    MouvementStock.objects.bulk_create(
        MouvementStock(
            produit_id=ligne.produit_id,
            type=TypeMouvement.SORTIE,
            quantite=-ligne.quantite,
            commande=commande,
            commentaire=f"Validation commande {commande.pk}",
        )
        for ligne in lignes
    )
    commande.statut = Statut.VALIDEE
    commande.save(update_fields=["statut"])
    return commande


@transaction.atomic
def annuler_commande(commande_id: int) -> Commande:
    """Annule un brouillon, ou une commande validée en remettant ses quantités en stock."""
    commande = _verrouiller_commande(commande_id)
    if commande.statut == Statut.ANNULEE:
        raise ValidationError("Cette commande est déjà annulée.")
    if commande.type != Commande.Type.VENTE:
        raise ValidationError("Un retour ne s'annule pas.")

    if commande.statut == Statut.VALIDEE:
        lignes = list(commande.lignes.all())
        _verrouiller_produits(ligne.produit_id for ligne in lignes)
        MouvementStock.objects.bulk_create(
            MouvementStock(
                produit_id=ligne.produit_id,
                type=TypeMouvement.RETOUR,
                quantite=ligne.quantite,
                commande=commande,
                commentaire=f"Annulation commande {commande.pk}",
            )
            for ligne in lignes
        )
    commande.statut = Statut.ANNULEE
    commande.save(update_fields=["statut"])
    return commande


@transaction.atomic
def enregistrer_mouvement(
    produit_id: int,
    type_mouvement: str,
    quantite: int | None = None,
    commentaire: str = "",
    stock_compte: int | None = None,
) -> MouvementStock:
    """Réception (ENTREE), sortie hors vente (SORTIE), retour client (RETOUR) ou inventaire.

    Pour un AJUSTEMENT, on donne le stock compté ; l'écart avec le stock théorique est
    enregistré.
    """
    produits = _verrouiller_produits([produit_id])
    if produit_id not in produits:
        raise ValidationError(f"Produit {produit_id} introuvable.")
    stock = stocks([produit_id])[produit_id]

    if type_mouvement == TypeMouvement.AJUSTEMENT:
        if stock_compte is None or stock_compte < 0:
            raise ValidationError("Un inventaire demande un stock compté positif ou nul.")
        variation = stock_compte - stock
        if variation == 0:
            raise ValidationError("Le stock compté est égal au stock actuel : rien à ajuster.")
    elif type_mouvement in (TypeMouvement.ENTREE, TypeMouvement.RETOUR, TypeMouvement.SORTIE):
        if quantite is None or quantite < 1:
            raise ValidationError("La quantité doit être d'au moins 1.")
        if type_mouvement == TypeMouvement.SORTIE and quantite > stock:
            raise ValidationError(
                f"Stock insuffisant : {stock} disponible(s), {quantite} demandé(s)."
            )
        variation = -quantite if type_mouvement == TypeMouvement.SORTIE else quantite
    else:
        raise ValidationError(f"Type de mouvement inconnu : {type_mouvement}.")

    return MouvementStock.objects.create(
        produit_id=produit_id,
        type=type_mouvement,
        quantite=variation,
        commentaire=commentaire,
    )
