"""Rôles du cahier des charges, portés par des groupes Django."""

from rest_framework.permissions import SAFE_METHODS, BasePermission

GESTIONNAIRE = "Gestionnaire"
VENDEUR = "Vendeur"
DIRECTION = "Direction"
ROLES = (GESTIONNAIRE, VENDEUR, DIRECTION)


def a_un_role(utilisateur, *roles: str) -> bool:
    if not utilisateur or not utilisateur.is_authenticated:
        return False
    if utilisateur.is_superuser:
        return True
    return utilisateur.groups.filter(name__in=roles).exists()


class ParRole(BasePermission):
    """La vue déclare `roles_lecture` (GET) et `roles_ecriture` (POST, PUT, DELETE…)."""

    message = "Votre rôle ne permet pas cette action."

    def has_permission(self, request, view) -> bool:
        if request.method in SAFE_METHODS:
            roles = getattr(view, "roles_lecture", ())
        else:
            roles = getattr(view, "roles_ecriture", ())
        return a_un_role(request.user, *roles)
