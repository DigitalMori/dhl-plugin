# DHL

Buy DHL Paket labels for ZenShop orders from the back office and keep tracking and delivery status in sync, talking directly to DHL (no aggregator). The core is untouched.

## Which DHL API
The plugin uses **Parcel DE Shipping (Post & Parcel Germany) REST v2** for labels, **Shipment Tracking (Unified)** for status and **Location Finder (Unified)** for pick-up points. It fits a store that holds a DHL Paket business contract (Germany as sender, Europe and the world as destination via DHL Paket International / Europaket). DHL eCommerce Europe and DHL Express (MyDHL API) are separate contracts and products and are not covered here.

## Setup
1. Create an app on developer.dhl.com and subscribe it to *Parcel DE Shipping*, *Shipment Tracking* and *Location Finder*. Paste its API key in the plugin settings (stored encrypted).
2. Enter your DHL business customer portal (GKP) user and password (password stored encrypted).
3. Enter the 14-character **billing number** and product (default `V01PAK`) for domestic shipments; for shipments to other countries also the international billing number and product (default `V53WPAK`).
4. Fill in the sender address (name, street, postal code, city, two-letter country). Tick *Use the DHL sandbox* to test against DHL's test environment.

## API (permission `orders:manage`, under `/api/v1/plugins/dhl`)
- `POST /orders/{id}/parcel` creates the shipment and label (idempotent), stores the PDF and moves the order to *shipped*.
- `GET /orders/{id}/parcel` carrier, tracking number and URL, status.
- `GET /orders/{id}/label` the label PDF (kept in the database). `DELETE /orders/{id}/parcel` cancels the shipment at DHL.
- `POST /orders/{id}/parcel/sync` reads the newest status from DHL. A `delivered` status completes a shipped order.

DHL offers no webhook for plain tracking numbers, so status sync is on demand (the *Refresh status* button of the order panel); there is no background job. The plugin answers the core's `get_shipment_tracking` hook for the "order shipped" email, and `get_pickup_points` for the checkout (provider id `dhl`).

## Limits
- **Rates at checkout are not in v1.0.0**; the store's own shipping tiers apply.
- **Return labels are not in v1.0.0.**
- Packstations (lockers) are not offered: they need the customer's DHL Postnummer, which an order does not carry. Only staffed points (Postfiliale, Paketshop) are listed.
- Non-EU destinations need customs data (`customs` in the shipment details); the plugin does not send it, so DHL will refuse such labels.
- One parcel per order; only a country list (EU, EEA, CH, GB and a few more) is mapped to the alpha-3 codes DHL wants.
- The label format is the standard profile's `910-300-700` PDF.

## Unverified against live API
The client was tested **only with mocked transports**; request and response shapes follow DHL's published documentation as remembered, without credentials. Confirm with real (sandbox, then production) credentials:
- the base URLs (`api-eu.dhl.com` / `api-sandbox.dhl.com` for shipping, `api-test.dhl.com` for the tracking and Location Finder test environments) and that one API key covers all three APIs;
- the shipment body (`product`, `billingNumber`, `refNo` padded to 8 characters, `shipper`/`consignee` with `name1`, `addressStreet`, `addressHouse`, alpha-3 `country`) and the label query parameters (`includeDocs`, `docFormat`, `printFormat`);
- the answer shape (`items[0].shipmentNo`, `items[0].label.b64`, `validationMessages`) and the 207 multi-status handling on create and delete;
- the pick-up point consignee (`retailID`) and that the Location Finder `locationId` is the value DHL accepts as `retailID`;
- the tracking status codes (`delivered`, `transit`, ...) and the `find-by-address` parameters (`serviceType=parcel:pick-up`);
- the default profile `STANDARD_GRUPPENPROFIL` and printing format for your account.

## Tests
`python -m pytest -q -p tests.conftest ../plugin/tests` from the ZenShop core with the plugin copied to `app/plugins/dhl` (see the release workflow).
