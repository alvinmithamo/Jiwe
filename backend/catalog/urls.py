from django.urls import path

from .views import HomeView, TitleDetailView, TitleListView


app_name = "catalog"

urlpatterns = [
    path("home/", HomeView.as_view(), name="home"),
    path("titles/", TitleListView.as_view(), name="title-list"),
    path("titles/<slug:slug>/", TitleDetailView.as_view(), name="title-detail"),
]
