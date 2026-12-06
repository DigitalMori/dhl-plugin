"""Buying labels and keeping shipments in step with DHL (orders are reached only through ports)."""

import logging
from typing import Any, Callable, Dict, Optional, Protocol

from app.plugins.dhl.address import split_address
from app.plugins.dhl.client import DhlAPIError, DhlClient, decode_label
from app.plugins.dhl.config import DhlConfig
from app.plugins.dhl.countries import alpha3
from app.plugins.dhl.errors import DhlNotConfiguredError, DhlShipmentError, DhlShipmentNotFoundError
from app.plugins.dhl.models import DhlShipmentORM
from app.plugins.dhl.pickup_points import retail_point_id
from app.plugins.dhl.repository import DhlShipmentRepository

logger = logging.getLogger(__name__)

MIN_WEIGHT_KG = 0.01
MAX_NAME = 50
TRACKING_URL = "https://www.dhl.de/de/privatkunden/pakete-empfangen/verfolgen.html?piececode="
INITIAL_STATUS = ("pre-transit", "Label created")


class IOrderStatusChanger(Protocol):
    def update_status(self, order_id: int, new_status: str, current_user: Optional[Any] = None) -> Any: ...


def _name(value: Any) -> str:
    return " ".join(str(value or "").split())[:MAX_NAME]


def _reference(order_number: str) -> str:
    """``refNo`` must be 8 to 35 characters long."""
    return str(order_number or "").zfill(8)[:35]


def _shipper(config: DhlConfig) -> Dict[str, Any]:
    street, number = split_address(config.sender_address)
    shipper: Dict[str, Any] = {
        "name1": _name(config.sender_name), "addressStreet": street, "addressHouse": number,
        "postalCode": config.sender_postal_code, "city": config.sender_city, "country": alpha3(config.sender_country),
    }
    if config.sender_email:
        shipper["email"] = config.sender_email
    if config.sender_phone:
        shipper["phone"] = config.sender_phone
    return shipper


def _consignee(order: Any, country3: Optional[str]) -> Dict[str, Any]:
    name = _name(getattr(order, "shipping_name", None))
    postal_code = getattr(order, "shipping_postal_code", None) or ""
    city = getattr(order, "shipping_city", None) or ""
    point = retail_point_id(order)
    if point:  # a staffed DHL pick-up point (Postfiliale / Paketshop)
        return {"name": name, "retailID": point, "postalCode": postal_code, "city": city, "country": country3}
    street, number = split_address(getattr(order, "shipping_address", "") or "")
    consignee: Dict[str, Any] = {
        "name1": name, "addressStreet": street, "addressHouse": number,
        "postalCode": postal_code, "city": city, "country": country3,
    }
    if getattr(order, "shipping_email", None):
        consignee["email"] = order.shipping_email
    if getattr(order, "shipping_phone", None):
        consignee["phone"] = order.shipping_phone
    return consignee


def shipment_payload(order: Any, config: DhlConfig) -> Dict[str, Any]:
    """The Parcel DE Shipping ``shipments[]`` entry for ``order`` (a customer-facing order DTO)."""
    country = (getattr(order, "shipping_country", None) or "").strip().upper()
    international = bool(country) and country != config.sender_country
    weight = max(float(getattr(order, "total_weight", 0) or 0), MIN_WEIGHT_KG)
    return {
        "product": config.product_international if international else config.product,
        "billingNumber": config.billing_number_international if international else config.billing_number,
        "refNo": _reference(order.order_number),
        "shipper": _shipper(config),
        "consignee": _consignee(order, alpha3(country)),
        "details": {"weight": {"uom": "kg", "value": round(weight, 2)}},
    }


def _missing_fields(order: Any) -> list:
    consignee_fields = {
        "name": "shipping_name", "address": "shipping_address", "city": "shipping_city",
        "postal_code": "shipping_postal_code", "country": "shipping_country",
    }
    return [label for label, attr in consignee_fields.items() if not getattr(order, attr, None)]


class ShipmentService:
    def __init__(
        self,
        client: DhlClient,
        config: DhlConfig,
        shipments: DhlShipmentRepository,
        order_reader: Callable[[int], Any],
        orders: Optional[IOrderStatusChanger] = None,
    ):
        self._client = client
        self._config = config
        self._shipments = shipments
        self._order_reader = order_reader
        self._orders = orders

    def shipment_of(self, order_id: int) -> Optional[DhlShipmentORM]:
        return self._shipments.for_order(order_id)

    def create_label(self, order_id: int, current_user: Optional[Any] = None, mark_shipped: bool = True) -> DhlShipmentORM:
        """Idempotent: an order that already has a shipment gets that shipment back."""
        if not self._config.can_buy_labels:
            raise DhlNotConfiguredError("Set the DHL keys, the billing number and the sender address in the plugin settings.")
        existing = self._shipments.for_order(order_id)
        if existing is not None:
            return existing
        order = self._order_reader(order_id)
        if getattr(order, "delivery_method", "shipping") != "shipping":
            raise DhlShipmentError("Only orders shipped by courier can get a label.")
        missing = _missing_fields(order)
        if missing:
            raise DhlShipmentError("The order is missing: " + ", ".join(missing) + ".")
        country = (order.shipping_country or "").strip().upper()
        if alpha3(country) is None:
            raise DhlShipmentError("DHL does not ship to this country from this plugin.")
        if country != self._config.sender_country and not self._config.can_ship_international:
            raise DhlNotConfiguredError("Set the international product and billing number in the plugin settings.")
        payload = shipment_payload(order, self._config)
        try:
            item = self._client.create_shipment(payload)
        except DhlAPIError as exc:
            raise DhlShipmentError(str(exc)) from exc
        number = str(item["shipmentNo"])
        shipment = self._shipments.add(DhlShipmentORM(
            order_id=order_id, shipment_no=number, product=payload["product"], tracking_number=number,
            tracking_url=TRACKING_URL + number, label_pdf=decode_label((item.get("label") or {}).get("b64")),
            status_code=INITIAL_STATUS[0], status_message=INITIAL_STATUS[1],
        ))
        self._shipments.commit()
        if mark_shipped and self._orders is not None:
            self._mark_shipped(order, current_user)
        return shipment

    def _mark_shipped(self, order: Any, current_user: Optional[Any]) -> None:
        if getattr(order, "status", None) in ("pending", "processing"):
            try:
                self._orders.update_status(order.id, "shipped", current_user)
            except Exception:  # the label is bought and stored: a status refusal must not hide it
                logger.warning("Order %s could not be marked as shipped after its label was created.", order.id, exc_info=True)

    def label_pdf(self, order_id: int) -> bytes:
        shipment = self._shipments.for_order(order_id)
        if shipment is None:
            raise DhlShipmentNotFoundError("No label for this order.")
        if shipment.label_pdf:
            return bytes(shipment.label_pdf)
        try:
            pdf = self._client.fetch_label(shipment.shipment_no)
        except DhlAPIError as exc:
            raise DhlShipmentError(str(exc)) from exc
        shipment.label_pdf = pdf
        self._shipments.commit()
        return pdf

    def cancel(self, order_id: int) -> None:
        shipment = self._shipments.for_order(order_id)
        if shipment is None:
            raise DhlShipmentNotFoundError("No shipment for this order.")
        try:
            self._client.delete_shipment(shipment.shipment_no)
        except DhlAPIError as exc:
            raise DhlShipmentError(str(exc)) from exc
        self._shipments.delete(shipment)
        self._shipments.commit()
