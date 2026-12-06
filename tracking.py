"""Delivery status: DHL has no push for plain tracking numbers, so staff poll it on demand (SRP: status sync only)."""

import logging
from typing import Any, Callable, Dict, Optional

from app.plugins.dhl.client import DhlAPIError, DhlClient
from app.plugins.dhl.errors import DhlShipmentError, DhlShipmentNotFoundError
from app.plugins.dhl.models import DhlShipmentORM
from app.plugins.dhl.repository import DhlShipmentRepository
from app.plugins.dhl.service import IOrderStatusChanger

logger = logging.getLogger(__name__)

DELIVERED = "delivered"


class TrackingSync:
    def __init__(
        self,
        client: DhlClient,
        shipments: DhlShipmentRepository,
        orders: Optional[IOrderStatusChanger] = None,
        order_status: Optional[Callable[[int], Optional[str]]] = None,
    ):
        self._client = client
        self._shipments = shipments
        self._orders = orders
        self._order_status = order_status

    def sync(self, order_id: int) -> DhlShipmentORM:
        """Read the newest DHL status of the order's shipment; a delivered one completes a shipped order."""
        shipment = self._shipments.for_order(order_id)
        if shipment is None:
            raise DhlShipmentNotFoundError("No shipment for this order.")
        try:
            status = self._client.track(shipment.shipment_no)
        except DhlAPIError as exc:
            raise DhlShipmentError(str(exc)) from exc
        if status:
            self._apply(shipment, status)
            self._shipments.commit()
            if shipment.status_code == DELIVERED:
                self._complete(shipment.order_id)
        return shipment

    @staticmethod
    def _apply(shipment: DhlShipmentORM, status: Dict[str, Any]) -> None:
        shipment.status_code = str(status.get("statusCode") or shipment.status_code or "")[:40] or None
        text = status.get("description") or status.get("status") or shipment.status_message or ""
        shipment.status_message = str(text)[:200] or None

    def _complete(self, order_id: int) -> None:
        if self._orders is None or (self._order_status and self._order_status(order_id) != "shipped"):
            return
        try:
            self._orders.update_status(order_id, "completed", None)
        except Exception:
            logger.warning("Order %s could not be completed after delivery.", order_id, exc_info=True)
