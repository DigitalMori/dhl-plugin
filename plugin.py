from typing import Any, Dict, List, Optional

from fastapi import APIRouter

from app.core.i18n import N_
from app.core.plugins import BasePlugin
from app.repositories.settings import SettingsRepository
from app.plugins.dhl.client import DhlClient
from app.plugins.dhl.config import (
    API_KEY_KEY, BILLING_NUMBER_INTL_KEY, BILLING_NUMBER_KEY, DEFAULT_PRODUCT, DEFAULT_PRODUCT_INTL, GKP_PASSWORD_KEY,
    GKP_USER_KEY, PRODUCT_INTL_KEY, PRODUCT_KEY, SANDBOX_KEY, SENDER_ADDRESS_KEY, SENDER_CITY_KEY, SENDER_COUNTRY_KEY,
    SENDER_EMAIL_KEY, SENDER_NAME_KEY, SENDER_PHONE_KEY, SENDER_POSTAL_CODE_KEY, DhlConfig,
)
from app.plugins.dhl.models import DhlShipmentORM
from app.plugins.dhl.pickup_points import pickup_points_near
from app.plugins.dhl.repository import DhlShipmentRepository
from app.plugins.dhl.router import MANAGE_PERMISSION, router as dhl_router

ORDER_PANEL_TEMPLATE = "dhl/templates/order_label_overlay.jinja2"


def _text_field(key: str, label: str, description: str, default: str = "") -> Dict[str, Any]:
    return {"key": key, "label": label, "type": "text", "default": default, "description": description}


class DhlPlugin(BasePlugin):
    """Shipping labels, tracking numbers and delivery status through the DHL Paket (Parcel DE) APIs."""

    id = "dhl"
    name = "DHL"
    version = "1.0.0"
    description = "Buy DHL Paket labels for orders from the back office and keep tracking and delivery status in sync."
    author = "ZenShop Team"

    def get_models(self) -> List[Any]:
        return [DhlShipmentORM]

    def get_api_router(self) -> Optional[APIRouter]:
        return dhl_router

    def get_backoffice_overlays(self) -> List[Dict[str, str]]:
        return [{"template": ORDER_PANEL_TEMPLATE, "permission": MANAGE_PERMISSION}]

    def get_shipment_tracking(self, order_id: int, session: Any) -> Optional[Dict[str, str]]:
        """Carrier and tracking of the order's shipment, for the "order shipped" email."""
        shipment = DhlShipmentRepository(session).for_order(order_id)
        if shipment is None or not shipment.tracking_number:
            return None
        return {"carrier_name": "DHL", "tracking_code": shipment.tracking_number, "tracking_url": shipment.tracking_url or ""}

    def get_pickup_points(self, country: str, postal_code: str, session: Any) -> List[Dict[str, Any]]:
        """DHL pick-up points near the address, for the checkout's pickup point chooser (none until the keys are set)."""
        store = SettingsRepository(session).get_settings(1)
        config = DhlConfig.from_settings(getattr(store, "extra_settings", None) or {})
        if not config.configured:
            return []
        return pickup_points_near(DhlClient(config), country, postal_code)

    def get_extra_settings_schema(self) -> List[Dict[str, Any]]:
        return [
            _text_field(API_KEY_KEY, N_("DHL API key"), N_("API key (consumer key) of your app on developer.dhl.com, subscribed to Parcel DE Shipping, Shipment Tracking and Location Finder. Stored encrypted.")),
            _text_field(GKP_USER_KEY, N_("DHL business customer user"), N_("User name of your DHL business customer portal (GKP) account.")),
            _text_field(GKP_PASSWORD_KEY, N_("DHL business customer password"), N_("Password of the same account. Stored encrypted.")),
            {
                "key": SANDBOX_KEY,
                "label": N_("Use the DHL sandbox"),
                "type": "boolean",
                "default": False,
                "description": N_("Send requests to the DHL test environment instead of production. No real labels are created."),
            },
            _text_field(BILLING_NUMBER_KEY, N_("Billing number"), N_("14-character DHL billing number (EKP, procedure and participation) for domestic shipments."), ""),
            _text_field(PRODUCT_KEY, N_("Product code"), N_("DHL product for shipments inside the sender country (e.g. V01PAK)."), DEFAULT_PRODUCT),
            _text_field(BILLING_NUMBER_INTL_KEY, N_("Billing number (international)"), N_("Optional. Billing number for shipments to other countries; without it only domestic orders can get a label.")),
            _text_field(PRODUCT_INTL_KEY, N_("Product code (international)"), N_("DHL product for shipments to other countries (e.g. V53WPAK)."), DEFAULT_PRODUCT_INTL),
            _text_field(SENDER_NAME_KEY, N_("Sender: name"), N_("Name or company printed on the label as sender.")),
            _text_field(SENDER_ADDRESS_KEY, N_("Sender: street and number"), N_("Street and house number you ship from.")),
            _text_field(SENDER_POSTAL_CODE_KEY, N_("Sender: postal code"), N_("Postal code of the sender address.")),
            _text_field(SENDER_CITY_KEY, N_("Sender: city"), N_("City of the sender address.")),
            _text_field(SENDER_COUNTRY_KEY, N_("Sender: country"), N_("Two-letter ISO country code of the sender address (e.g. DE).")),
            _text_field(SENDER_EMAIL_KEY, N_("Sender: email"), N_("Optional. Contact email of the sender.")),
            _text_field(SENDER_PHONE_KEY, N_("Sender: phone"), N_("Optional. Contact phone of the sender.")),
        ]
