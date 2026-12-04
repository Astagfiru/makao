from django.urls import path

from . import views

app_name = "contests"

urlpatterns = [
    path("konkursy/", views.contest_list, name="list"),
    path("konkursy/zayavka-prinyata/", views.application_success, name="success"),
    path("konkursy/dokumenty/", views.documents, name="documents"),
    path("konkursy/dokumenty/<slug:document>/", views.document_detail, name="document"),
]
