from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class Genre(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=90, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Title(models.Model):
    class Kind(models.TextChoices):
        FILM = "film", "Film"
        SERIES = "series", "Series"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        IN_REVIEW = "in_review", "In review"
        LIVE = "live", "Live"
        REJECTED = "rejected", "Rejected"
        TAKEN_DOWN = "taken_down", "Taken down"

    producer = models.ForeignKey(
        "producers.ProducerProfile",
        on_delete=models.PROTECT,
        related_name="titles",
    )
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    synopsis = models.TextField(blank=True)
    synopsis_sw = models.TextField(blank=True)
    original_language = models.CharField(max_length=12, default="sw")
    release_year = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1888), MaxValueValidator(2200)],
    )
    content_rating = models.CharField(max_length=24, blank=True)
    runtime_seconds = models.PositiveIntegerField(null=True, blank=True)
    poster_url = models.URLField(max_length=1000, blank=True)
    trailer_url = models.URLField(max_length=1000, blank=True)
    genres = models.ManyToManyField(Genre, related_name="titles", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-published_at", "title"]
        indexes = [
            models.Index(fields=["status", "kind", "published_at"]),
            models.Index(fields=["producer", "status"]),
        ]

    def __str__(self):
        return self.title


class Season(models.Model):
    title = models.ForeignKey(
        Title,
        on_delete=models.CASCADE,
        related_name="seasons",
    )
    number = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=160, blank=True)

    class Meta:
        ordering = ["title", "number"]
        constraints = [
            models.UniqueConstraint(
                fields=["title", "number"],
                name="catalog_unique_season_number",
            ),
            models.CheckConstraint(
                condition=Q(number__gte=1),
                name="catalog_season_number_positive",
            ),
        ]

    def __str__(self):
        return f"{self.title} - Season {self.number}"


class Episode(models.Model):
    season = models.ForeignKey(
        Season,
        on_delete=models.CASCADE,
        related_name="episodes",
    )
    number = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=200)
    synopsis = models.TextField(blank=True)
    runtime_seconds = models.PositiveIntegerField(null=True, blank=True)
    release_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["season", "number"]
        constraints = [
            models.UniqueConstraint(
                fields=["season", "number"],
                name="catalog_unique_episode_number",
            ),
            models.CheckConstraint(
                condition=Q(number__gte=1),
                name="catalog_episode_number_positive",
            ),
        ]

    def __str__(self):
        return f"{self.season} - Episode {self.number}: {self.title}"


class VideoAsset(models.Model):
    class Status(models.TextChoices):
        PROCESSING = "processing", "Processing"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    title = models.ForeignKey(
        Title,
        on_delete=models.CASCADE,
        related_name="video_assets",
        null=True,
        blank=True,
    )
    episode = models.ForeignKey(
        Episode,
        on_delete=models.CASCADE,
        related_name="video_assets",
        null=True,
        blank=True,
    )
    provider = models.CharField(max_length=40)
    provider_asset_id = models.CharField(max_length=200, unique=True)
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PROCESSING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(title__isnull=False, episode__isnull=True)
                    | Q(title__isnull=True, episode__isnull=False)
                ),
                name="catalog_video_asset_one_content",
            ),
        ]

    def __str__(self):
        return f"{self.provider}:{self.provider_asset_id}"


class SubtitleTrack(models.Model):
    class Status(models.TextChoices):
        PROCESSING = "processing", "Processing"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    title = models.ForeignKey(
        Title,
        on_delete=models.CASCADE,
        related_name="subtitle_tracks",
        null=True,
        blank=True,
    )
    episode = models.ForeignKey(
        Episode,
        on_delete=models.CASCADE,
        related_name="subtitle_tracks",
        null=True,
        blank=True,
    )
    language_code = models.CharField(max_length=12)
    label = models.CharField(max_length=80, blank=True)
    file_url = models.URLField(max_length=1000)
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PROCESSING,
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(title__isnull=False, episode__isnull=True)
                    | Q(title__isnull=True, episode__isnull=False)
                ),
                name="catalog_subtitle_one_content",
            ),
            models.UniqueConstraint(
                fields=["title", "language_code"],
                condition=Q(title__isnull=False),
                name="catalog_title_subtitle_language_unique",
            ),
            models.UniqueConstraint(
                fields=["episode", "language_code"],
                condition=Q(episode__isnull=False),
                name="catalog_episode_subtitle_language_unique",
            ),
        ]

    def __str__(self):
        return f"{self.language_code} subtitles"


class RentalOffer(models.Model):
    title = models.ForeignKey(
        Title,
        on_delete=models.CASCADE,
        related_name="rental_offers",
        null=True,
        blank=True,
    )
    season = models.ForeignKey(
        Season,
        on_delete=models.CASCADE,
        related_name="rental_offers",
        null=True,
        blank=True,
    )
    episode = models.ForeignKey(
        Episode,
        on_delete=models.CASCADE,
        related_name="rental_offers",
        null=True,
        blank=True,
    )
    amount_units = models.PositiveBigIntegerField(
        validators=[MinValueValidator(1)]
    )
    currency = models.CharField(max_length=3, default="KES")
    access_duration_hours = models.PositiveIntegerField(default=48)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title", "amount_units"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(title__isnull=False, season__isnull=True, episode__isnull=True)
                    | Q(title__isnull=True, season__isnull=False, episode__isnull=True)
                    | Q(title__isnull=True, season__isnull=True, episode__isnull=False)
                ),
                name="catalog_offer_one_target",
            ),
            models.CheckConstraint(
                condition=Q(amount_units__gt=0),
                name="catalog_offer_amount_positive",
            ),
            models.CheckConstraint(
                condition=Q(access_duration_hours__gt=0),
                name="catalog_offer_duration_positive",
            ),
            models.UniqueConstraint(
                fields=["title", "currency"],
                condition=Q(is_active=True, title__isnull=False),
                name="catalog_active_title_offer_unique",
            ),
            models.UniqueConstraint(
                fields=["season", "currency"],
                condition=Q(is_active=True, season__isnull=False),
                name="catalog_active_season_offer_unique",
            ),
            models.UniqueConstraint(
                fields=["episode", "currency"],
                condition=Q(is_active=True, episode__isnull=False),
                name="catalog_active_episode_offer_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["title", "is_active"]),
            models.Index(fields=["season", "is_active"]),
            models.Index(fields=["episode", "is_active"]),
        ]

    def __str__(self):
        target = self.title or self.season or self.episode
        return f"{target}: {self.currency} {self.amount_units}"
