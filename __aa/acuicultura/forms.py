from datetime import date

from django import forms
from django.utils import timezone

from personal.formularios import BootstrapMixin
from personal.models import AreaTrabajo, Persona

from .models import ControlDiario, Estanque, Lote

# controles de "soporte vital". Ver Anexo III
# todo en una sola lista para no repetirlos cada vez
CAMPOS_SOPORTE_VITAL = [
    "aireadores_ok",
    "bombas_ok",
    "flujo_agua_ok",
    "energia_ok",
    "alarmas_ok",
]


class EstanqueForm(BootstrapMixin, forms.ModelForm):
    """
    alta y edición de estanques (solo la usa el administrador)
    """

    class Meta:
        model = Estanque
        fields = ["nombre", "capacidad_litros", "especie_actual", "observaciones"]
        widgets = {"observaciones": forms.Textarea(attrs={"rows": 3})}


class LoteForm(BootstrapMixin, forms.ModelForm):
    """
    alta y edición de lotes de peces (solo la usa el administrador)
    """

    class Meta:
        model = Lote
        fields = ["especie", "cantidad", "estanque", "fecha_ingreso", "activo"]
        widgets = {
            # type="date" hace que el navegador muestre un calendario
            "fecha_ingreso": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }


class ControlDiarioForm(BootstrapMixin, forms.ModelForm):
    """
    checklist diario. Ver Anexo III.

    el usuario se autocompleta según sesión iniciada

    agrega el campo "responsable_mantenimiento"
    si el control detecta una falla, crea una tarea y esta persona queda a cargo
    """

    responsable_mantenimiento = forms.ModelChoiceField(
        label="Responsable del mantenimiento",
        queryset=Persona.objects.none(),  # lo completo en __init__
        required=False,
        help_text="Obligatorio solo si destildás algún control de soporte vital: "
        "se crea una tarea de mantenimiento para esta persona.",
    )

    class Meta:
        model = ControlDiario
        fields = [
            "fecha",
            "turno",
            "estanque",
            *CAMPOS_SOPORTE_VITAL,
            "temperatura",
            "oxigeno_disuelto",
            "ph",
            "conductividad",
            "hora_alimentacion",
            "cantidad_alimento",
            "estado_general",
            "mortalidad",
            "novedades",
        ]
        widgets = {
            "fecha": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "hora_alimentacion": forms.TimeInput(
                attrs={"type": "time"}, format="%H:%M"
            ),
            "novedades": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        activas = Persona.objects.filter(activo=True).select_related("usuario")
        self.fields["responsable_mantenimiento"].queryset = activas
        # por defecto selecciona una persona de mantenimiento
        # el usuario puede cambiarla
        if not self.is_bound:
            soporte = activas.filter(area=AreaTrabajo.SOPORTE).first()
            if soporte:
                self.fields["responsable_mantenimiento"].initial = soporte.pk

    # validaciones para atrapar errores de tipeo
    def clean_fecha(self):
        fecha = self.cleaned_data["fecha"]
        if fecha > timezone.localdate():
            raise forms.ValidationError(
                "No se puede cargar un control con fecha futura."
            )
        return fecha

    def _entre(self, nombre, minimo, maximo, unidad=""):
        valor = self.cleaned_data.get(nombre)
        # los campos de medición son opcionales
        # si está vacío, no valido
        if valor is not None and not (minimo <= valor <= maximo):
            raise forms.ValidationError(
                f"Debe estar entre {minimo} y {maximo} {unidad}".strip() + "."
            )
        return valor

    def clean_ph(self):
        return self._entre("ph", 0, 14)

    def clean_temperatura(self):
        return self._entre("temperatura", 0, 50, "°C")

    def clean_oxigeno_disuelto(self):
        return self._entre("oxigeno_disuelto", 0, 25, "mg/L")

    def clean(self):
        datos = super().clean()
        # si destildó algún control de soporte vital, debe seleccionar un responsable
        if self.fallas(datos) and not datos.get("responsable_mantenimiento"):
            self.add_error(
                "responsable_mantenimiento",
                "Elegí quién se hace cargo: marcaste una falla en el soporte vital.",
            )
        return datos

    @staticmethod
    def fallas(datos):
        """
        lista los nombres legibles de los controles que fallaron
        """
        return [
            ControlDiario._meta.get_field(campo).verbose_name
            for campo in CAMPOS_SOPORTE_VITAL
            if datos.get(campo, True) is False
        ]
