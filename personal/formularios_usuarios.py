from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.models import Group, User
from django.db import transaction

from .formularios import BootstrapMixin
from .models import AreaTrabajo, Persona


class UsuarioForm(BootstrapMixin, forms.ModelForm):
    """
    Crea o edita a una persona del instituto.

    Una persona son DOS registros: el User de Django (usuario y contraseña) y
    su Persona (área, cargo, rol). Para el administrador es una sola pantalla,
    así que este formulario edita los dos y los guarda juntos.
    """

    # --- campos que pertenecen a Persona (no son del modelo User) ---
    area = forms.ChoiceField(label="Área de trabajo", choices=AreaTrabajo.choices)
    cargo = forms.ChoiceField(
        label="Cargo", choices=Persona.Cargo.choices, initial=Persona.Cargo.BECARIO
    )
    rol = forms.ChoiceField(
        label="Rol en el sistema",
        choices=Persona.Rol.choices,
        initial=Persona.Rol.PERSONAL,
        help_text="El administrador crea tareas y gestiona usuarios. "
        "El personal registrado solo cambia el estado de sus propias tareas.",
    )
    telefono = forms.CharField(label="Teléfono", max_length=30, required=False)
    activo = forms.BooleanField(
        label="Activo",
        required=False,
        initial=True,
        help_text="Si lo destildás, la persona deja de poder iniciar sesión. "
        "Su historial de tareas y movimientos se conserva.",
    )
    grupos = forms.ModelMultipleChoiceField(
        label="Grupos",
        queryset=Group.objects.all(),
        required=False,
        help_text="Mantené Ctrl (o Cmd) apretado para elegir más de uno.",
    )

    # --- contraseña: obligatoria al crear, opcional al editar ---
    password1 = forms.CharField(
        label="Contraseña",
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label="Repetir contraseña",
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email"]

    field_order = [
        "username",
        "first_name",
        "last_name",
        "email",
        "area",
        "cargo",
        "rol",
        "telefono",
        "activo",
        "grupos",
        "password1",
        "password2",
    ]

    def __init__(self, *args, editor=None, **kwargs):
        """
        'editor' es el usuario administrador que está usando el formulario.
        Lo necesito para impedir que se bloquee a sí mismo.
        """
        super().__init__(*args, **kwargs)
        self.editor = editor
        self.persona = getattr(self.instance, "persona", None)

        if self.persona is not None:
            # precarga los campos de Persona con lo que ya tiene guardado
            self.initial.setdefault("area", self.persona.area)
            self.initial.setdefault("cargo", self.persona.cargo)
            self.initial.setdefault("rol", self.persona.rol)
            self.initial.setdefault("telefono", self.persona.telefono)
            self.initial.setdefault("activo", self.persona.activo)
        elif self.instance.pk:
            # crea la fecha al guardar
            # estado "activo" según su estado actual en Django.
            self.initial.setdefault("activo", self.instance.is_active)
        if self.instance.pk:
            self.initial.setdefault("grupos", self.instance.groups.all())
            self.fields["password1"].help_text = (
                "Dejala vacía para no cambiar la contraseña."
            )
        self.fields["email"].required = False

    def _es_la_persona_que_edita(self):
        return (
            self.editor is not None
            and self.instance.pk is not None
            and self.instance.pk == self.editor.pk
        )

    def clean_password2(self):
        clave1 = self.cleaned_data.get("password1")
        clave2 = self.cleaned_data.get("password2")
        if clave1 and clave1 != clave2:
            raise forms.ValidationError("Las contraseñas no coinciden.")
        return clave2

    def clean(self):
        datos = super().clean()
        clave = datos.get("password1")

        # al crear, la contraseña es obligatoria
        if not self.instance.pk and not clave:
            self.add_error(
                "password1", "La contraseña es obligatoria para un usuario nuevo."
            )

        # validadores de contraseña que Django ya trae configurados
        # (largo mínimo, que no sea muy común, que no sea solo números...)
        if clave:
            try:
                password_validation.validate_password(clave, self.instance)
            except forms.ValidationError as error:
                self.add_error("password1", error)

        # un administrador no puede desactivarse ni quitarse el rol a sí mismo
        # para evitar que el sistema se quede sin administradores
        if self._es_la_persona_que_edita():
            if not datos.get("activo"):
                self.add_error("activo", "No podés desactivar tu propio usuario.")
            if (
                datos.get("rol") != Persona.Rol.ADMINISTRADOR
                and not self.instance.is_superuser
            ):
                self.add_error(
                    "rol", "No podés quitarte a vos mismo el rol de administrador."
                )
        return datos

    @transaction.atomic
    def save(self, commit=True):
        """
        atomic guarda el User, su Persona y sus grupos a la vez
        """
        usuario = super().save(commit=False)
        if self.cleaned_data.get("password1"):
            # set_password guarda la contraseña ya encriptada, nunca en texto plano
            usuario.set_password(self.cleaned_data["password1"])
        # si la Persona está inactiva el usuario no puede iniciar sesión.
        usuario.is_active = self.cleaned_data["activo"]
        usuario.save()

        persona = self.persona or Persona(usuario=usuario)
        persona.area = self.cleaned_data["area"]
        persona.cargo = self.cleaned_data["cargo"]
        persona.rol = self.cleaned_data["rol"]
        persona.telefono = self.cleaned_data["telefono"]
        persona.activo = self.cleaned_data["activo"]
        persona.save()

        # set() reemplaza los grupos del usuario por exactamente los elegidos
        usuario.groups.set(self.cleaned_data["grupos"])
        return usuario


class _UsuarioPorNombre(forms.ModelMultipleChoiceField):
    """
    Muestra 'Nombre Apellido (usuario)' en la lista de miembros
    """

    def label_from_instance(self, usuario):
        nombre = usuario.get_full_name()
        return f"{nombre} ({usuario.username})" if nombre else usuario.username


class GrupoForm(BootstrapMixin, forms.ModelForm):
    """
    Crea o edita un grupo de usuarios (por ejemplo "Equipo de campo").
    """

    miembros = _UsuarioPorNombre(
        label="Miembros",
        queryset=User.objects.order_by("first_name", "last_name", "username"),
        required=False,
        help_text="Mantené Ctrl (o Cmd) apretado para elegir más de uno.",
    )

    class Meta:
        model = Group
        fields = ["name"]
        labels = {"name": "Nombre del grupo"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            # user_set son los usuarios que pertenecen a este grupo
            self.initial.setdefault("miembros", self.instance.user_set.all())

    @transaction.atomic
    def save(self, commit=True):
        grupo = super().save(commit=False)
        grupo.save()
        grupo.user_set.set(self.cleaned_data["miembros"])
        return grupo
