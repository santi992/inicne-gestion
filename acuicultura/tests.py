from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from personal.models import Persona
from tareas.models import Tarea

from .models import ControlDiario, Estanque, Lote


class AcuiculturaBase(TestCase):
    """Datos de partida: un admin, personal de Producción y de Soporte, un estanque."""

    @classmethod
    def setUpTestData(cls):
        cls.hoy = timezone.localdate()
        cls.admin = Persona.objects.create(
            usuario=User.objects.create_user("admin1", password="clave123"),
            area="COORD",
            rol=Persona.Rol.ADMINISTRADOR,
        )
        cls.ana = Persona.objects.create(
            usuario=User.objects.create_user("ana", password="clave123"), area="PROD"
        )
        cls.marta = Persona.objects.create(
            usuario=User.objects.create_user("marta", password="clave123"), area="SOP"
        )
        cls.estanque = Estanque.objects.create(
            nombre="Estanque 1", capacidad_litros=500
        )
        Lote.objects.create(especie="Pacú", cantidad=40, estanque=cls.estanque)
        Lote.objects.create(
            especie="Surubí", cantidad=99, estanque=cls.estanque, activo=False
        )

    def entrar(self, usuario="ana"):
        self.client.login(username=usuario, password="clave123")

    def datos_control(self, **cambios):
        """
        Datos válidos de un control sin fallas. En HTML una casilla tildada
        se manda como "on" y una destildada directamente no se manda, por
        eso para simular una falla hay que BORRAR la clave, no ponerla en False.
        """
        datos = {
            "fecha": self.hoy.isoformat(),
            "turno": "M",
            "estanque": self.estanque.pk,
            "aireadores_ok": "on",
            "bombas_ok": "on",
            "flujo_agua_ok": "on",
            "energia_ok": "on",
            "alarmas_ok": "on",
            "temperatura": "26.5",
            "oxigeno_disuelto": "6.2",
            "ph": "7.1",
            "conductividad": "300",
            "hora_alimentacion": "09:30",
            "cantidad_alimento": "0.5",
            "estado_general": "BUENO",
            "mortalidad": "0",
            "novedades": "",
        }
        datos.update(cambios)
        # Un valor None significa "esta casilla no se manda" (destildada)
        return {k: v for k, v in datos.items() if v is not None}


class AccesoTests(AcuiculturaBase):
    def test_sin_sesion_todo_redirige_al_login(self):
        for nombre in ["estanques", "controles", "control_crear"]:
            respuesta = self.client.get(reverse(f"acuicultura:{nombre}"))
            self.assertEqual(respuesta.status_code, 302, nombre)
            self.assertIn("/ingresar/", respuesta.url)

    def test_personal_no_puede_crear_estanques_ni_lotes(self):
        self.entrar("ana")
        for nombre in ["estanque_crear", "lote_crear"]:
            self.assertEqual(
                self.client.get(reverse(f"acuicultura:{nombre}")).status_code, 403
            )
        # Tampoco enviándolo a mano
        self.client.post(reverse("acuicultura:estanque_crear"), {"nombre": "Colado"})
        self.assertFalse(Estanque.objects.filter(nombre="Colado").exists())

    def test_administrador_crea_estanque_y_lote(self):
        self.entrar("admin1")
        self.client.post(
            reverse("acuicultura:estanque_crear"), {"nombre": "Estanque 2"}
        )
        nuevo = Estanque.objects.get(nombre="Estanque 2")
        self.client.post(
            reverse("acuicultura:lote_crear"),
            {
                "especie": "Dorado",
                "cantidad": 10,
                "estanque": nuevo.pk,
                "fecha_ingreso": self.hoy.isoformat(),
                "activo": "on",
            },
        )
        self.assertTrue(Lote.objects.filter(especie="Dorado", estanque=nuevo).exists())

    def test_usuario_sin_ficha_de_persona_no_puede_cargar_controles(self):
        User.objects.create_user("sinficha", password="clave123")
        self.entrar("sinficha")
        respuesta = self.client.post(
            reverse("acuicultura:control_crear"), self.datos_control()
        )
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(ControlDiario.objects.count(), 0)


class RegistrarControlTests(AcuiculturaBase):
    def test_control_sin_fallas_no_crea_tarea(self):
        self.entrar("ana")
        respuesta = self.client.post(
            reverse("acuicultura:control_crear"), self.datos_control()
        )
        control = ControlDiario.objects.get()
        self.assertRedirects(
            respuesta, reverse("acuicultura:control_detalle", args=[control.pk])
        )
        self.assertIsNone(control.tarea_mantenimiento)
        self.assertEqual(Tarea.objects.count(), 0)

    def test_el_responsable_sale_de_la_sesion_y_no_se_puede_falsificar(self):
        self.entrar("ana")
        # Intento cargarlo "a nombre" del administrador
        self.client.post(
            reverse("acuicultura:control_crear"),
            self.datos_control(responsable=self.admin.pk),
        )
        self.assertEqual(ControlDiario.objects.get().responsable, self.ana)

    def test_falla_sin_responsable_de_mantenimiento_se_rechaza_y_no_guarda_nada(self):
        self.entrar("ana")
        respuesta = self.client.post(
            reverse("acuicultura:control_crear"), self.datos_control(bombas_ok=None)
        )
        self.assertEqual(respuesta.status_code, 200)  # vuelve al formulario
        self.assertIn("responsable_mantenimiento", respuesta.context["form"].errors)
        self.assertEqual(ControlDiario.objects.count(), 0)
        self.assertEqual(Tarea.objects.count(), 0)

    def test_falla_crea_tarea_de_soporte_con_prioridad_alta_enlazada(self):
        self.entrar("ana")
        self.client.post(
            reverse("acuicultura:control_crear"),
            self.datos_control(
                aireadores_ok=None, responsable_mantenimiento=self.marta.pk
            ),
        )
        control = ControlDiario.objects.get()
        tarea = control.tarea_mantenimiento
        self.assertIsNotNone(tarea)
        self.assertEqual(tarea.area, "SOP")
        self.assertEqual(tarea.prioridad, Tarea.Prioridad.ALTA)
        self.assertEqual(tarea.responsable, self.marta)
        self.assertEqual(tarea.fecha_limite, self.hoy)
        self.assertIn("Aireadores", tarea.descripcion)
        # Aparece en el tablero con alerta (vence hoy => por vencer)
        self.assertIn(tarea, Tarea.objects.visibles_en_tablero())
        self.assertEqual(tarea.nivel_alerta, "por_vencer")
        self.assertFalse(control.soporte_vital_ok)

    def test_carga_tardia_no_crea_una_tarea_ya_vencida(self):
        self.entrar("ana")
        antes = (self.hoy - timedelta(days=3)).isoformat()
        self.client.post(
            reverse("acuicultura:control_crear"),
            self.datos_control(
                fecha=antes, bombas_ok=None, responsable_mantenimiento=self.marta.pk
            ),
        )
        self.assertEqual(Tarea.objects.get().fecha_limite, self.hoy)

    def test_no_se_repite_estanque_fecha_y_turno_ni_se_crea_otra_tarea(self):
        self.entrar("ana")
        url = reverse("acuicultura:control_crear")
        self.client.post(url, self.datos_control())
        # Segundo intento, igual pero con falla: debe rechazarse entero
        respuesta = self.client.post(
            url,
            self.datos_control(bombas_ok=None, responsable_mantenimiento=self.marta.pk),
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(ControlDiario.objects.count(), 1)
        self.assertEqual(Tarea.objects.count(), 0)

    def test_otro_turno_del_mismo_dia_si_se_permite(self):
        self.entrar("ana")
        url = reverse("acuicultura:control_crear")
        self.client.post(url, self.datos_control(turno="M"))
        self.client.post(url, self.datos_control(turno="T"))
        self.assertEqual(ControlDiario.objects.count(), 2)

    def test_fecha_futura_se_rechaza(self):
        self.entrar("ana")
        manana = (self.hoy + timedelta(days=1)).isoformat()
        respuesta = self.client.post(
            reverse("acuicultura:control_crear"), self.datos_control(fecha=manana)
        )
        self.assertIn("fecha", respuesta.context["form"].errors)
        self.assertEqual(ControlDiario.objects.count(), 0)

    def test_mediciones_fuera_de_rango_se_rechazan(self):
        self.entrar("ana")
        for campo, valor in [
            ("ph", "70"),
            ("temperatura", "-5"),
            ("oxigeno_disuelto", "99"),
        ]:
            respuesta = self.client.post(
                reverse("acuicultura:control_crear"),
                self.datos_control(**{campo: valor}),
            )
            self.assertIn(campo, respuesta.context["form"].errors, campo)
        self.assertEqual(ControlDiario.objects.count(), 0)

    def test_las_mediciones_son_opcionales(self):
        self.entrar("ana")
        self.client.post(
            reverse("acuicultura:control_crear"),
            self.datos_control(
                temperatura="",
                oxigeno_disuelto="",
                ph="",
                conductividad="",
                hora_alimentacion="",
                cantidad_alimento="",
            ),
        )
        self.assertEqual(ControlDiario.objects.count(), 1)

    def test_el_estanque_llega_preelegido_desde_el_panel(self):
        self.entrar("ana")
        respuesta = self.client.get(
            reverse("acuicultura:control_crear"), {"estanque": self.estanque.pk}
        )
        self.assertEqual(
            respuesta.context["form"].initial["estanque"], self.estanque.pk
        )

    def test_se_propone_a_alguien_de_soporte_como_responsable(self):
        self.entrar("ana")
        respuesta = self.client.get(reverse("acuicultura:control_crear"))
        campo = respuesta.context["form"].fields["responsable_mantenimiento"]
        self.assertEqual(campo.initial, self.marta.pk)


class ListadosTests(AcuiculturaBase):
    def setUp(self):
        self.entrar("ana")
        # Un control sano y otro con falla, en estanques distintos
        self.otro = Estanque.objects.create(nombre="Estanque 2")
        self.sano = ControlDiario.objects.create(
            fecha=self.hoy, turno="M", estanque=self.estanque, responsable=self.ana
        )
        self.fallido = ControlDiario.objects.create(
            fecha=self.hoy,
            turno="M",
            estanque=self.otro,
            responsable=self.ana,
            bombas_ok=False,
        )

    def test_filtro_solo_fallas(self):
        respuesta = self.client.get(reverse("acuicultura:controles"), {"fallas": "1"})
        self.assertEqual(list(respuesta.context["object_list"]), [self.fallido])

    def test_filtro_por_estanque(self):
        respuesta = self.client.get(
            reverse("acuicultura:controles"), {"estanque": self.estanque.pk}
        )
        self.assertEqual(list(respuesta.context["object_list"]), [self.sano])

    def test_filtro_con_basura_no_rompe(self):
        respuesta = self.client.get(
            reverse("acuicultura:controles"), {"estanque": "abc"}
        )
        self.assertEqual(respuesta.status_code, 200)

    def test_panel_cuenta_solo_los_peces_de_lotes_activos_y_muestra_el_ultimo_control(
        self,
    ):
        respuesta = self.client.get(reverse("acuicultura:estanques"))
        por_nombre = {e.nombre: e for e in respuesta.context["estanques"]}
        self.assertEqual(
            por_nombre["Estanque 1"].peces, 40
        )  # el lote de 99 está inactivo
        self.assertEqual(por_nombre["Estanque 1"].ultimo_control, self.sano)
        self.assertEqual(por_nombre["Estanque 2"].ultimo_control, self.fallido)
        self.assertContains(respuesta, "con fallas")

    def test_detalle_muestra_la_tarea_de_la_falla(self):
        tarea = Tarea.objects.create(
            titulo="Revisar soporte vital: Estanque 2",
            area="SOP",
            responsable=self.marta,
            fecha_limite=self.hoy,
        )
        self.fallido.tarea_mantenimiento = tarea
        self.fallido.save()
        respuesta = self.client.get(
            reverse("acuicultura:control_detalle", args=[self.fallido.pk])
        )
        self.assertContains(respuesta, "Revisar soporte vital")
        self.assertContains(respuesta, "Falla detectada")
