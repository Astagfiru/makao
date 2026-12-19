from django.urls import path

from . import views

app_name = "courses"

urlpatterns = [
    path("kursy/", views.catalog, name="catalog"),
    path("kursy/oferta/", views.offer, name="offer"),
    path("kursy/vhod/", views.lk_login, name="lk_login"),
    path("kursy/dostup/<str:token>/", views.token_entry, name="token_entry"),
    path("kursy/yookassa/return/", views.yookassa_return, name="yookassa_return"),
    path("kursy/kabinet/", views.lk, name="lk"),
    path("kursy/kabinet/urok/<int:lesson_id>/complete/", views.toggle_lesson_complete, name="toggle_complete"),
    path("kursy/kabinet/zadanie/", views.complete_assignment, name="complete_assignment"),
    path("kursy/kabinet/sertifikat/", views.download_certificate, name="download_certificate"),
    path("kursy/kabinet/video/<int:lesson_id>/", views.stream_lesson_video, name="stream_video"),
    path("kursy/<slug:slug>/", views.detail, name="detail"),
]
