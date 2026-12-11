from django.shortcuts import render

# Create your views here.
from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector
from django.db import connection
from django.db.models import Exists, OuterRef, Prefetch, Q
from rest_framework import generics
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Episode, RentalOffer, Season, Title
from .serializers import (
    CatalogQuerySerializer,
    TitleDetailSerializer,
    TitleListSerializer,
)


def active_offers():
    return RentalOffer.objects.filter(is_active=True).order_by("amount_units", "pk")


def public_titles():
    return (
        Title.objects.filter(status=Title.Status.LIVE)
        .select_related("producer")
        .prefetch_related(
            "genres",
            Prefetch(
                "rental_offers",
                queryset=active_offers(),
                to_attr="active_offers",
            ),
        )
    )


def apply_search(queryset, term):
    if connection.vendor == "postgresql":
        vector = (
            SearchVector("title", weight="A", config="simple")
            + SearchVector(
                "synopsis",
                "synopsis_sw",
                weight="B",
                config="simple",
            )
        )
        query = SearchQuery(term, search_type="websearch", config="simple")
        return (
            queryset.annotate(search_rank=SearchRank(vector, query))
            .filter(search_rank__gt=0)
            .order_by("-search_rank", "-published_at", "title")
        )

    return queryset.filter(
        Q(title__icontains=term)
        | Q(synopsis__icontains=term)
        | Q(synopsis_sw__icontains=term)
    )


def filtered_titles(query_params):
    serializer = CatalogQuerySerializer(data=query_params)
    serializer.is_valid(raise_exception=True)
    filters = serializer.validated_data
    queryset = public_titles()

    if kind := filters.get("kind"):
        queryset = queryset.filter(kind=kind)
    if language := filters.get("language"):
        queryset = queryset.filter(original_language__iexact=language.strip())
    if genre := filters.get("genre"):
        queryset = queryset.filter(genres__slug=genre)

    min_price = filters.get("min_price")
    max_price = filters.get("max_price")
    if min_price is not None or max_price is not None:
        offers = RentalOffer.objects.filter(is_active=True).filter(
            Q(title_id=OuterRef("pk"))
            | Q(season__title_id=OuterRef("pk"))
            | Q(episode__season__title_id=OuterRef("pk"))
        )
        if min_price is not None:
            offers = offers.filter(amount_units__gte=min_price)
        if max_price is not None:
            offers = offers.filter(amount_units__lte=max_price)
        queryset = queryset.filter(Exists(offers))

    if term := filters.get("search", "").strip():
        queryset = apply_search(queryset, term)

    return queryset.distinct()


class CatalogPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class TitleListView(generics.ListAPIView):
    permission_classes = [AllowAny]
    serializer_class = TitleListSerializer
    pagination_class = CatalogPagination

    def get_queryset(self):
        return filtered_titles(self.request.query_params).order_by(
            "-published_at",
            "title",
        )


class TitleDetailView(generics.RetrieveAPIView):
    permission_classes = [AllowAny]
    serializer_class = TitleDetailSerializer
    lookup_field = "slug"
    lookup_url_kwarg = "slug"

    def get_queryset(self):
        episode_queryset = Episode.objects.order_by("number").prefetch_related(
            Prefetch(
                "rental_offers",
                queryset=active_offers(),
                to_attr="active_offers",
            )
        )
        season_queryset = (
            Season.objects.order_by("number")
            .prefetch_related(
                Prefetch(
                    "rental_offers",
                    queryset=active_offers(),
                    to_attr="active_offers",
                ),
                Prefetch("episodes", queryset=episode_queryset),
            )
        )
        return public_titles().prefetch_related(
            Prefetch(
                "seasons",
                queryset=season_queryset,
                to_attr="ordered_seasons",
            )
        )


class HomeView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        queryset = public_titles()

        def serialize(row_queryset):
            titles = row_queryset.order_by("-published_at", "title")[:8]
            return TitleListSerializer(titles, many=True).data

        return Response(
            {
                "new_releases": serialize(queryset),
                "films": serialize(queryset.filter(kind=Title.Kind.FILM)),
                "series": serialize(queryset.filter(kind=Title.Kind.SERIES)),
            }
        )
