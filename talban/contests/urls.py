from django.urls import path

from . import views

app_name = "contests"

urlpatterns = [
    path("konkursy/", views.contest_list, name="list"),
    path("konkursy/oplata/", views.payment_redirect, name="payment_redirect"),
    path("konkursy/zayavka-prinyata/", views.application_success, name="success"),
    path("konkursy/payanyway/pay/", views.payanyway_pay, name="payanyway_pay"),
    path("konkursy/payanyway/success/", views.payanyway_success, name="payanyway_success"),
    path("konkursy/payanyway/fail/", views.payanyway_fail, name="payanyway_fail"),
    path("konkursy/yookassa/return/", views.yookassa_return, name="yookassa_return"),
    path("api/payments/yookassa/webhook", views.yookassa_webhook, name="yookassa_webhook"),
    path("konkursy/robokassa/result/", views.robokassa_result, name="robokassa_result"),
    path("konkursy/robokassa/success/", views.robokassa_success, name="robokassa_success"),
    path("konkursy/robokassa/fail/", views.robokassa_fail, name="robokassa_fail"),
    path("konkursy/dokumenty/", views.documents, name="documents"),
    path("konkursy/dokumenty/<slug:document>/", views.document_detail, name="document"),
]
