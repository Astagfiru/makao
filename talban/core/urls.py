from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("o-sayte/", views.about, name="about"),
    path("kontakty/", views.contacts, name="contacts"),
    path("konfidentsialnost/", views.privacy, name="privacy"),
    path("lang/<slug:code>/", views.set_language, name="set_language"),
    path("robots.txt", views.robots_txt, name="robots"),
    path("ai/eherde/", views.ai_greeting, name="ai_greeting"),
]
