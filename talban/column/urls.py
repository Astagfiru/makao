from django.urls import path

from . import views

app_name = "column"

urlpatterns = [
    path("kolonka-redaktora/", views.column_home, name="home"),
    path("kolonka-redaktora/<slug:slug>/", views.publication_detail, name="publication"),
]
