from django.urls import path

from . import views_usuarios as views

# el espacio de nombres se llama "usuarios" en lugar de "personal"
app_name = "usuarios"

urlpatterns = [
    path("", views.UsuarioListView.as_view(), name="lista"),
    path("nuevo/", views.UsuarioCreateView.as_view(), name="crear"),
    path("<int:pk>/", views.UsuarioDetailView.as_view(), name="detalle"),
    path("<int:pk>/editar/", views.UsuarioUpdateView.as_view(), name="editar"),
    # "grupos/" va antes de cualquier ruta con <pk> suelto, para no confundirse
    path("grupos/", views.GrupoListView.as_view(), name="grupos"),
    path("grupos/nuevo/", views.GrupoCreateView.as_view(), name="grupo_crear"),
    path(
        "grupos/<int:pk>/editar/", views.GrupoUpdateView.as_view(), name="grupo_editar"
    ),
]
