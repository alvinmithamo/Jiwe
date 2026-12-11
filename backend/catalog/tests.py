from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from producers.models import ProducerProfile

from .models import Episode, Genre, RentalOffer, Season, Title, VideoAsset


class CatalogConstraintTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("+254700000001")
        self.producer = ProducerProfile.objects.create(
            user=user,
            display_name="Test Producer",
        )
        self.title = Title.objects.create(
            producer=self.producer,
            title="Test Film",
            slug="test-film",
            kind=Title.Kind.FILM,
        )

    def test_rental_offer_rejects_zero_price(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            RentalOffer.objects.create(
                title=self.title,
                amount_units=0,
            )

    def test_video_asset_must_belong_to_exactly_one_content_item(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            VideoAsset.objects.create(
                provider="test",
                provider_asset_id="invalid-asset",
            )

    def test_season_and_episode_can_have_distinct_rental_offers(self):
        series = Title.objects.create(
            producer=self.producer,
            title="Test Series",
            slug="test-series",
            kind=Title.Kind.SERIES,
        )
        season = Season.objects.create(title=series, number=1)
        episode = Episode.objects.create(
            season=season,
            number=1,
            title="Pilot",
        )

        season_offer = RentalOffer.objects.create(
            season=season,
            amount_units=200,
        )
        episode_offer = RentalOffer.objects.create(
            episode=episode,
            amount_units=50,
        )

        self.assertEqual(season_offer.season, season)
        self.assertEqual(episode_offer.episode, episode)

    def test_rental_offer_requires_exactly_one_target(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            RentalOffer.objects.create(amount_units=100)

    def test_only_one_active_offer_per_target_and_currency(self):
        RentalOffer.objects.create(title=self.title, amount_units=100)

        with self.assertRaises(IntegrityError), transaction.atomic():
            RentalOffer.objects.create(title=self.title, amount_units=120)


class PublicCatalogApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        user = User.objects.create_user("+254700000007")
        producer = ProducerProfile.objects.create(
            user=user,
            display_name="Public Producer",
        )
        self.genre = Genre.objects.create(name="Drama", slug="drama")
        self.film = Title.objects.create(
            producer=producer,
            title="Mto wa Siri",
            slug="mto-wa-siri",
            kind=Title.Kind.FILM,
            status=Title.Status.LIVE,
            synopsis="A mystery in Nairobi",
            synopsis_sw="Hadithi kuhusu mto wa siri",
            original_language="sw",
            published_at=timezone.now(),
        )
        self.film.genres.add(self.genre)
        RentalOffer.objects.create(title=self.film, amount_units=150)
        VideoAsset.objects.create(
            title=self.film,
            provider="private-provider",
            provider_asset_id="private-full-film-id",
            status=VideoAsset.Status.READY,
        )

        self.series = Title.objects.create(
            producer=producer,
            title="The Series",
            slug="the-series",
            kind=Title.Kind.SERIES,
            status=Title.Status.LIVE,
            published_at=timezone.now(),
        )
        season = Season.objects.create(title=self.series, number=1)
        RentalOffer.objects.create(season=season, amount_units=300)
        episode = Episode.objects.create(
            season=season,
            number=1,
            title="Pilot",
        )
        RentalOffer.objects.create(episode=episode, amount_units=50)

        Title.objects.create(
            producer=producer,
            title="Unpublished Film",
            slug="unpublished-film",
            kind=Title.Kind.FILM,
            status=Title.Status.IN_REVIEW,
        )

    def test_list_exposes_only_live_titles_and_not_private_video_assets(self):
        response = self.client.get("/api/catalog/titles/")

        self.assertEqual(response.status_code, 200)
        titles = response.json()["results"]
        self.assertEqual({title["slug"] for title in titles}, {
            "mto-wa-siri",
            "the-series",
        })
        self.assertNotIn("video_assets", response.content.decode())
        self.assertNotIn("private-full-film-id", response.content.decode())

    def test_list_filters_by_kind_genre_language_price_and_swahili_search(self):
        response = self.client.get(
            "/api/catalog/titles/",
            {
                "kind": "film",
                "genre": "drama",
                "language": "sw",
                "min_price": 100,
                "max_price": 200,
                "search": "siri",
            },
        )

        self.assertEqual(response.status_code, 200)
        titles = response.json()["results"]
        self.assertEqual([title["slug"] for title in titles], ["mto-wa-siri"])

    def test_price_range_must_match_one_offer(self):
        response = self.client.get(
            "/api/catalog/titles/",
            {"min_price": 200, "max_price": 250},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["results"], [])

    def test_detail_includes_series_seasons_and_episode_offers(self):
        response = self.client.get("/api/catalog/titles/the-series/")

        self.assertEqual(response.status_code, 200)
        series = response.json()
        self.assertEqual(series["seasons"][0]["number"], 1)
        self.assertEqual(
            series["seasons"][0]["rental_offers"][0]["amount_units"],
            300,
        )
        self.assertEqual(
            series["seasons"][0]["episodes"][0]["rental_offers"][0][
                "amount_units"
            ],
            50,
        )

    def test_detail_does_not_expose_unpublished_title(self):
        response = self.client.get("/api/catalog/titles/unpublished-film/")

        self.assertEqual(response.status_code, 404)

    def test_home_contains_live_title_rows(self):
        response = self.client.get("/api/catalog/home/")

        self.assertEqual(response.status_code, 200)
        home = response.json()
        self.assertEqual(len(home["films"]), 1)
        self.assertEqual(len(home["series"]), 1)
        self.assertEqual(len(home["new_releases"]), 2)

    def test_invalid_price_range_returns_validation_error(self):
        response = self.client.get(
            "/api/catalog/titles/",
            {"min_price": 200, "max_price": 100},
        )

        self.assertEqual(response.status_code, 400)
