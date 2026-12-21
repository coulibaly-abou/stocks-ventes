"""API REST (Django REST Framework)."""

import csv

from django.db.models import ProtectedError
from django.http import StreamingHttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from . import services
from .models import Categorie, Client, Commande, Fournisseur, LigneCommande, MouvementStock, Produit
from .permissions import DIRECTION, GESTIONNAIRE, VENDEUR, ParRole, a_un_role
from .reappro import calculer_reappro
from .serializers import (
    CategorieSerializer,
    ClientSerializer,
    CommandeSerializer,
    FournisseurSerializer,
    MouvementStockSerializer,
    PrevisionSerializer,
    ProduitSerializer,
    appeler_service,
)

TOUS_LES_ROLES_METIER = (GESTIONNAIRE, VENDEUR)


class RoleMixin:
    permission_classes = [IsAuthenticated, ParRole]
    roles_lecture = TOUS_LES_ROLES_METIER
    roles_ecriture = (GESTIONNAIRE,)


class SuppressionProtegeeMixin:
    """Renvoie 409 au lieu d'une erreur 500 quand l'objet est encore utilisé."""

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response(
                {"detail": "Suppression impossible : cet élément est encore utilisé."},
                status=status.HTTP_409_CONFLICT,
            )


class CategorieViewSet(RoleMixin, SuppressionProtegeeMixin, viewsets.ModelViewSet):
    queryset = Categorie.objects.all()
    serializer_class = CategorieSerializer


class FournisseurViewSet(RoleMixin, SuppressionProtegeeMixin, viewsets.ModelViewSet):
    queryset = Fournisseur.objects.all()
    serializer_class = FournisseurSerializer


class ClientViewSet(RoleMixin, SuppressionProtegeeMixin, viewsets.ModelViewSet):
    queryset = Client.objects.all()
    serializer_class = ClientSerializer
    roles_ecriture = TOUS_LES_ROLES_METIER


class ProduitViewSet(RoleMixin, SuppressionProtegeeMixin, viewsets.ModelViewSet):
    serializer_class = ProduitSerializer

    def get_queryset(self):
        produits = Produit.objects.avec_stock().select_related("categorie", "fournisseur")
        recherche = self.request.query_params.get("q")
        if recherche:
            produits = produits.filter(reference__icontains=recherche) | produits.filter(
                nom__icontains=recherche
            )
        categorie = self.request.query_params.get("categorie")
        if categorie:
            produits = produits.filter(categorie_id=categorie)
        return produits.order_by("reference")


class AlerteView(RoleMixin, ListAPIView):
    """Produits actifs dont le stock est inférieur ou égal au seuil de réapprovisionnement."""

    serializer_class = ProduitSerializer

    def get_queryset(self):
        return (
            Produit.objects.en_alerte()
            .select_related("categorie", "fournisseur")
            .order_by("stock", "reference")
        )


class CreationLectureViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Historique : on crée et on consulte, mais on ne modifie ni ne supprime."""


class CommandeViewSet(RoleMixin, CreationLectureViewSet):
    serializer_class = CommandeSerializer
    roles_ecriture = TOUS_LES_ROLES_METIER

    def get_queryset(self):
        commandes = Commande.objects.prefetch_related("lignes__produit")
        statut = self.request.query_params.get("statut")
        if statut:
            commandes = commandes.filter(statut=statut.upper())
        return commandes

    def _transition(self, fonction, pk: str) -> Response:
        commande = get_object_or_404(Commande, pk=pk)
        appeler_service(fonction, commande.pk)
        commande = self.get_queryset().get(pk=commande.pk)
        return Response(self.get_serializer(commande).data)

    @action(detail=True, methods=["post"])
    def valider(self, request, pk=None) -> Response:
        return self._transition(services.valider_commande, pk)

    @action(detail=True, methods=["post"])
    def annuler(self, request, pk=None) -> Response:
        return self._transition(services.annuler_commande, pk)


class MouvementStockViewSet(RoleMixin, CreationLectureViewSet):
    queryset = MouvementStock.objects.select_related("produit")
    serializer_class = MouvementStockSerializer
    roles_lecture = (GESTIONNAIRE,)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def previsions_produit(request, produit_id: int) -> Response:
    """Prévision sur 4 semaines et quantité proposée à la commande fournisseur."""
    if not a_un_role(request.user, GESTIONNAIRE):
        return Response({"detail": ParRole.message}, status=status.HTTP_403_FORBIDDEN)
    produit = get_object_or_404(Produit.objects.select_related("fournisseur"), pk=produit_id)
    stock = services.stocks([produit.pk])[produit.pk]
    reappro = calculer_reappro(produit, stock)
    return Response(
        {
            "produit": produit.pk,
            "reference": produit.reference,
            "stock": stock,
            "seuil_alerte": produit.seuil_alerte,
            "delai_livraison_jours": produit.fournisseur.delai_livraison_jours,
            "previsions": PrevisionSerializer(reappro.previsions, many=True).data,
            "demande_hebdo_prevue": reappro.demande_hebdo_prevue,
            "couverture_jours": reappro.couverture_jours,
            "quantite_a_commander": reappro.quantite_a_commander,
        }
    )


# --- Export CSV (bonus) -------------------------------------------------------------


class _Tampon:
    """Pseudo-fichier : csv.writer écrit une ligne, on la renvoie aussitôt."""

    def write(self, valeur: str) -> str:
        return valeur


def _reponse_csv(nom_fichier: str, entete: list[str], lignes) -> StreamingHttpResponse:
    ecrivain = csv.writer(_Tampon(), delimiter=";")
    contenu = (ecrivain.writerow(ligne) for ligne in _avec_entete(entete, lignes))
    reponse = StreamingHttpResponse(contenu, content_type="text/csv; charset=utf-8")
    reponse["Content-Disposition"] = f'attachment; filename="{nom_fichier}"'
    return reponse


def _avec_entete(entete: list[str], lignes):
    yield entete
    yield from lignes


def _peut_exporter(request) -> bool:
    return a_un_role(request.user, GESTIONNAIRE, DIRECTION)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def export_ventes(request):
    if not _peut_exporter(request):
        return Response({"detail": ParRole.message}, status=status.HTTP_403_FORBIDDEN)
    lignes = (
        LigneCommande.objects.filter(commande__statut=Commande.Statut.VALIDEE)
        .order_by("commande__date", "id")
        .values_list(
            "commande__numero",
            "commande__date",
            "commande__type",
            "commande__client__code",
            "commande__client__pays",
            "produit__reference",
            "quantite",
            "prix_unitaire",
            "cout_unitaire",
        )
        .iterator(chunk_size=5000)
    )
    entete = ["numero", "date", "type", "client", "pays", "reference", "quantite",
              "prix_unitaire", "cout_unitaire"]
    lignes_iso = (
        (num, date.isoformat(), typ, client, pays, ref, qte, prix, cout)
        for num, date, typ, client, pays, ref, qte, prix, cout in lignes
    )
    return _reponse_csv("ventes.csv", entete, lignes_iso)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def export_stock(request):
    if not _peut_exporter(request):
        return Response({"detail": ParRole.message}, status=status.HTTP_403_FORBIDDEN)
    lignes = (
        Produit.objects.avec_stock()
        .order_by("reference")
        .values_list("reference", "nom", "stock", "seuil_alerte", "cout_achat", "prix_vente")
        .iterator(chunk_size=2000)
    )
    entete = ["reference", "nom", "stock", "seuil_alerte", "cout_achat", "prix_vente"]
    return _reponse_csv("stock.csv", entete, lignes)
