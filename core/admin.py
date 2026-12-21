from django.contrib import admin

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


class LectureSeuleMixin:
    """Historique : modifiable seulement par les règles métier (API et pages web)."""

    def has_add_permission(self, request, obj=None) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(Categorie)
class CategorieAdmin(admin.ModelAdmin):
    search_fields = ["nom"]


@admin.register(Fournisseur)
class FournisseurAdmin(admin.ModelAdmin):
    list_display = ["nom", "email", "delai_livraison_jours"]
    search_fields = ["nom"]


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ["code", "pays"]
    list_filter = ["pays"]
    search_fields = ["code"]


@admin.register(Produit)
class ProduitAdmin(admin.ModelAdmin):
    list_display = ["reference", "nom", "categorie", "fournisseur", "prix_vente", "stock", "seuil_alerte", "actif"]
    list_filter = ["categorie", "fournisseur", "actif"]
    search_fields = ["reference", "nom"]
    list_select_related = ["categorie", "fournisseur"]

    def get_queryset(self, request):
        return super().get_queryset(request).avec_stock()

    @admin.display(ordering="stock")
    def stock(self, produit: Produit) -> int:
        return produit.stock


class LigneCommandeInline(LectureSeuleMixin, admin.TabularInline):
    model = LigneCommande
    extra = 0
    raw_id_fields = ["produit"]


@admin.register(Commande)
class CommandeAdmin(LectureSeuleMixin, admin.ModelAdmin):
    list_display = ["id", "numero", "date", "client", "type", "statut"]
    list_filter = ["statut", "type"]
    search_fields = ["numero", "client__code"]
    date_hierarchy = "date"
    inlines = [LigneCommandeInline]
    show_full_result_count = False


@admin.register(MouvementStock)
class MouvementStockAdmin(LectureSeuleMixin, admin.ModelAdmin):
    list_display = ["date", "produit", "type", "quantite", "commande", "commentaire"]
    list_filter = ["type"]
    search_fields = ["produit__reference"]
    date_hierarchy = "date"
    list_select_related = ["produit"]
    show_full_result_count = False


@admin.register(Prevision)
class PrevisionAdmin(LectureSeuleMixin, admin.ModelAdmin):
    list_display = ["produit", "origine", "semaine", "horizon", "quantite_prevue", "version_modele"]
    list_filter = ["version_modele", "horizon"]
    search_fields = ["produit__reference"]
    list_select_related = ["produit"]
