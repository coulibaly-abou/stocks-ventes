"""Modèle de données du cahier des charges (projet 1 : stocks et ventes).

Le stock n'est stocké nulle part : c'est la somme des mouvements (MouvementStock.quantite
est signée : + entrée/retour, - sortie, ± ajustement).
"""

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

CENTIMES = Decimal("0.01")


class Categorie(models.Model):
    nom = models.CharField(max_length=100, unique=True)

    class Meta:
        ordering = ["nom"]
        verbose_name = "catégorie"

    def __str__(self) -> str:
        return self.nom


class Fournisseur(models.Model):
    nom = models.CharField(max_length=150, unique=True)
    email = models.EmailField(blank=True)
    delai_livraison_jours = models.PositiveSmallIntegerField(default=7)

    class Meta:
        ordering = ["nom"]
        constraints = [
            models.CheckConstraint(
                condition=Q(delai_livraison_jours__gte=1), name="fournisseur_delai_positif"
            )
        ]

    def __str__(self) -> str:
        return self.nom


class ProduitQuerySet(models.QuerySet):
    def avec_stock(self) -> "ProduitQuerySet":
        return self.annotate(
            stock=Coalesce(Sum("mouvements__quantite"), Value(0)),
        )

    def en_alerte(self) -> "ProduitQuerySet":
        return self.avec_stock().filter(actif=True, stock__lte=F("seuil_alerte"))


class Produit(models.Model):
    reference = models.CharField(max_length=50, unique=True)
    nom = models.CharField(max_length=200)
    categorie = models.ForeignKey(Categorie, on_delete=models.PROTECT, related_name="produits")
    fournisseur = models.ForeignKey(
        Fournisseur, on_delete=models.PROTECT, related_name="produits"
    )
    prix_vente = models.DecimalField(max_digits=10, decimal_places=2)
    cout_achat = models.DecimalField(max_digits=10, decimal_places=2)
    seuil_alerte = models.PositiveIntegerField(default=0)
    actif = models.BooleanField(default=True)

    objects = ProduitQuerySet.as_manager()

    class Meta:
        ordering = ["reference"]
        constraints = [
            models.CheckConstraint(condition=Q(prix_vente__gt=0), name="produit_prix_vente_positif"),
            models.CheckConstraint(condition=Q(cout_achat__gt=0), name="produit_cout_achat_positif"),
        ]
        indexes = [models.Index(fields=["nom"])]

    def __str__(self) -> str:
        return f"{self.reference} - {self.nom}"

    def stock_actuel(self) -> int:
        return self.mouvements.aggregate(total=Coalesce(Sum("quantite"), Value(0)))["total"]


class Client(models.Model):
    code = models.CharField(max_length=20, unique=True)
    pays = models.CharField(max_length=100)

    class Meta:
        ordering = ["code"]
        indexes = [models.Index(fields=["pays"])]

    def __str__(self) -> str:
        return f"{self.code} ({self.pays})"


class Commande(models.Model):
    class Statut(models.TextChoices):
        BROUILLON = "BROUILLON", "Brouillon"
        VALIDEE = "VALIDEE", "Validée"
        ANNULEE = "ANNULEE", "Annulée"

    class Type(models.TextChoices):
        VENTE = "VENTE", "Vente"
        RETOUR = "RETOUR", "Retour (avoir)"

    # Numéro de facture d'origine pour les données importées (ex. 489434, C489449)
    numero = models.CharField(max_length=20, unique=True, null=True, blank=True)
    client = models.ForeignKey(
        Client, on_delete=models.PROTECT, related_name="commandes", null=True, blank=True
    )
    date = models.DateTimeField(default=timezone.now)
    statut = models.CharField(max_length=10, choices=Statut.choices, default=Statut.BROUILLON)
    type = models.CharField(max_length=10, choices=Type.choices, default=Type.VENTE)
    cree_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="commandes",
    )

    class Meta:
        ordering = ["-date", "-id"]
        indexes = [
            models.Index(fields=["date"]),
            models.Index(fields=["statut", "type"]),
        ]

    def __str__(self) -> str:
        return f"Commande {self.numero or self.pk} ({self.get_statut_display()})"

    @property
    def total(self) -> Decimal:
        # Utilise les lignes préchargées (prefetch_related) quand elles le sont.
        total = sum((ligne.montant for ligne in self.lignes.all()), Decimal("0"))
        return total.quantize(CENTIMES)


class LigneCommande(models.Model):
    commande = models.ForeignKey(Commande, on_delete=models.CASCADE, related_name="lignes")
    produit = models.ForeignKey(Produit, on_delete=models.PROTECT, related_name="lignes_commande")
    quantite = models.PositiveIntegerField()
    # Prix et coût figés à la validation : le catalogue peut changer ensuite.
    prix_unitaire = models.DecimalField(max_digits=10, decimal_places=2)
    cout_unitaire = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        verbose_name = "ligne de commande"
        verbose_name_plural = "lignes de commande"
        constraints = [
            models.CheckConstraint(condition=Q(quantite__gt=0), name="ligne_quantite_positive"),
            models.CheckConstraint(condition=Q(prix_unitaire__gte=0), name="ligne_prix_positif"),
            models.CheckConstraint(condition=Q(cout_unitaire__gte=0), name="ligne_cout_positif"),
        ]

    def __str__(self) -> str:
        return f"{self.quantite} x {self.produit_id}"

    @property
    def montant(self) -> Decimal:
        return self.quantite * self.prix_unitaire


class MouvementStock(models.Model):
    class Type(models.TextChoices):
        ENTREE = "ENTREE", "Entrée (réception)"
        SORTIE = "SORTIE", "Sortie"
        RETOUR = "RETOUR", "Retour client"
        AJUSTEMENT = "AJUSTEMENT", "Ajustement d'inventaire"

    produit = models.ForeignKey(Produit, on_delete=models.PROTECT, related_name="mouvements")
    type = models.CharField(max_length=10, choices=Type.choices)
    # Signée : la somme des quantités d'un produit donne son stock.
    quantite = models.IntegerField()
    date = models.DateTimeField(default=timezone.now)
    commande = models.ForeignKey(
        Commande, on_delete=models.PROTECT, related_name="mouvements", null=True, blank=True
    )
    commentaire = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = "mouvement de stock"
        verbose_name_plural = "mouvements de stock"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(type__in=["ENTREE", "RETOUR"], quantite__gt=0)
                    | Q(type="SORTIE", quantite__lt=0)
                    | (Q(type="AJUSTEMENT") & ~Q(quantite=0))
                ),
                name="mouvement_signe_coherent",
            )
        ]
        indexes = [
            models.Index(fields=["produit", "date"]),
            models.Index(fields=["date"]),
        ]

    def __str__(self) -> str:
        return f"{self.get_type_display()} {self.quantite:+d} ({self.produit_id})"


class Prevision(models.Model):
    produit = models.ForeignKey(Produit, on_delete=models.CASCADE, related_name="previsions")
    # Lundi de la dernière semaine connue au moment du calcul
    origine = models.DateField()
    # Lundi de la semaine prévue (= origine + horizon semaines)
    semaine = models.DateField()
    # Nombre de semaines entre l'origine et la semaine prévue (1 à 4)
    horizon = models.PositiveSmallIntegerField(default=1)
    quantite_prevue = models.DecimalField(max_digits=12, decimal_places=2)
    version_modele = models.CharField(max_length=50)
    date_calcul = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["produit", "semaine", "horizon"]
        verbose_name = "prévision"
        constraints = [
            models.UniqueConstraint(
                fields=["produit", "origine", "horizon", "version_modele"],
                name="prevision_unique",
            ),
            models.CheckConstraint(
                condition=Q(horizon__gte=1, horizon__lte=4), name="prevision_horizon_1_4"
            ),
            models.CheckConstraint(
                condition=Q(quantite_prevue__gte=0), name="prevision_quantite_positive"
            ),
        ]
        indexes = [
            models.Index(fields=["version_modele", "semaine"]),
            models.Index(fields=["produit", "origine"]),
        ]

    def __str__(self) -> str:
        return f"{self.produit_id} {self.semaine} h{self.horizon}: {self.quantite_prevue}"
