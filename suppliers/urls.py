from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="supplier_index"),
    path("<int:pk>/", views.detail, name="supplier_detail"),
]
