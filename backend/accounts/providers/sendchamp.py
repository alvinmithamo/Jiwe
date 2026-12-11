import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings

from ..sms import SMSDeliveryError


SENDCHAMP_SMS_URL = "https://api.sendchamp.com/api/v1/sms/send"
ALLOWED_SMS_ROUTES = {"dnd", "non_dnd", "international"}


class SendChampError(SMSDeliveryError):
    pass


class SendChampConfigurationError(SendChampError):
    pass


class SendChampSMSBackend:
    def send(self, phone: str, message: str) -> None:
        api_key = settings.SENDCHAMP_API_KEY
        route = settings.SENDCHAMP_SMS_ROUTE
        sender_name = settings.SENDCHAMP_SENDER_NAME

        if not api_key:
            raise SendChampConfigurationError("SENDCHAMP_API_KEY is not configured.")
        if route not in ALLOWED_SMS_ROUTES:
            raise SendChampConfigurationError(
                "SENDCHAMP_SMS_ROUTE must be dnd, non_dnd, or international."
            )
        if not sender_name:
            raise SendChampConfigurationError(
                "SENDCHAMP_SENDER_NAME is not configured."
            )

        payload = json.dumps(
            {
                "to": [phone.removeprefix("+")],
                "message": message,
                "sender_name": sender_name,
                "route": route,
            }
        ).encode("utf-8")
        request = Request(
            SENDCHAMP_SMS_URL,
            data=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=10) as response:
                response_data = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            raise SendChampError(
                f"SendChamp returned HTTP status {exc.code}."
            ) from exc
        except (URLError, TimeoutError) as exc:
            raise SendChampError("Could not connect to SendChamp.") from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SendChampError("SendChamp returned an invalid response.") from exc

        if (
            not isinstance(response_data, dict)
            or response_data.get("status") != "success"
        ):
            raise SendChampError("SendChamp did not accept the SMS request.")
