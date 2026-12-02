from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from personal.models import AreaTrabajo
from personal.permisos import (
    PersonaRequeridaMixin,
    SoloAdministradorMixin,
    es_administrador,
    obtener_persona,
)
from tareas.models import Tarea

from .forms import ControlDiarioForm, EstanqueForm, LoteForm
from .models import ControlDiario, Estanque, Lote

# ---------------------------------------------------------------------------
# Panel de estanques: lo ve cualquier usuario con sesión.
# ---------------------------------------------------------------------------


class EstanqueListView(LoginRequiredMixin, ListView):
    """
    Una tarjeta por estanque con sus peces y el resultado del último control
    """

    model = Estanque
    template_name = "acuicultura/estanque_list.html"
    context_object_name = "estanques"

    def get_queryset(self):
        # cuenta los peces de los lotes activos en la misma consulta SQL
        # filter=Q(...) hace que la suma solo cuente los lotes activos
        return Estanque.objects.annotate(
            peces=Sum("lotes__cantidad", filter=Q(lotes__activo=True)),
        ).prefetch_related("lotes")

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        # el control más reciente de cada estanque
        # es una sola consulta en lugar de una por estanque
        ultimos = {}
        for control in ControlDiario.objects.select_related("tarea_mantenimiento"):
            ultimos.setdefault(control.estanque_id, control)
        for estanque in contexto["estanques"]:
            # pongo el dato como atributo para usarlo directo en la plantilla
            estanque.ultimo_control = ultimos.get(estanque.pk)
            estanque.lotes_activos = [l for l in estanque.lotes.all() if l.activo]
        contexto["es_admin"] = es_administrador(self.request.user)
        return contexto


class EstanqueCreateView(SoloAdministradorMixin, SuccessMessageMixin, CreateView):
    model = Estanque
    form_class = EstanqueForm
    template_name = "acuicultura/estanque_form.html"
    success_url = reverse_lazy("acuicultura:estanques")
    success_message = "Estanque creado correctamente."
    extra_context = {"titulo": "Nuevo estanque"}


class EstanqueUpdateView(SoloAdministradorMixin, SuccessMessageMixin, UpdateView):
    model = Estanque
    form_class = EstanqueForm
    template_name = "acuicultura/estanque_form.html"
    success_url = reverse_lazy("acuicultura:estanques")
    success_message = "Estanque actualizado correctamente."
    extra_context = {"titulo": "Editar estanque"}


class LoteCreateView(SoloAdministradorMixin, SuccessMessageMixin, CreateView):
    model = Lote
    form_class = LoteForm
    template_name = "acuicultura/lote_form.html"
    success_url = reverse_lazy("acuicultura:estanques")
    success_message = "Lote registrado correctamente."
    extra_context = {"titulo": "Nuevo lote"}

    def get_initial(self):
        # si vengo del botón "Agregar lote" de un estanque, ya viene elegido
        inicial = super().get_initial()
        estanque = self.request.GET.get("estanque", "")
        if estanque.isdigit():
            inicial["estanque"] = int(estanque)
        return inicial


class LoteUpdateView(SoloAdministradorMixin, SuccessMessageMixin, UpdateView):
    model = Lote
    form_class = LoteForm
    template_name = "acuicultura/lote_form.html"
    success_url = reverse_lazy("acuicultura:estanques")
    success_message = "Lote actualizado correctamente."
    extra_context = {"titulo": "Editar lote"}


# ---------------------------------------------------------------------------
# Controles diarios: los carga cualquier persona registrada, como el
# checklist en papel del Anexo III.
# ---------------------------------------------------------------------------


class ControlListView(LoginRequiredMixin, ListView):
    model = ControlDiario
    template_name = "acuicultura/control_list.html"
    paginate_by = 20

    def get_queryset(self):
        consulta = ControlDiario.objects.select_related(
            "estanque", "responsable__usuario", "tarea_mantenimiento"
        )
        estanque = self.request.GET.get("estanque", "")
        if estanque.isdigit():
            consulta = consulta.filter(estanque_id=int(estanque))
        # ?fallas=1 muestra solo los controles donde algo del soporte vital falló
        # un control tiene falla si ALGUNA de las cinco casillas es falsa
        if self.request.GET.get("fallas") == "1":
            consulta = consulta.filter(
                Q(aireadores_ok=False)
                | Q(bombas_ok=False)
                | Q(flujo_agua_ok=False)
                | Q(energia_ok=False)
                | Q(alarmas_ok=False)
            )
        return consulta

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["estanques"] = Estanque.objects.all()
        contexto["estanque_sel"] = self.request.GET.get("estanque", "")
        contexto["solo_fallas"] = self.request.GET.get("fallas") == "1"
        # conserva los filtros al cambiar de página
        parametros = self.request.GET.copy()
        parametros.pop("page", None)
        contexto["filtros"] = parametros.urlencode()
        return contexto


class ControlDetailView(LoginRequiredMixin, DetailView):
    model = ControlDiario
    template_name = "acuicultura/control_detail.html"

    def get_queryset(self):
        return ControlDiario.objects.select_related(
            "estanque",
            "responsable__usuario",
            "tarea_mantenimiento__responsable__usuario",
        )


class ControlCreateView(PersonaRequeridaMixin, CreateView):
    model = ControlDiario
    form_class = ControlDiarioForm
    template_name = "acuicultura/control_form.html"
    extra_context = {"titulo": "Registrar control diario"}

    def get_initial(self):
        # viene preelegido desde el botón "Registrar control" de un estanque
        inicial = super().get_initial()
        estanque = self.request.GET.get("estanque", "")
        if estanque.isdigit():
            inicial["estanque"] = int(estanque)
        return inicial

    def form_valid(self, form):
        """
        Guarda el control y, si hubo una falla, crea la tarea de mantenimiento

        transaction.atomic() guarda control y tarea o no guarda ninguna.
        """
        # quién hace el control sale de la sesión, no del formulario
        # nadie puede cargar un control a nombre de otra persona
        form.instance.responsable = obtener_persona(self.request.user)
        fallas = form.fallas(form.cleaned_data)

        with transaction.atomic():
            if fallas:
                control = form.instance
                # si el control es de un día pasado, la tarea no puede crearse vencida
                # usa el máximo entre la fecha del control y hoy
                fecha_limite = max(control.fecha, timezone.localdate())
                tarea = Tarea.objects.create(
                    titulo=f"Revisar soporte vital: {control.estanque}",
                    descripcion=(
                        f"Falla detectada en el control del {control.fecha:%d/%m/%Y} "
                        f"({control.get_turno_display()}), cargado por "
                        f"{control.responsable}. Falló: {', '.join(fallas)}."
                    ),
                    area=AreaTrabajo.SOPORTE,
                    responsable=form.cleaned_data["responsable_mantenimiento"],
                    fecha_limite=fecha_limite,
                    prioridad=Tarea.Prioridad.ALTA,
                )
                control.tarea_mantenimiento = tarea
            self.object = form.save()

        if fallas:
            messages.warning(
                self.request,
                "Control registrado. Se creó una tarea de mantenimiento "
                "con prioridad alta porque hay fallas en el soporte vital.",
            )
        else:
            messages.success(self.request, "Control diario registrado.")
        return redirect("acuicultura:control_detalle", pk=self.object.pk)
