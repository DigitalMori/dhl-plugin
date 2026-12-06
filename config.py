"""Plugin configuration read from the store ``extra_settings`` (SRP: parsing only, no I/O)."""

from dataclasses import dataclass
from typing import Any, Mapping

from app.core.security import decrypt_field

API_KEY_KEY = "dhl_api_key"                  # "api_key" in the name: stored encrypted
GKP_USER_KEY = "dhl_gkp_user"
GKP_PASSWORD_KEY = "dhl_gkp_password"        # "password" in the name: stored encrypted
SANDBOX_KEY = "dhl_sandbox"
BILLING_NUMBER_KEY = "dhl_billing_number"
PRODUCT_KEY = "dhl_product"
BILLING_NUMBER_INTL_KEY = "dhl_billing_number_international"
PRODUCT_INTL_KEY = "dhl_product_international"
SENDER_NAME_KEY = "dhl_sender_name"
SENDER_ADDRESS_KEY = "dhl_sender_address"
SENDER_POSTAL_CODE_KEY = "dhl_sender_postal_code"
SENDER_CITY_KEY = "dhl_sender_city"
SENDER_COUNTRY_KEY = "dhl_sender_country"
SENDER_EMAIL_KEY = "dhl_sender_email"
SENDER_PHONE_KEY = "dhl_sender_phone"

DEFAULT_PRODUCT = "V01PAK"        # DHL Paket (Germany)
DEFAULT_PRODUCT_INTL = "V53WPAK"  # DHL Paket International


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


@dataclass(frozen=True)
class DhlConfig:
    api_key: str = ""
    gkp_user: str = ""
    gkp_password: str = ""
    sandbox: bool = False
    billing_number: str = ""
    product: str = DEFAULT_PRODUCT
    billing_number_international: str = ""
    product_international: str = DEFAULT_PRODUCT_INTL
    sender_name: str = ""
    sender_address: str = ""
    sender_postal_code: str = ""
    sender_city: str = ""
    sender_country: str = ""
    sender_email: str = ""
    sender_phone: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.gkp_user and self.gkp_password)

    @property
    def has_sender(self) -> bool:
        return bool(
            self.sender_name and self.sender_address and self.sender_postal_code and self.sender_city
            and len(self.sender_country) == 2
        )

    @property
    def can_buy_labels(self) -> bool:
        return self.configured and bool(self.billing_number) and bool(self.product) and self.has_sender

    @property
    def can_ship_international(self) -> bool:
        return self.can_buy_labels and bool(self.billing_number_international) and bool(self.product_international)

    @classmethod
    def from_settings(cls, extra: Mapping[str, Any]) -> "DhlConfig":
        return cls(
            api_key=(decrypt_field(extra.get(API_KEY_KEY, "")) or "").strip(),
            gkp_user=_text(extra.get(GKP_USER_KEY)),
            gkp_password=(decrypt_field(extra.get(GKP_PASSWORD_KEY, "")) or "").strip(),
            sandbox=extra.get(SANDBOX_KEY) in (True, "true", "True", "1", 1),
            billing_number=_text(extra.get(BILLING_NUMBER_KEY)).replace(" ", ""),
            product=_text(extra.get(PRODUCT_KEY)).upper() or DEFAULT_PRODUCT,
            billing_number_international=_text(extra.get(BILLING_NUMBER_INTL_KEY)).replace(" ", ""),
            product_international=_text(extra.get(PRODUCT_INTL_KEY)).upper() or DEFAULT_PRODUCT_INTL,
            sender_name=_text(extra.get(SENDER_NAME_KEY)),
            sender_address=_text(extra.get(SENDER_ADDRESS_KEY)),
            sender_postal_code=_text(extra.get(SENDER_POSTAL_CODE_KEY)),
            sender_city=_text(extra.get(SENDER_CITY_KEY)),
            sender_country=_text(extra.get(SENDER_COUNTRY_KEY)).upper(),
            sender_email=_text(extra.get(SENDER_EMAIL_KEY)),
            sender_phone=_text(extra.get(SENDER_PHONE_KEY)),
        )
