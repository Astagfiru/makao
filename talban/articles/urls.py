from django.urls import path

from . import views
from .feeds import LatestArticlesFeed

app_name = "articles"

urlpatterns = [
    path("", views.home, name="home"),
    path("materialy/", views.article_list, name="list"),
    path("materialy/<slug:slug>/", views.article_detail, name="detail"),
    path("rubrika/<slug:slug>/", views.rubric_detail, name="rubric"),
    path("poisk/", views.search, name="search"),
    path("rss/", LatestArticlesFeed(), name="feed"),
]
