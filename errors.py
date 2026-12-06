from app.core.exceptions import BusinessRuleViolationError, DomainValidationError, EntityNotFoundError


class DhlNotConfiguredError(BusinessRuleViolationError):
    pass


class DhlShipmentError(DomainValidationError):
    pass


class DhlShipmentNotFoundError(EntityNotFoundError):
    pass
