"""One DHL shipment per order (the plugin owns its table)."""

from sqlalchemy import Column, DateTime, ForeignKey, Integer, LargeBinary, String, Text

from app.core.utils import utc_now
from app.db.base import Base


class DhlShipmentORM(Base):
    __tablename__ = "dhl_shipments"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    shipment_no = Column(String(40), nullable=False, unique=True, index=True)  # DHL's shipment number = tracking number
    product = Column(String(20), nullable=True)
    tracking_number = Column(String(120), nullable=True, index=True)
    tracking_url = Column(Text, nullable=True)
    label_pdf = Column(LargeBinary, nullable=True)  # the API answers the label inline (base64), so it is stored as is
    status_code = Column(String(40), nullable=True)  # DHL tracking status code: pre-transit, transit, delivered...
    status_message = Column(String(200), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)
    updated_at = Column(DateTime, nullable=False, default=utc_now, onupdate=utc_now)
