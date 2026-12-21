from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("categories", views.CategorieViewSet)
router.register("fournisseurs", views.FournisseurViewSet)
router.register("clients", views.ClientViewSet)
router.register("produits", views.ProduitViewSet, basename="produit")
router.register("commandes", views.CommandeViewSet, basename="commande")
router.register("mouvements", views.MouvementStockViewSet)

urlpatterns = [
    path("alertes/", views.AlerteView.as_view(), name="alertes"),
    path("previsions/<int:produit_id>/", views.previsions_produit, name="previsions-produit"),
    path("export/ventes.csv", views.export_ventes, name="export-ventes"),
    path("export/stock.csv", views.export_stock, name="export-stock"),
    *router.urls,
]
