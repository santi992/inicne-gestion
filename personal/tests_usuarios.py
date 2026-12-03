from datetime import timedelta

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from tareas.models import Tarea

from .models import Persona


class UsuariosBase(TestCase):
    """
    Un administrador, dos personas del personal y un usuario sin ficha
    """

    @classmethod
    def setUpTestData(cls):
        cls.hoy = timezone.localdate()
        cls.admin = Persona.objects.create(
            usuario=User.objects.create_user(
                "admin1", password="clave-larga-123", first_name="Alicia"
            ),
            area="COORD",
            rol=Persona.Rol.ADMINISTRADOR,
        )
        cls.ana = Persona.objects.create(
            usuario=User.objects.create_user(
                "ana", password="clave-larga-123", first_name="Ana", last_name="Pérez"
            ),
            area="PROD",
        )
        cls.luis = Persona.objects.create(
            usuario=User.objects.create_user("luis", password="clave-larga-123"),
            area="CAMPO",
        )
        cls.sin_ficha = User.objects.create_user("sinficha", password="clave-larga-123")
        cls.grupo = Group.objects.create(name="Equipo de campo")

        # Ana: una vencida, una por vencer y una completada (no debe contarse)
        cls.vencida = Tarea.objects.create(
            titulo="Tarea vencida",
            area="PROD",
            responsable=cls.ana,
            fecha_limite=cls.hoy - timedelta(days=2),
        )
        cls.por_vencer = Tarea.objects.create(
            titulo="Tarea por vencer",
            area="PROD",
            responsable=cls.ana,
            fecha_limite=cls.hoy + timedelta(days=1),
        )
        cls.hecha = Tarea.objects.create(
            titulo="Tarea terminada",
            area="PROD",
            responsable=cls.ana,
            fecha_limite=cls.hoy,
            estado=Tarea.Estado.COMPLETADA,
        )
        # Una tarea de otra persona: no debe aparecer en la ficha de Ana
        cls.de_luis = Tarea.objects.create(
            titulo="Tarea de Luis",
            area="CAMPO",
            responsable=cls.luis,
            fecha_limite=cls.hoy + timedelta(days=9),
        )

    def entrar(self, usuario="admin1"):
        self.client.login(username=usuario, password="clave-larga-123")

    def datos_usuario(self, **cambios):
        datos = {
            "username": "nuevo",
            "first_name": "Nora",
            "last_name": "Gómez",
            "email": "nora@ejemplo.com",
            "area": "SOP",
            "cargo": "TECNICO",
            "rol": "PERSONAL",
            "telefono": "3794-000000",
            "activo": "on",
            "password1": "una-clave-segura-987",
            "password2": "una-clave-segura-987",
        }
        datos.update(cambios)
        # Un valor None == "esta casilla/campo no se manda"
        return {k: v for k, v in datos.items() if v is not None}


class AccesoTests(UsuariosBase):
    URLS_SIN_PK = ["lista", "crear", "grupos", "grupo_crear"]

    def urls(self):
        urls = [reverse(f"usuarios:{n}") for n in self.URLS_SIN_PK]
        urls += [
            reverse("usuarios:detalle", args=[self.ana.usuario.pk]),
            reverse("usuarios:editar", args=[self.ana.usuario.pk]),
            reverse("usuarios:grupo_editar", args=[self.grupo.pk]),
        ]
        return urls

    def test_sin_sesion_va_al_login(self):
        for url in self.urls():
            respuesta = self.client.get(url)
            self.assertEqual(respuesta.status_code, 302, url)
            self.assertIn("/ingresar/", respuesta.url)

    def test_el_personal_recibe_403_en_todas_las_pantallas(self):
        self.entrar("ana")
        for url in self.urls():
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_el_personal_no_puede_crear_ni_editar_enviando_datos_a_mano(self):
        self.entrar("ana")
        self.client.post(reverse("usuarios:crear"), self.datos_usuario())
        self.assertFalse(User.objects.filter(username="nuevo").exists())
        # Intento ascenderse a administrador
        self.client.post(
            reverse("usuarios:editar", args=[self.ana.usuario.pk]),
            self.datos_usuario(username="ana", rol="ADMIN"),
        )
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.rol, Persona.Rol.PERSONAL)
        self.client.post(reverse("usuarios:grupo_crear"), {"name": "Colado"})
        self.assertFalse(Group.objects.filter(name="Colado").exists())

    def test_el_menu_muestra_usuarios_solo_al_administrador(self):
        self.entrar("admin1")
        self.assertContains(
            self.client.get(reverse("inicio"), follow=True), reverse("usuarios:lista")
        )
        self.client.logout()
        self.entrar("ana")
        self.assertNotContains(
            self.client.get(reverse("inicio"), follow=True), reverse("usuarios:lista")
        )


class ListadoYDetalleTests(UsuariosBase):
    def setUp(self):
        self.entrar()

    def test_el_listado_cuenta_pendientes_y_vencidas_sin_contar_las_completadas(self):
        respuesta = self.client.get(reverse("usuarios:lista"))
        por_nombre = {u.username: u for u in respuesta.context["object_list"]}
        self.assertEqual(por_nombre["ana"].n_pendientes, 2)
        self.assertEqual(por_nombre["ana"].n_vencidas, 1)
        self.assertEqual(por_nombre["luis"].n_pendientes, 1)
        # El usuario sin ficha aparece, con cero
        self.assertEqual(por_nombre["sinficha"].n_pendientes, 0)

    def test_buscador_y_filtros(self):
        url = reverse("usuarios:lista")
        nombres = lambda r: {u.username for u in r.context["object_list"]}
        self.assertEqual(nombres(self.client.get(url, {"q": "pérez"})), {"ana"})
        self.assertEqual(nombres(self.client.get(url, {"area": "CAMPO"})), {"luis"})
        self.luis.usuario.groups.add(self.grupo)
        self.assertEqual(
            nombres(self.client.get(url, {"grupo": self.grupo.pk})), {"luis"}
        )
        # Basura en la dirección: no debe romper
        self.assertEqual(
            self.client.get(url, {"grupo": "abc", "area": "XX"}).status_code, 200
        )

    def test_el_detalle_muestra_solo_las_tareas_pendientes_de_esa_persona(self):
        respuesta = self.client.get(
            reverse("usuarios:detalle", args=[self.ana.usuario.pk])
        )
        self.assertEqual(
            set(respuesta.context["tareas"]), {self.vencida, self.por_vencer}
        )
        self.assertEqual(respuesta.context["n_vencidas"], 1)
        self.assertEqual(respuesta.context["n_por_vencer"], 1)
        self.assertNotContains(respuesta, "Tarea terminada")
        self.assertNotContains(respuesta, "Tarea de Luis")

    def test_el_detalle_de_un_usuario_sin_ficha_no_falla(self):
        respuesta = self.client.get(
            reverse("usuarios:detalle", args=[self.sin_ficha.pk])
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "no tiene ficha")


class CrearUsuarioTests(UsuariosBase):
    def setUp(self):
        self.entrar()
        self.url = reverse("usuarios:crear")

    def test_crea_usuario_persona_y_grupos_juntos(self):
        respuesta = self.client.post(
            self.url, self.datos_usuario(grupos=[self.grupo.pk])
        )
        usuario = User.objects.get(username="nuevo")
        self.assertRedirects(respuesta, reverse("usuarios:detalle", args=[usuario.pk]))
        self.assertTrue(usuario.check_password("una-clave-segura-987"))
        self.assertEqual(usuario.persona.area, "SOP")
        self.assertEqual(usuario.persona.rol, Persona.Rol.PERSONAL)
        self.assertEqual(list(usuario.groups.all()), [self.grupo])
        self.assertTrue(usuario.is_active)
        # El nuevo usuario puede iniciar sesión de verdad
        self.client.logout()
        self.assertTrue(
            self.client.login(username="nuevo", password="una-clave-segura-987")
        )

    def test_rechazos(self):
        casos = {
            "contraseñas distintas": (dict(password2="otra-distinta-123"), "password2"),
            "contraseña débil": (dict(password1="123", password2="123"), "password1"),
            "sin contraseña": (dict(password1="", password2=""), "password1"),
            "usuario repetido": (dict(username="ana"), "username"),
            "área inválida": (dict(area="XX"), "area"),
        }
        for nombre, (cambios, campo) in casos.items():
            respuesta = self.client.post(self.url, self.datos_usuario(**cambios))
            self.assertEqual(respuesta.status_code, 200, nombre)
            self.assertIn(campo, respuesta.context["form"].errors, nombre)
        self.assertFalse(User.objects.filter(username="nuevo").exists())

    def test_no_se_puede_dar_acceso_al_panel_de_django_desde_esta_pantalla(self):
        self.client.post(self.url, self.datos_usuario(is_superuser="on", is_staff="on"))
        usuario = User.objects.get(username="nuevo")
        self.assertFalse(usuario.is_superuser)
        self.assertFalse(usuario.is_staff)

    def test_crear_un_administrador_de_la_aplicacion(self):
        self.client.post(self.url, self.datos_usuario(rol="ADMIN"))
        self.assertTrue(User.objects.get(username="nuevo").persona.es_administrador)


class EditarUsuarioTests(UsuariosBase):
    def setUp(self):
        self.entrar()
        self.url = reverse("usuarios:editar", args=[self.ana.usuario.pk])

    def datos_ana(self, **cambios):
        # Edición sin tocar la contraseña
        return self.datos_usuario(username="ana", password1="", password2="", **cambios)

    def test_el_formulario_llega_precargado(self):
        form = self.client.get(self.url).context["form"]
        self.assertEqual(form.initial["area"], "PROD")
        self.assertEqual(form.initial["username"], "ana")

    def test_edita_datos_de_usuario_y_de_persona(self):
        self.client.post(
            self.url,
            self.datos_ana(first_name="Ana María", area="INV", grupos=[self.grupo.pk]),
        )
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.usuario.first_name, "Ana María")
        self.assertEqual(self.ana.area, "INV")
        self.assertEqual(list(self.ana.usuario.groups.all()), [self.grupo])

    def test_contraseña_vacia_no_la_cambia_y_una_nueva_si(self):
        self.client.post(self.url, self.datos_ana())
        self.assertTrue(
            User.objects.get(username="ana").check_password("clave-larga-123")
        )
        self.client.post(
            self.url,
            self.datos_usuario(
                username="ana",
                password1="otra-clave-nueva-55",
                password2="otra-clave-nueva-55",
            ),
        )
        self.assertTrue(
            User.objects.get(username="ana").check_password("otra-clave-nueva-55")
        )

    def test_desactivar_bloquea_el_inicio_de_sesion_y_reactivar_lo_devuelve(self):
        self.client.post(self.url, self.datos_ana(activo=None))
        self.ana.refresh_from_db()
        self.assertFalse(self.ana.activo)
        self.assertFalse(self.ana.usuario.is_active)
        self.client.logout()
        self.assertFalse(self.client.login(username="ana", password="clave-larga-123"))
        self.entrar()
        self.client.post(self.url, self.datos_ana())
        self.client.logout()
        self.assertTrue(self.client.login(username="ana", password="clave-larga-123"))

    def test_editar_un_usuario_sin_ficha_se_la_crea(self):
        self.assertFalse(hasattr(self.sin_ficha, "persona"))
        self.client.post(
            reverse("usuarios:editar", args=[self.sin_ficha.pk]),
            self.datos_usuario(username="sinficha", password1="", password2=""),
        )
        self.assertEqual(Persona.objects.get(usuario=self.sin_ficha).area, "SOP")
        self.assertEqual(Persona.objects.filter(usuario=self.sin_ficha).count(), 1)

    def test_cambiar_el_rol_de_otra_persona_funciona(self):
        self.client.post(self.url, self.datos_ana(rol="ADMIN"))
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.rol, Persona.Rol.ADMINISTRADOR)

    def test_un_administrador_no_puede_desactivarse_a_si_mismo(self):
        url = reverse("usuarios:editar", args=[self.admin.usuario.pk])
        respuesta = self.client.post(
            url,
            self.datos_usuario(
                username="admin1", rol="ADMIN", activo=None, password1="", password2=""
            ),
        )
        self.assertIn("activo", respuesta.context["form"].errors)
        self.admin.usuario.refresh_from_db()
        self.assertTrue(self.admin.usuario.is_active)

    def test_un_administrador_no_puede_quitarse_el_rol_a_si_mismo(self):
        url = reverse("usuarios:editar", args=[self.admin.usuario.pk])
        respuesta = self.client.post(
            url,
            self.datos_usuario(
                username="admin1", rol="PERSONAL", password1="", password2=""
            ),
        )
        self.assertIn("rol", respuesta.context["form"].errors)
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.rol, Persona.Rol.ADMINISTRADOR)

    def test_un_administrador_si_puede_editar_sus_otros_datos(self):
        url = reverse("usuarios:editar", args=[self.admin.usuario.pk])
        self.client.post(
            url,
            self.datos_usuario(
                username="admin1",
                rol="ADMIN",
                telefono="111",
                password1="",
                password2="",
            ),
        )
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.telefono, "111")


class GruposTests(UsuariosBase):
    def setUp(self):
        self.entrar()

    def test_listado_cuenta_miembros(self):
        self.ana.usuario.groups.add(self.grupo)
        self.luis.usuario.groups.add(self.grupo)
        respuesta = self.client.get(reverse("usuarios:grupos"))
        self.assertEqual(respuesta.context["grupos"][0].n_miembros, 2)

    def test_crear_grupo_con_miembros(self):
        self.client.post(
            reverse("usuarios:grupo_crear"),
            {
                "name": "Laboratorio",
                "miembros": [self.ana.usuario.pk, self.luis.usuario.pk],
            },
        )
        grupo = Group.objects.get(name="Laboratorio")
        self.assertEqual(
            set(grupo.user_set.all()), {self.ana.usuario, self.luis.usuario}
        )

    def test_editar_grupo_cambia_nombre_y_reemplaza_miembros(self):
        self.ana.usuario.groups.add(self.grupo)
        url = reverse("usuarios:grupo_editar", args=[self.grupo.pk])
        # El formulario llega con el miembro actual preseleccionado
        self.assertEqual(
            list(self.client.get(url).context["form"].initial["miembros"]),
            [self.ana.usuario],
        )
        self.client.post(
            url, {"name": "Campo y río", "miembros": [self.luis.usuario.pk]}
        )
        self.grupo.refresh_from_db()
        self.assertEqual(self.grupo.name, "Campo y río")
        self.assertEqual(list(self.grupo.user_set.all()), [self.luis.usuario])

    def test_vaciar_los_miembros_funciona(self):
        self.ana.usuario.groups.add(self.grupo)
        self.client.post(
            reverse("usuarios:grupo_editar", args=[self.grupo.pk]),
            {"name": "Equipo de campo"},
        )
        self.assertEqual(self.grupo.user_set.count(), 0)

    def test_nombre_repetido_o_vacio_se_rechaza(self):
        for nombre in ["Equipo de campo", ""]:
            respuesta = self.client.post(
                reverse("usuarios:grupo_crear"), {"name": nombre}
            )
            self.assertIn("name", respuesta.context["form"].errors)
        self.assertEqual(Group.objects.count(), 1)
