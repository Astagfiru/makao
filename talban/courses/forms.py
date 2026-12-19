"""Forms for enrolling in a paid course and recovering LK access by email."""
from __future__ import annotations

from django import forms


class CourseEnrollForm(forms.Form):
    student_full_name = forms.CharField(
        label="ФИО полностью (для сертификата)",
        max_length=180,
        widget=forms.TextInput(attrs={"placeholder": "Иванова Мария Петровна", "autocomplete": "name"}),
    )
    student_email = forms.EmailField(
        label="Электронная почта (придёт ссылка доступа и сертификат)",
        max_length=254,
        widget=forms.EmailInput(attrs={"placeholder": "name@example.ru", "autocomplete": "email"}),
    )
    student_position = forms.CharField(
        label="Должность или статус (необязательно)",
        max_length=180,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Учитель якутского языка / студент / слушатель"}),
    )
    student_institution = forms.CharField(
        label="Учреждение, город или улус (необязательно)",
        max_length=220,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "г. Якутск"}),
    )
    consent_offer = forms.BooleanField(
        label="Принимаю условия публичной оферты на обучение",
        required=True,
    )
    consent_pdn = forms.BooleanField(
        label="Даю согласие на обработку персональных данных",
        required=True,
    )


class CourseLoginForm(forms.Form):
    email = forms.EmailField(
        label="Электронная почта, указанная при оплате",
        max_length=254,
        widget=forms.EmailInput(attrs={"placeholder": "name@example.ru", "autocomplete": "email"}),
    )
