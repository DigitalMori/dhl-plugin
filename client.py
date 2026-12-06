"""Minimal DHL REST client: Parcel DE Shipping v2 (labels), Shipment Tracking (unified) and Location Finder (unified).

Shipping authenticates with the developer-portal key (``dhl-api-key`` header) plus the business customer portal
(GKP) user and password as HTTP Basic; tracking and locator need only the key.
"""

import base64
import binascii
import logging
from typing import Any, Dict, List, Optional

import httpx

from app.plugins.dhl.config import DhlConfig

logger = logging.getLogger(__name__)

SHIPPING_BASE = "https://api-eu.dhl.com/parcel/de/shipping/v2"
SHIPPING_SANDBOX_BASE = "https://api-sandbox.dhl.com/parcel/de/shipping/v2"
TRACKING_BASE = "https://api-eu.dhl.com/track"
TRACKING_SANDBOX_BASE = "https://api-test.dhl.com/track"
LOCATIONS_BASE = "https://api.dhl.com/location-finder/v1"
LOCATIONS_SANDBOX_BASE = "https://api-test.dhl.com/location-finder/v1"
PROFILE = "STANDARD_GRUPPENPROFIL"
PRINT_FORMAT = "910-300-700"  # A6-like 105 x 205 mm label, the default of the standard profile
TIMEOUT_SECONDS = 20.0


class DhlAPIError(Exception):
    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


def _validation_messages(items: Any) -> str:
    """The error texts of the per-shipment ``validationMessages`` (warnings are not errors)."""
    texts: List[str] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        for message in item.get("validationMessages") or []:
            if isinstance(message, dict) and str(message.get("validationState", "Error")).lower() != "warning":
                text = message.get("validationMessage") or message.get("message")
                if text:
                    prop = message.get("property")
                    texts.append(f"{prop}: {text}" if prop else str(text))
    return "; ".join(texts)


def error_message(response: httpx.Response) -> str:
    """The most specific text of a DHL error answer (RFC 7807-like ``title``/``detail`` or validation messages)."""
    message = None
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        message = _validation_messages(body.get("items")) or body.get("detail") or body.get("title")
        status = body.get("status")
        if not message and isinstance(status, dict):
            message = status.get("detail") or status.get("title")
    return str(message or f"DHL answered {response.status_code}.")


class DhlClient:
    def __init__(self, config: DhlConfig, transport: Optional[httpx.BaseTransport] = None):
        self._config = config
        self._transport = transport

    @property
    def is_configured(self) -> bool:
        return self._config.configured

    def _bases(self) -> Dict[str, str]:
        if self._config.sandbox:
            return {"shipping": SHIPPING_SANDBOX_BASE, "tracking": TRACKING_SANDBOX_BASE, "locations": LOCATIONS_SANDBOX_BASE}
        return {"shipping": SHIPPING_BASE, "tracking": TRACKING_BASE, "locations": LOCATIONS_BASE}

    def _http(self, basic_auth: bool) -> httpx.Client:
        return httpx.Client(
            auth=(self._config.gkp_user, self._config.gkp_password) if basic_auth else None,
            timeout=TIMEOUT_SECONDS,
            transport=self._transport,
            headers={"Accept": "application/json", "dhl-api-key": self._config.api_key},
        )

    def _request(self, api: str, method: str, path: str, **kwargs: Any) -> httpx.Response:
        if not self.is_configured:
            raise DhlAPIError("DHL is not configured.")
        url = f"{self._bases()[api]}{path}"
        try:
            with self._http(basic_auth=(api == "shipping")) as http:
                response = http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            logger.warning("DHL request failed: %s", exc.__class__.__name__)
            raise DhlAPIError("Could not reach DHL.") from exc
        return response

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise DhlAPIError("Invalid response from DHL.", response.status_code) from exc

    def create_shipment(self, shipment: Dict[str, Any]) -> Dict[str, Any]:
        """Create one shipment and its label. Answers the item: ``shipmentNo`` and ``label`` (base64 PDF)."""
        response = self._request(
            "shipping", "POST", "/orders",
            params={"includeDocs": "include", "docFormat": "PDF", "printFormat": PRINT_FORMAT, "validate": "false"},
            json={"profile": PROFILE, "shipments": [shipment]},
        )
        if response.status_code >= 400 and response.status_code != 207:
            raise DhlAPIError(error_message(response), response.status_code)
        body = self._json(response)
        items = body.get("items") if isinstance(body, dict) else None
        item = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else {}
        if not item.get("shipmentNo"):
            raise DhlAPIError(_validation_messages(items) or error_message(response), response.status_code)
        return item

    def fetch_label(self, shipment_no: str) -> bytes:
        """The label PDF of an existing shipment (the answer carries it base64-encoded)."""
        response = self._request(
            "shipping", "GET", "/orders",
            params={"shipment": shipment_no, "profile": PROFILE, "docFormat": "PDF", "printFormat": PRINT_FORMAT},
        )
        if response.status_code >= 400:
            raise DhlAPIError(error_message(response), response.status_code)
        body = self._json(response)
        items = body.get("items") if isinstance(body, dict) else None
        label = (items[0].get("label") if isinstance(items, list) and items and isinstance(items[0], dict) else None) or {}
        pdf = decode_label(label.get("b64"))
        if pdf is None:
            raise DhlAPIError("Invalid response from DHL.", response.status_code)
        return pdf

    def delete_shipment(self, shipment_no: str) -> None:
        response = self._request("shipping", "DELETE", "/orders", params={"profile": PROFILE, "shipment": shipment_no})
        if response.status_code >= 400 and response.status_code != 207:
            raise DhlAPIError(error_message(response), response.status_code)
        if response.status_code == 207:  # multi-status: the per-shipment answer says whether it was deleted
            body = self._json(response)
            items = body.get("items") if isinstance(body, dict) else None
            first = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else {}
            code = (first.get("sstatus") or {}).get("statusCode") if isinstance(first.get("sstatus"), dict) else None
            if isinstance(code, int) and code >= 400:
                raise DhlAPIError(_validation_messages(items) or error_message(response), code)

    def track(self, tracking_number: str) -> Optional[Dict[str, Any]]:
        """The newest tracking status ``{statusCode, status, description, timestamp}``; ``None`` when DHL knows no event yet."""
        response = self._request("tracking", "GET", "/shipments", params={"trackingNumber": tracking_number})
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise DhlAPIError(error_message(response), response.status_code)
        body = self._json(response)
        shipments = body.get("shipments") if isinstance(body, dict) else None
        first = shipments[0] if isinstance(shipments, list) and shipments and isinstance(shipments[0], dict) else {}
        status = first.get("status")
        return status if isinstance(status, dict) else None

    def locations(self, country: str, postal_code: str, limit: int = 20) -> List[Dict[str, Any]]:
        """Parcel pick-up locations nearest to a postal code (Location Finder ``find-by-address``)."""
        response = self._request(
            "locations", "GET", "/find-by-address",
            params={"countryCode": country.upper(), "postalCode": postal_code, "serviceType": "parcel:pick-up", "limit": limit},
        )
        if response.status_code >= 400:
            raise DhlAPIError(error_message(response), response.status_code)
        body = self._json(response)
        found = body.get("locations") if isinstance(body, dict) else None
        return [loc for loc in found if isinstance(loc, dict)][:limit] if isinstance(found, list) else []


def decode_label(b64: Any) -> Optional[bytes]:
    """The PDF bytes of a base64 label; ``None`` when absent or not a PDF."""
    if not isinstance(b64, str) or not b64:
        return None
    try:
        pdf = base64.b64decode(b64, validate=False)
    except (binascii.Error, ValueError):
        return None
    return pdf if pdf.startswith(b"%PDF") else None
