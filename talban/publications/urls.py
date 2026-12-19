from django.urls import path

from . import views

app_name = "publications"

urlpatterns = [
    path("publikaciya/", views.start, name="start"),
    path("publikaciya/oferta/", views.offer, name="offer"),
    path("publikaciya/yookassa/return/", views.yookassa_return, name="yookassa_return"),
    path("sertifikat/", views.cert_lookup, name="cert_lookup"),
    path("c/<str:reg_number>/", views.verify_certificate, name="verify_certificate"),
    path("draft/workspace/", views.workspace, name="workspace"),
    path("draft/pay/", views.start_payment, name="start_payment"),
    path("draft/upload/", views.upload_document, name="upload"),
    path("draft/status/", views.status_json, name="status"),
    path("draft/save/", views.save_draft, name="save"),
    path("draft/publish/", views.publish_draft, name="publish"),
    path("draft/certificate/", views.download_certificate, name="certificate"),
    path("draft/<str:token>/", views.magic_link_entry, name="magic_link"),
]
