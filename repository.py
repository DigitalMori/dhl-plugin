from typing import Optional

from sqlalchemy.orm import Session

from app.plugins.dhl.models import DhlShipmentORM


class DhlShipmentRepository:
    def __init__(self, db: Session):
        self.db = db

    def for_order(self, order_id: int) -> Optional[DhlShipmentORM]:
        return self.db.query(DhlShipmentORM).filter(DhlShipmentORM.order_id == order_id).first()

    def by_shipment_no(self, shipment_no: str) -> Optional[DhlShipmentORM]:
        return self.db.query(DhlShipmentORM).filter(DhlShipmentORM.shipment_no == shipment_no).first()

    def add(self, shipment: DhlShipmentORM) -> DhlShipmentORM:
        self.db.add(shipment)
        return shipment

    def delete(self, shipment: DhlShipmentORM) -> None:
        self.db.delete(shipment)

    def commit(self) -> None:
        self.db.commit()
