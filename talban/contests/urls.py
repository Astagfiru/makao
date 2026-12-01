from django.urls import path

from . import views

app_name = "contests"

urlpatterns = [
    path("konkursy/", views.contest_list, name="list"),
    path("konkursy/dokumenty/", views.documents, name="documents"),
    path("konkursy/dokumenty/<slug:document>/", views.document_detail, name="document"),
    path("konkursy/<slug:slug>/", views.contest_detail, name="detail"),
    path("konkursy/<slug:slug>/demo-zayavka/", views.demo_application, name="demo_application"),
]
