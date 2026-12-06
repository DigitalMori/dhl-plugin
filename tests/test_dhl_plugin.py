import base64
import json
import re
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.plugins.dhl.address import split_address
from app.plugins.dhl.client import DhlAPIError, DhlClient
from app.plugins.dhl.config import DhlConfig
from app.plugins.dhl.countries import alpha3
from app.plugins.dhl.errors import DhlNotConfiguredError, DhlShipmentError, DhlShipmentNotFoundError
from app.plugins.dhl.models import DhlShipmentORM
from app.plugins.dhl.pickup_points import pickup_points_near, retail_point_id
from app.plugins.dhl.service import ShipmentService, shipment_payload
from app.plugins.dhl.tracking import TrackingSync

PDF = b"%PDF-1.4 label"
CONFIG = DhlConfig(
    api_key="key", gkp_user="user", gkp_password="pw", billing_number="33333333330101", product="V01PAK",
    billing_number_international="33333333335301", product_international="V53WPAK",
    sender_name="ZenShop GmbH", sender_address="Hauptstrasse 5", sender_postal_code="10115", sender_city="Berlin", sender_country="DE",
)


def _order(**kw):
    base = dict(id=5, order_number="ZS-5", status="processing", delivery_method="shipping", shipping_name="Mario Rossi",
                shipping_address="Via Roma 12/A", shipping_city="Milano", shipping_postal_code="20100", shipping_country="it",
                shipping_phone="123", shipping_email="m@x.it", total_weight=0.0)
    base.update(kw)
    return SimpleNamespace(**base)


class FakeShipments:
    def __init__(self):
        self.rows = {}
    def for_order(self, oid): return self.rows.get(oid)
    def by_shipment_no(self, no): return next((s for s in self.rows.values() if s.shipment_no == no), None)
    def add(self, s): self.rows[s.order_id] = s; return s
    def delete(self, s): self.rows.pop(s.order_id, None)
    def commit(self): pass


class FakeOrders:
    def __init__(self): self.calls = []
    def update_status(self, oid, status, user=None): self.calls.append((oid, status))


CREATED = {"status": {"statusCode": 200}, "items": [{
    "shipmentNo": "340434310428091700", "sstatus": {"statusCode": 200},
    "label": {"b64": base64.b64encode(PDF).decode(), "fileFormat": "PDF"}}]}


def _client(handler, config=CONFIG):
    return DhlClient(config, transport=httpx.MockTransport(handler))


def _service(handler, orders=None, order=None, config=CONFIG):
    shipments = FakeShipments()
    return ShipmentService(_client(handler, config), config, shipments, lambda oid: order or _order(), orders=orders), shipments


# ---- config ----

def test_config_parsing_and_capabilities():
    c = DhlConfig.from_settings({"dhl_api_key": "k", "dhl_gkp_user": " u ", "dhl_gkp_password": "p", "dhl_sandbox": "true",
                                 "dhl_billing_number": "3333 3333 3301 01", "dhl_sender_country": "de", "dhl_product": ""})
    assert c.configured and c.sandbox and c.billing_number == "33333333330101" and c.sender_country == "DE"
    assert c.product == "V01PAK" and not c.can_buy_labels
    assert CONFIG.can_buy_labels and CONFIG.can_ship_international
    assert not DhlConfig.from_settings({}).configured
    assert not DhlConfig(api_key="k", gkp_user="u").configured


# ---- address / countries ----

@pytest.mark.parametrize("line,expected", [
    ("Via Roma 12/A", ("Via Roma", "12/A")), ("Via Roma, 12", ("Via Roma", "12")),
    ("12 Baker Street", ("Baker Street", "12")), ("Piazza Duomo", ("Piazza Duomo", "")), ("", ("", "")),
])
def test_split_address(line, expected):
    assert split_address(line) == expected


def test_alpha3():
    assert alpha3("de") == "DEU" and alpha3("IT") == "ITA" and alpha3("XX") is None and alpha3("") is None


# ---- payload ----

def test_payload_international_uses_alpha3_international_product_and_min_weight():
    p = shipment_payload(_order(), CONFIG)
    assert p["product"] == "V53WPAK" and p["billingNumber"] == "33333333335301"
    assert p["consignee"]["country"] == "ITA" and p["consignee"]["addressHouse"] == "12/A" and p["consignee"]["addressStreet"] == "Via Roma"
    assert p["shipper"]["country"] == "DEU" and p["shipper"]["addressHouse"] == "5"
    assert p["details"]["weight"] == {"uom": "kg", "value": 0.01}
    assert len(p["refNo"]) >= 8 and p["refNo"].endswith("ZS-5")


def test_payload_domestic_and_long_names_are_trimmed():
    p = shipment_payload(_order(shipping_country="DE", shipping_name="X" * 80, total_weight=2.345), CONFIG)
    assert p["product"] == "V01PAK" and p["billingNumber"] == "33333333330101"
    assert len(p["consignee"]["name1"]) == 50 and p["details"]["weight"]["value"] == 2.35


def test_payload_targets_the_chosen_pickup_point():
    point = {"provider": "dhl", "id": "1234", "name": "Shop"}
    c = shipment_payload(_order(shipping_country="DE", pickup_point=point), CONFIG)["consignee"]
    assert c["retailID"] == "1234" and "addressStreet" not in c
    assert "retailID" not in shipment_payload(_order(pickup_point=dict(point, provider="other")), CONFIG)["consignee"]
    assert retail_point_id(_order()) is None


# ---- client ----

def test_client_sends_basic_auth_key_and_sandbox_base():
    seen = {}
    def handler(req):
        seen["req"] = req
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=CREATED)
    sandbox = DhlConfig(**{**CONFIG.__dict__, "sandbox": True})
    item = _client(handler, sandbox).create_shipment({"product": "V01PAK"})
    req = seen["req"]
    assert item["shipmentNo"] == "340434310428091700"
    assert req.url.host == "api-sandbox.dhl.com" and req.headers["dhl-api-key"] == "key"
    assert req.headers["authorization"].startswith("Basic ") and "includeDocs=include" in str(req.url)
    assert seen["body"]["shipments"] == [{"product": "V01PAK"}]


def test_client_error_extraction_and_unconfigured():
    err = httpx.Response(400, json={"title": "Bad", "detail": "Invalid request"})
    with pytest.raises(DhlAPIError, match="Invalid request") as info:
        _client(lambda r: err).create_shipment({})
    assert info.value.status_code == 400
    with pytest.raises(DhlAPIError, match="DHL answered 500"):
        _client(lambda r: httpx.Response(500, text="boom")).fetch_label("1")
    with pytest.raises(DhlAPIError, match="not configured"):
        DhlClient(DhlConfig()).track("1")

    def unreachable(req):
        raise httpx.ConnectError("down")
    with pytest.raises(DhlAPIError, match="Could not reach"):
        _client(unreachable).delete_shipment("1")


def test_multi_status_item_errors_are_reported():
    body = {"status": {"statusCode": 207}, "items": [{"sstatus": {"statusCode": 400}, "validationMessages": [
        {"property": "consignee.postalCode", "validationMessage": "Invalid postal code", "validationState": "Error"},
        {"validationMessage": "just a hint", "validationState": "Warning"}]}]}
    with pytest.raises(DhlAPIError, match="consignee.postalCode: Invalid postal code") as info:
        _client(lambda r: httpx.Response(207, json=body)).create_shipment({})
    assert "hint" not in str(info.value)


def test_fetch_label_delete_and_track():
    calls = []
    def handler(req):
        calls.append((req.method, req.url.path))
        if req.method == "GET" and req.url.path.endswith("/orders"):
            return httpx.Response(200, json={"items": [{"label": {"b64": base64.b64encode(PDF).decode()}}]})
        if req.method == "DELETE":
            return httpx.Response(200, json={"items": [{"sstatus": {"statusCode": 200}}]})
        return httpx.Response(200, json={"shipments": [{"status": {"statusCode": "transit", "description": "On its way"}}]})
    c = _client(handler)
    assert c.fetch_label("1") == PDF
    c.delete_shipment("1")
    assert c.track("1")["statusCode"] == "transit"
    assert _client(lambda r: httpx.Response(404, json={})).track("1") is None
    bad = {"items": [{"sstatus": {"statusCode": 400}, "validationMessages": [{"validationMessage": "already manifested"}]}]}
    with pytest.raises(DhlAPIError, match="already manifested"):
        _client(lambda r: httpx.Response(207, json=bad)).delete_shipment("1")
    with pytest.raises(DhlAPIError, match="Invalid response"):
        _client(lambda r: httpx.Response(200, json={"items": [{"label": {"b64": "bm90IGEgcGRm"}}]})).fetch_label("1")


# ---- service ----

def test_create_label_stores_label_and_tracking_and_marks_shipped_once():
    seen = []
    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json=CREATED)
    orders = FakeOrders()
    service, _ = _service(handler, orders)
    first = service.create_label(5)
    again = service.create_label(5)
    assert first is again and len(seen) == 1
    assert first.shipment_no == first.tracking_number == "340434310428091700" and bytes(first.label_pdf) == PDF
    assert first.tracking_url.endswith("340434310428091700") and first.product == "V53WPAK"
    assert orders.calls == [(5, "shipped")]
    assert service.label_pdf(5) == PDF


def test_create_label_preconditions():
    ok = lambda r: httpx.Response(200, json=CREATED)
    service, _ = _service(ok, config=DhlConfig(api_key="k", gkp_user="u", gkp_password="p"))
    with pytest.raises(DhlNotConfiguredError):
        service.create_label(5)
    service, _ = _service(ok, order=_order(delivery_method="store_pickup"))
    with pytest.raises(DhlShipmentError):
        service.create_label(5)
    service, _ = _service(ok, order=_order(shipping_city=""))
    with pytest.raises(DhlShipmentError, match="city"):
        service.create_label(5)
    service, _ = _service(ok, order=_order(shipping_country="XX"))
    with pytest.raises(DhlShipmentError):
        service.create_label(5)
    domestic_only = DhlConfig(**{**CONFIG.__dict__, "billing_number_international": ""})
    service, _ = _service(ok, config=domestic_only)
    with pytest.raises(DhlNotConfiguredError, match="international"):
        service.create_label(5)


def test_dhl_error_is_reported_without_storing_a_shipment():
    service, shipments = _service(lambda r: httpx.Response(400, json={"detail": "Invalid postal code"}))
    with pytest.raises(DhlShipmentError, match="Invalid postal code"):
        service.create_label(5)
    assert shipments.rows == {}


def test_label_is_fetched_again_when_not_stored_and_cancel_deletes():
    def handler(req):
        if req.method == "DELETE":
            return httpx.Response(200, json={"items": [{"sstatus": {"statusCode": 200}}]})
        return httpx.Response(200, json={"items": [{"label": {"b64": base64.b64encode(PDF).decode()}}]})
    service, shipments = _service(handler)
    with pytest.raises(DhlShipmentNotFoundError):
        service.label_pdf(5)
    with pytest.raises(DhlShipmentNotFoundError):
        service.cancel(5)
    shipments.add(DhlShipmentORM(order_id=5, shipment_no="9"))
    assert service.label_pdf(5) == PDF and bytes(shipments.rows[5].label_pdf) == PDF
    service.cancel(5)
    assert shipments.rows == {}


def test_cancel_failure_keeps_the_shipment():
    service, shipments = _service(lambda r: httpx.Response(400, json={"detail": "Too late"}))
    shipments.add(DhlShipmentORM(order_id=5, shipment_no="9"))
    with pytest.raises(DhlShipmentError, match="Too late"):
        service.cancel(5)
    assert 5 in shipments.rows


# ---- tracking sync ----

def _sync(status_code, orders, order_status="shipped", handler=None):
    shipments = FakeShipments()
    shipments.add(DhlShipmentORM(order_id=5, shipment_no="9"))
    handler = handler or (lambda r: httpx.Response(200, json={"shipments": [{"status": {"statusCode": status_code, "description": "x"}}]}))
    return TrackingSync(_client(handler), shipments, orders=orders, order_status=lambda oid: order_status), shipments


def test_delivered_completes_a_shipped_order_only():
    orders = FakeOrders()
    sync, shipments = _sync("delivered", orders)
    assert sync.sync(5).status_code == "delivered" and orders.calls == [(5, "completed")]
    other = FakeOrders()
    sync, _ = _sync("delivered", other, order_status="cancelled")
    sync.sync(5)
    assert other.calls == []
    transit = FakeOrders()
    sync, _ = _sync("transit", transit)
    assert sync.sync(5).status_code == "transit" and transit.calls == []


def test_sync_without_shipment_or_with_api_error():
    sync, _ = _sync("transit", None)
    with pytest.raises(DhlShipmentNotFoundError):
        sync.sync(99)
    sync, _ = _sync("x", None, handler=lambda r: httpx.Response(401, json={"detail": "Unauthorized"}))
    with pytest.raises(DhlShipmentError, match="Unauthorized"):
        sync.sync(5)
    sync, shipments = _sync("x", None, handler=lambda r: httpx.Response(404))
    assert sync.sync(5).status_code is None


# ---- pickup points / plugin ----

def test_locations_are_mapped_and_lockers_skipped():
    class Source:
        def locations(self, country, postal_code, limit=20):
            return [
                {"name": "Shop", "distance": 250, "location": {"ids": [{"locationId": "8001", "provider": "parcel"}], "type": "servicepoint"},
                 "place": {"address": {"streetAddress": "Via Roma 3", "addressLocality": "Milano", "postalCode": "20100"}}},
                {"name": "Packstation", "location": {"ids": [{"locationId": "9"}], "type": "locker"}},
                {"name": "no id", "location": {}},
            ]
    assert pickup_points_near(Source(), "IT", "20100") == [
        {"id": "8001", "carrier": "DHL", "name": "Shop", "address": "Via Roma 3", "city": "Milano", "postal_code": "20100", "distance_m": 250}]


def test_client_asks_the_location_finder():
    seen = {}
    def handler(req):
        seen["url"] = str(req.url)
        return httpx.Response(200, json={"locations": [{"name": "A"}]})
    assert _client(handler).locations("it", "20100") == [{"name": "A"}]
    assert "find-by-address" in seen["url"] and "countryCode=IT" in seen["url"]


def test_tracking_hook_and_overlay_are_declared():
    from app.core.plugin_contracts import ShipmentTrackingProvider
    from app.plugins.dhl.plugin import DhlPlugin
    plugin = DhlPlugin()
    assert plugin.id == "dhl" and plugin.version == "1.0.0"
    assert plugin.get_backoffice_overlays()[0]["permission"] == "orders:manage"
    assert isinstance(plugin, ShipmentTrackingProvider)


def test_tracking_hook_answers_only_for_shipped_orders():
    from app.plugins.dhl import plugin as plugin_module

    class Repo:
        def __init__(self, session): pass
        def for_order(self, oid):
            return SimpleNamespace(tracking_number="T1", tracking_url="https://t") if oid == 1 else None
    original = plugin_module.DhlShipmentRepository
    plugin_module.DhlShipmentRepository = Repo
    try:
        p = plugin_module.DhlPlugin()
        assert p.get_shipment_tracking(1, None) == {"carrier_name": "DHL", "tracking_code": "T1", "tracking_url": "https://t"}
        assert p.get_shipment_tracking(2, None) is None
    finally:
        plugin_module.DhlShipmentRepository = original


def test_secret_settings_are_stored_encrypted():
    from app.core.security.sensitive import is_sensitive_key
    from app.plugins.dhl.plugin import DhlPlugin
    keys = {f["key"] for f in DhlPlugin().get_extra_settings_schema()}
    assert all(k.startswith("dhl_") for k in keys)
    assert {k for k in keys if is_sensitive_key(k)} == {"dhl_api_key", "dhl_gkp_password"}


@pytest.mark.parametrize("code", ["it", "de", "es", "fr"])
def test_every_visible_string_is_translated(code):
    root = Path(__file__).resolve().parent.parent
    found = set(re.findall(r'N_\("((?:[^"\\]|\\.)*)"\)', (root / "plugin.py").read_text(encoding="utf-8")))
    for name in ("service.py", "client.py", "tracking.py"):
        found |= set(re.findall(r'(?:Error|Violation)\(\s*"((?:[^"\\]|\\.)*)"[,)]', (root / name).read_text(encoding="utf-8")))
    found |= set(re.findall(r"_\('((?:[^'\\]|\\.)*)'\)", (root / "templates/order_label_overlay.jinja2").read_text(encoding="utf-8")))
    catalog = json.loads((root / "locales" / f"{code}.json").read_text(encoding="utf-8"))
    assert found and not sorted(s for s in found if s not in catalog)
