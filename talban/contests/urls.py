from django.urls import path

from . import views

app_name = "contests"

urlpatterns = [
    path("konkursy/", views.contest_list, name="list"),
]
