"""DHL Parcel DE Shipping wants ISO 3166 alpha-3 country codes; orders keep alpha-2 (SRP: the lookup only)."""

from typing import Optional

_ALPHA3 = {
    "AT": "AUT", "BE": "BEL", "BG": "BGR", "HR": "HRV", "CY": "CYP", "CZ": "CZE", "DK": "DNK", "EE": "EST",
    "FI": "FIN", "FR": "FRA", "DE": "DEU", "GR": "GRC", "HU": "HUN", "IE": "IRL", "IT": "ITA", "LV": "LVA",
    "LT": "LTU", "LU": "LUX", "MT": "MLT", "NL": "NLD", "PL": "POL", "PT": "PRT", "RO": "ROU", "SK": "SVK",
    "SI": "SVN", "ES": "ESP", "SE": "SWE", "IS": "ISL", "LI": "LIE", "NO": "NOR", "CH": "CHE", "GB": "GBR",
    "AD": "AND", "MC": "MCO", "SM": "SMR", "VA": "VAT", "AL": "ALB", "BA": "BIH", "ME": "MNE", "MK": "MKD",
    "RS": "SRB", "TR": "TUR", "UA": "UKR", "US": "USA", "CA": "CAN", "AU": "AUS", "JP": "JPN",
}

EU_COUNTRIES = frozenset({
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU",
    "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE",
})


def alpha3(code: str) -> Optional[str]:
    """``"DEU"`` from ``"de"``; ``None`` for a country the plugin does not know."""
    return _ALPHA3.get((code or "").strip().upper())
