from django.contrib import messages
from django.contrib.auth.models import Group, User
from django.db.models import Count, Q
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from tareas.models import Tarea

from .formularios_usuarios import GrupoForm, UsuarioForm
from .models import AreaTrabajo
from .permisos import SoloAdministradorMixin, obtener_persona

# todas las vistas de este archivo usan SoloAdministradorMixin
# si no inició sesión va al login
# si es Personal registrado no administrador recibe un error 403


class UsuarioListView(SoloAdministradorMixin, ListView):
    """
    Listado de usuarios con buscador, filtros y contador de tareas pendientes
    """

    model = User
    template_name = "personal/usuario_list.html"
    paginate_by = 20

    def get_queryset(self):
        hoy = timezone.localdate()
        # cuenta las tareas en la misma consulta SQL
        # filter=Q(...) limita cada conteo a lo que me interesa
        pendientes = ~Q(persona__tareas__estado=Tarea.Estado.COMPLETADA)
        consulta = (
            User.objects.select_related("persona")
            .prefetch_related("groups")
            .annotate(
                n_pendientes=Count("persona__tareas", filter=pendientes, distinct=True),
                n_vencidas=Count(
                    "persona__tareas",
                    filter=pendientes & Q(persona__tareas__fecha_limite__lt=hoy),
                    distinct=True,
                ),
            )
            .order_by("first_name", "last_name", "username")
        )
        texto = self.request.GET.get("q", "").strip()
        area = self.request.GET.get("area", "")
        grupo = self.request.GET.get("grupo", "")
        if texto:
            consulta = consulta.filter(
                Q(username__icontains=texto)
                | Q(first_name__icontains=texto)
                | Q(last_name__icontains=texto)
            )
        if area in AreaTrabajo.values:
            consulta = consulta.filter(persona__area=area)
        # isdigit() evita un error de tipeo en la dirección
        if grupo.isdigit():
            consulta = consulta.filter(groups__id=int(grupo))
        return consulta

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto["areas"] = AreaTrabajo.choices
        contexto["grupos"] = Group.objects.all()
        contexto["q"] = self.request.GET.get("q", "")
        contexto["area_sel"] = self.request.GET.get("area", "")
        contexto["grupo_sel"] = self.request.GET.get("grupo", "")
        parametros = self.request.GET.copy()
        parametros.pop("page", None)
        contexto["filtros"] = parametros.urlencode()
        return contexto


class UsuarioDetailView(SoloAdministradorMixin, DetailView):
    """
    Ficha de un usuario con sus tareas pendientes
    """

    model = User
    template_name = "personal/usuario_detail.html"
    context_object_name = "usuario"

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        persona = obtener_persona(self.object)
        contexto["persona"] = persona
        tareas = []
        if persona is not None:
            # pendientes() ya existe en TareaQuerySet
            tareas = list(
                Tarea.objects.pendientes()
                .filter(responsable=persona)
                .select_related("proyecto")
            )
        contexto["tareas"] = tareas
        # nivel_alerta es una propiedad de la tarea, así que cuento en Python
        contexto["n_vencidas"] = sum(1 for t in tareas if t.nivel_alerta == "vencida")
        contexto["n_por_vencer"] = sum(
            1 for t in tareas if t.nivel_alerta == "por_vencer"
        )
        contexto["grupos"] = self.object.groups.all()
        return contexto


class _GuardarUsuarioMixin:
    """
    Lo que comparten crear y editar: pasar al editor al formulario y redirigir
    """

    form_class = UsuarioForm
    template_name = "personal/usuario_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["editor"] = self.request.user
        return kwargs

    def form_valid(self, form):
        self.object = form.save()
        messages.success(self.request, self.mensaje_exito)
        return redirect("usuarios:detalle", pk=self.object.pk)


class UsuarioCreateView(SoloAdministradorMixin, _GuardarUsuarioMixin, CreateView):
    model = User
    mensaje_exito = "Usuario creado correctamente."
    extra_context = {"titulo": "Nuevo usuario"}


class UsuarioUpdateView(SoloAdministradorMixin, _GuardarUsuarioMixin, UpdateView):
    model = User
    mensaje_exito = "Usuario actualizado correctamente."
    extra_context = {"titulo": "Editar usuario"}


# ---------------------------------------------------------------------------
# Grupos de usuarios
# ---------------------------------------------------------------------------


class GrupoListView(SoloAdministradorMixin, ListView):
    model = Group
    template_name = "personal/grupo_list.html"
    context_object_name = "grupos"

    def get_queryset(self):
        # cuenta los miembros de cada grupo en la misma consulta
        return Group.objects.annotate(n_miembros=Count("user")).order_by("name")


class GrupoCreateView(SoloAdministradorMixin, CreateView):
    model = Group
    form_class = GrupoForm
    template_name = "personal/grupo_form.html"
    success_url = reverse_lazy("usuarios:grupos")
    extra_context = {"titulo": "Nuevo grupo"}

    def form_valid(self, form):
        form.save()
        messages.success(self.request, "Grupo creado correctamente.")
        return redirect(self.success_url)


class GrupoUpdateView(SoloAdministradorMixin, UpdateView):
    model = Group
    form_class = GrupoForm
    template_name = "personal/grupo_form.html"
    success_url = reverse_lazy("usuarios:grupos")
    extra_context = {"titulo": "Editar grupo"}

    def form_valid(self, form):
        form.save()
        messages.success(self.request, "Grupo actualizado correctamente.")
        return redirect(self.success_url)
