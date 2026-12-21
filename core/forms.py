from django import forms

from .models import MouvementStock


class MouvementForm(forms.Form):
    type = forms.ChoiceField(choices=MouvementStock.Type.choices)
    quantite = forms.IntegerField(
        min_value=0,
        label="Quantité",
        help_text="Réception, sortie, retour : quantité. Inventaire : stock compté.",
    )
    commentaire = forms.CharField(max_length=255, required=False)


class LigneForm(forms.Form):
    reference = forms.CharField(max_length=50, required=False, label="Référence")
    quantite = forms.IntegerField(min_value=1, required=False, label="Quantité")

    def clean(self) -> dict:
        donnees = super().clean()
        if bool(donnees.get("reference")) != bool(donnees.get("quantite")):
            raise forms.ValidationError("Renseignez la référence et la quantité, ou aucune des deux.")
        return donnees


LignesFormSet = forms.formset_factory(LigneForm, extra=5, max_num=20)


class CommandeForm(forms.Form):
    client = forms.CharField(max_length=20, required=False, label="Code client (facultatif)")
