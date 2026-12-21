from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from . import services
from .models import (
    Categorie,
    Client,
    Commande,
    Fournisseur,
    LigneCommande,
    MouvementStock,
    Prevision,
    Produit,
)
from .services import LigneDemandee


def appeler_service(fonction, *args, **kwargs):
    """Traduit les erreurs métier (ValidationError Django) en erreurs 400 de l'API."""
    try:
        return fonction(*args, **kwargs)
    except DjangoValidationError as erreur:
        raise serializers.ValidationError({"detail": erreur.messages}) from erreur


class CategorieSerializer(serializers.ModelSerializer):
    class Meta:
        model = Categorie
        fields = ["id", "nom"]


class FournisseurSerializer(serializers.ModelSerializer):
    class Meta:
        model = Fournisseur
        fields = ["id", "nom", "email", "delai_livraison_jours"]


class ClientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Client
        fields = ["id", "code", "pays"]


class ProduitSerializer(serializers.ModelSerializer):
    categorie_nom = serializers.CharField(source="categorie.nom", read_only=True)
    fournisseur_nom = serializers.CharField(source="fournisseur.nom", read_only=True)
    stock = serializers.SerializerMethodField()
    en_alerte = serializers.SerializerMethodField()

    class Meta:
        model = Produit
        fields = [
            "id",
            "reference",
            "nom",
            "categorie",
            "categorie_nom",
            "fournisseur",
            "fournisseur_nom",
            "prix_vente",
            "cout_achat",
            "seuil_alerte",
            "actif",
            "stock",
            "en_alerte",
        ]
        extra_kwargs = {
            "prix_vente": {"min_value": Decimal("0.01")},
            "cout_achat": {"min_value": Decimal("0.01")},
        }

    def get_stock(self, produit: Produit) -> int:
        # Annoté par Produit.objects.avec_stock() dans les listes ; calculé sinon.
        stock = getattr(produit, "stock", None)
        return produit.stock_actuel() if stock is None else stock

    def get_en_alerte(self, produit: Produit) -> bool:
        return self.get_stock(produit) <= produit.seuil_alerte


class LigneCommandeSerializer(serializers.ModelSerializer):
    reference = serializers.CharField(source="produit.reference", read_only=True)
    quantite = serializers.IntegerField(min_value=1)
    montant = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = LigneCommande
        fields = ["id", "produit", "reference", "quantite", "prix_unitaire", "cout_unitaire", "montant"]
        read_only_fields = ["prix_unitaire", "cout_unitaire"]


class CommandeSerializer(serializers.ModelSerializer):
    lignes = LigneCommandeSerializer(many=True)
    total = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = Commande
        fields = ["id", "numero", "client", "date", "statut", "type", "lignes", "total"]
        read_only_fields = ["numero", "date", "statut", "type"]

    def validate_lignes(self, lignes: list) -> list:
        if not lignes:
            raise serializers.ValidationError("Une commande doit contenir au moins une ligne.")
        return lignes

    def create(self, validated_data: dict) -> Commande:
        lignes = [LigneDemandee(l["produit"].pk, l["quantite"]) for l in validated_data["lignes"]]
        client = validated_data.get("client")
        commande = appeler_service(
            services.creer_commande,
            lignes,
            client_id=client.pk if client else None,
            utilisateur=self.context["request"].user,
        )
        return Commande.objects.prefetch_related("lignes__produit").get(pk=commande.pk)


class MouvementStockSerializer(serializers.ModelSerializer):
    reference = serializers.CharField(source="produit.reference", read_only=True)
    quantite = serializers.IntegerField(
        required=False, help_text="Entrée, sortie, retour : quantité >= 1."
    )
    stock_compte = serializers.IntegerField(
        write_only=True, required=False, min_value=0, help_text="Ajustement : stock compté."
    )

    class Meta:
        model = MouvementStock
        fields = [
            "id",
            "produit",
            "reference",
            "type",
            "quantite",
            "stock_compte",
            "date",
            "commande",
            "commentaire",
        ]
        read_only_fields = ["date", "commande"]

    def create(self, validated_data: dict) -> MouvementStock:
        return appeler_service(
            services.enregistrer_mouvement,
            validated_data["produit"].pk,
            validated_data["type"],
            quantite=validated_data.get("quantite"),
            commentaire=validated_data.get("commentaire", ""),
            stock_compte=validated_data.get("stock_compte"),
        )


class PrevisionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Prevision
        fields = ["semaine", "horizon", "quantite_prevue", "version_modele", "origine", "date_calcul"]
