from django.urls import path

from . import pages

urlpatterns = [
    path("", pages.tableau_de_bord, name="tableau_de_bord"),
    path("produits/", pages.produits, name="produits"),
    path("produits/<int:pk>/", pages.produit, name="produit"),
    path("alertes/", pages.alertes, name="alertes_page"),
    path("commandes/", pages.commandes, name="commandes"),
    path("commandes/nouvelle/", pages.nouvelle_commande, name="nouvelle_commande"),
    path("commandes/<int:pk>/", pages.commande, name="commande"),
    path("commandes/<int:pk>/<str:action>/", pages.transition_commande, name="transition_commande"),
]
