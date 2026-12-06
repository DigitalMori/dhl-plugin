"""DHL Location Finder results as the core's neutral pickup points (SRP: mapping only, the client does the I/O)."""

from typing import Any, Dict, List, Optional, Protocol

PROVIDER_ID = "dhl"
# Packstations need the customer's DHL Postnummer, which an order does not carry: only staffed points are offered.
EXCLUDED_TYPES = frozenset({"locker"})


class ILocationSource(Protocol):
    def locations(self, country: str, postal_code: str, limit: int = 20) -> List[Dict[str, Any]]: ...


def _retail_id(raw: Dict[str, Any]) -> str:
    location = raw.get("location") or {}
    for entry in location.get("ids") or []:
        if isinstance(entry, dict) and entry.get("locationId") not in (None, ""):
            return str(entry["locationId"])
    return ""


def to_pickup_point(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """One Location Finder entry; lockers and id-less entries are skipped."""
    location = raw.get("location") or {}
    point_id = _retail_id(raw)
    if not point_id or str(location.get("type") or "").lower() in EXCLUDED_TYPES:
        return None
    address = (raw.get("place") or {}).get("address") or {}
    return {
        "id": point_id,
        "carrier": "DHL",
        "name": str(raw.get("name") or ""),
        "address": str(address.get("streetAddress") or ""),
        "city": str(address.get("addressLocality") or ""),
        "postal_code": str(address.get("postalCode") or ""),
        "distance_m": raw.get("distance"),
    }


def pickup_points_near(source: ILocationSource, country: str, postal_code: str) -> List[Dict[str, Any]]:
    return [point for point in map(to_pickup_point, source.locations(country, postal_code)) if point]


def retail_point_id(order: Any) -> Optional[str]:
    """The DHL pick-up point the customer chose for ``order`` (a customer-facing order DTO), if any."""
    point = getattr(order, "pickup_point", None)
    if not isinstance(point, dict) or point.get("provider") != PROVIDER_ID:
        return None
    return str(point.get("id") or "").strip() or None
