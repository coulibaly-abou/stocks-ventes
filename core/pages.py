"""Pages web (gabarits Django). Toute écriture passe par core.services."""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import services
from .forms import CommandeForm, LignesFormSet, MouvementForm
from .models import Client, Commande, MouvementStock, Produit
from .permissions import DIRECTION, GESTIONNAIRE, VENDEUR, a_un_role
from .reappro import calculer_reappro

PAR_PAGE = 50
METIER = (GESTIONNAIRE, VENDEUR)


def role_requis(*roles: str):
    def decorateur(vue):
        @wraps(vue)
        @login_required
        def enveloppe(request, *args, **kwargs):
            if not a_un_role(request.user, *roles):
                raise PermissionDenied
            return vue(request, *args, **kwargs)

        return enveloppe

    return decorateur


def _page(request, objets):
    return Paginator(objets, PAR_PAGE).get_page(request.GET.get("page"))


def _erreurs(request, erreur: ValidationError) -> None:
    for message in erreur.messages:
        messages.error(request, message)


@login_required
def tableau_de_bord(request):
    produits = Produit.objects.avec_stock()
    contexte = {
        "est_gestionnaire": a_un_role(request.user, GESTIONNAIRE),
        "est_metier": a_un_role(request.user, *METIER),
        "est_direction": a_un_role(request.user, DIRECTION),
        "nb_actifs": Produit.objects.filter(actif=True).count(),
        "nb_alertes": Produit.objects.en_alerte().count(),
        "valeur_stock": produits.aggregate(v=Sum(F("stock") * F("cout_achat")))["v"] or 0,
        "brouillons": Commande.objects.filter(statut=Commande.Statut.BROUILLON).count(),
        "dernieres": Commande.objects.select_related("client")[:10],
    }
    return render(request, "core/tableau_de_bord.html", contexte)


@role_requis(*METIER)
def produits(request):
    liste = Produit.objects.avec_stock().select_related("categorie")
    recherche = request.GET.get("q", "").strip()
    if recherche:
        liste = liste.filter(Q(reference__icontains=recherche) | Q(nom__icontains=recherche))
    if request.GET.get("alerte"):
        liste = liste.filter(actif=True, stock__lte=F("seuil_alerte"))
    return render(request, "core/produits.html", {"page": _page(request, liste.order_by("reference")),
                                                  "q": recherche})


@role_requis(*METIER)
def produit(request, pk: int):
    objet = get_object_or_404(Produit.objects.select_related("categorie", "fournisseur"), pk=pk)
    est_gestionnaire = a_un_role(request.user, GESTIONNAIRE)
    if request.method == "POST":
        if not est_gestionnaire:
            raise PermissionDenied
        formulaire = MouvementForm(request.POST)
        if formulaire.is_valid():
            d = formulaire.cleaned_data
            inventaire = d["type"] == MouvementStock.Type.AJUSTEMENT
            try:
                services.enregistrer_mouvement(
                    objet.pk, d["type"],
                    quantite=None if inventaire else d["quantite"],
                    stock_compte=d["quantite"] if inventaire else None,
                    commentaire=d["commentaire"],
                )
                messages.success(request, "Mouvement enregistré.")
                return redirect("produit", pk=objet.pk)
            except ValidationError as erreur:
                _erreurs(request, erreur)
    else:
        formulaire = MouvementForm()

    stock = services.stocks([objet.pk])[objet.pk]
    contexte = {
        "produit": objet,
        "stock": stock,
        "en_alerte": objet.actif and stock <= objet.seuil_alerte,
        "mouvements": objet.mouvements.select_related("commande")[:20],
        "est_gestionnaire": est_gestionnaire,
        "formulaire": formulaire,
        "reappro": calculer_reappro(objet, stock) if est_gestionnaire else None,
    }
    return render(request, "core/produit.html", contexte)


@role_requis(GESTIONNAIRE)
def alertes(request):
    page = _page(request, Produit.objects.en_alerte().select_related("fournisseur").order_by("stock", "reference"))
    lignes = [(p, calculer_reappro(p, p.stock).quantite_a_commander) for p in page]
    return render(request, "core/alertes.html", {"page": page, "lignes": lignes})


@role_requis(*METIER)
def commandes(request):
    liste = Commande.objects.select_related("client")
    statut = request.GET.get("statut", "")
    if statut:
        liste = liste.filter(statut=statut)
    return render(request, "core/commandes.html", {
        "page": _page(request, liste), "statut": statut, "statuts": Commande.Statut.choices,
    })


@role_requis(*METIER)
def nouvelle_commande(request):
    formulaire = CommandeForm(request.POST or None)
    lignes = LignesFormSet(request.POST or None, prefix="lignes")
    if request.method == "POST" and formulaire.is_valid() and lignes.is_valid():
        try:
            commande = _creer_depuis_formulaire(request, formulaire, lignes)
            messages.success(request, f"Commande {commande.pk} créée en brouillon.")
            return redirect("commande", pk=commande.pk)
        except ValidationError as erreur:
            _erreurs(request, erreur)
    return render(request, "core/nouvelle_commande.html", {"formulaire": formulaire, "lignes": lignes})


def _creer_depuis_formulaire(request, formulaire, lignes) -> Commande:
    saisies = [f.cleaned_data for f in lignes if f.cleaned_data.get("reference")]
    references = {s["reference"].strip().upper() for s in saisies}
    ids = dict(Produit.objects.filter(reference__in=references).values_list("reference", "pk"))
    inconnues = references - ids.keys()
    if inconnues:
        raise ValidationError(f"Référence(s) inconnue(s) : {', '.join(sorted(inconnues))}.")
    client_id = None
    code = formulaire.cleaned_data["client"].strip()
    if code:
        client = Client.objects.filter(code=code).first()
        if client is None:
            raise ValidationError(f"Client {code} inconnu.")
        client_id = client.pk
    demandes = [services.LigneDemandee(ids[s["reference"].strip().upper()], s["quantite"]) for s in saisies]
    return services.creer_commande(demandes, client_id=client_id, utilisateur=request.user)


@role_requis(*METIER)
def commande(request, pk: int):
    objet = get_object_or_404(Commande.objects.select_related("client").prefetch_related("lignes__produit"), pk=pk)
    return render(request, "core/commande.html", {"commande": objet})


@require_POST
@role_requis(*METIER)
def transition_commande(request, pk: int, action: str):
    fonctions = {"valider": services.valider_commande, "annuler": services.annuler_commande}
    if action not in fonctions:
        raise PermissionDenied
    try:
        fonctions[action](pk)
        messages.success(request, "Commande validée." if action == "valider" else "Commande annulée.")
    except ValidationError as erreur:
        _erreurs(request, erreur)
    return redirect("commande", pk=pk)
