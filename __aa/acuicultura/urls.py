from django.urls import path

from . import views

# el espacio de nombres permite escribir {% url 'acuicultura:estanques' %} sin que se confunda con otras apps.
app_name = "acuicultura"

urlpatterns = [
    path("", views.EstanqueListView.as_view(), name="estanques"),
    path("estanques/nuevo/", views.EstanqueCreateView.as_view(), name="estanque_crear"),
    path(
        "estanques/<int:pk>/editar/",
        views.EstanqueUpdateView.as_view(),
        name="estanque_editar",
    ),
    path("lotes/nuevo/", views.LoteCreateView.as_view(), name="lote_crear"),
    path("lotes/<int:pk>/editar/", views.LoteUpdateView.as_view(), name="lote_editar"),
    path("controles/", views.ControlListView.as_view(), name="controles"),
    path("controles/nuevo/", views.ControlCreateView.as_view(), name="control_crear"),
    path(
        "controles/<int:pk>/", views.ControlDetailView.as_view(), name="control_detalle"
    ),
]
