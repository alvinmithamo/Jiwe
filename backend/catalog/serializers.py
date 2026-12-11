from rest_framework import serializers

from .models import Episode, RentalOffer, Season, Title


class RentalOfferSerializer(serializers.ModelSerializer):
    class Meta:
        model = RentalOffer
        fields = ("id", "amount_units", "currency", "access_duration_hours")


class EpisodeSerializer(serializers.ModelSerializer):
    rental_offers = serializers.SerializerMethodField()

    class Meta:
        model = Episode
        fields = (
            "number",
            "title",
            "synopsis",
            "runtime_seconds",
            "release_date",
            "rental_offers",
        )

    def get_rental_offers(self, episode: Episode) -> list[dict]:
        offers = getattr(episode, "active_offers", None)
        if offers is None:
            offers = episode.rental_offers.filter(is_active=True)
        return RentalOfferSerializer(offers, many=True).data


class SeasonSerializer(serializers.ModelSerializer):
    episodes = EpisodeSerializer(many=True, read_only=True)
    rental_offers = serializers.SerializerMethodField()

    class Meta:
        model = Season
        fields = ("number", "name", "rental_offers", "episodes")

    def get_rental_offers(self, season: Season) -> list[dict]:
        offers = getattr(season, "active_offers", None)
        if offers is None:
            offers = season.rental_offers.filter(is_active=True)
        return RentalOfferSerializer(offers, many=True).data


class TitleListSerializer(serializers.ModelSerializer):
    producer = serializers.CharField(source="producer.display_name", read_only=True)
    genres = serializers.SlugRelatedField(
        many=True,
        read_only=True,
        slug_field="slug",
    )
    rental_offers = serializers.SerializerMethodField()

    class Meta:
        model = Title
        fields = (
            "slug",
            "title",
            "kind",
            "synopsis",
            "synopsis_sw",
            "original_language",
            "release_year",
            "content_rating",
            "runtime_seconds",
            "poster_url",
            "trailer_url",
            "producer",
            "genres",
            "rental_offers",
        )

    def get_rental_offers(self, title: Title) -> list[dict]:
        offers = getattr(title, "active_offers", None)
        if offers is None:
            offers = title.rental_offers.filter(is_active=True)
        return RentalOfferSerializer(offers, many=True).data


class TitleDetailSerializer(TitleListSerializer):
    seasons = serializers.SerializerMethodField()

    class Meta(TitleListSerializer.Meta):
        fields = TitleListSerializer.Meta.fields + ("seasons",)

    def get_seasons(self, title: Title) -> list[dict]:
        seasons = getattr(title, "ordered_seasons", None)
        if seasons is None:
            seasons = (
                title.seasons.order_by("number")
                .prefetch_related("episodes")
            )
        return SeasonSerializer(seasons, many=True).data


class CatalogQuerySerializer(serializers.Serializer):
    genre = serializers.SlugField(required=False)
    kind = serializers.ChoiceField(
        choices=Title.Kind.choices,
        required=False,
    )
    language = serializers.CharField(max_length=12, required=False)
    search = serializers.CharField(max_length=100, required=False)
    min_price = serializers.IntegerField(min_value=0, required=False)
    max_price = serializers.IntegerField(min_value=0, required=False)

    def validate(self, attrs):
        min_price = attrs.get("min_price")
        max_price = attrs.get("max_price")
        if (
            min_price is not None
            and max_price is not None
            and min_price > max_price
        ):
            raise serializers.ValidationError(
                {"max_price": "Must be greater than or equal to min_price."}
            )
        return attrs
