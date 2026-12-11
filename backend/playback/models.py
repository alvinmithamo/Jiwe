from django.db import models
from django.db.models import Q


class PlaybackSession(models.Model):
    access_link = models.ForeignKey(
        "access.AccessLink",
        on_delete=models.PROTECT,
        related_name="playback_sessions",
    )
    video_asset = models.ForeignKey(
        "catalog.VideoAsset",
        on_delete=models.PROTECT,
        related_name="playback_sessions",
    )
    session_token_hash = models.CharField(max_length=128, unique=True)
    device_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(device_hash__gt=""),
                name="playback_device_hash_required",
            ),
            models.CheckConstraint(
                condition=Q(is_active=False) | Q(ended_at__isnull=True),
                name="playback_active_session_not_ended",
            ),
            models.UniqueConstraint(
                fields=["access_link"],
                condition=Q(is_active=True),
                name="playback_one_active_session_per_link",
            ),
        ]
        indexes = [
            models.Index(fields=["access_link", "expires_at", "ended_at"]),
        ]

    def __str__(self):
        return f"Playback session {self.pk}"
