from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from ontorbit.errors import DomainError


def canonical(prop, value):
    invalid = DomainError("invalid_value", f"“{prop.name}”的值或格式不正确", 422)
    if value is None:
        raise invalid
    if prop.type == "text":
        if not isinstance(value, str) or not value.strip() or len(value) > 20000:
            raise invalid
        return value
    if prop.type == "boolean":
        if type(value) is not bool:
            raise invalid
        return value
    if prop.type == "integer":
        if type(value) is not int:
            raise invalid
        return value
    if prop.type == "decimal":
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise invalid
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            raise invalid from None
        if (
            not number.is_finite()
            or len(number.as_tuple().digits) > 30
            or abs(number.as_tuple().exponent) > 12
        ):
            raise invalid
        return format(number, "f")
    if prop.type == "date":
        try:
            if not isinstance(value, str) or len(value) != 10:
                raise ValueError()
            return date.fromisoformat(value).isoformat()
        except ValueError:
            raise invalid from None
    if prop.type == "datetime":
        try:
            if not isinstance(value, str):
                raise ValueError()
            result = datetime.fromisoformat(value)
            if result.tzinfo is None:
                raise ValueError()
            return result.isoformat()
        except ValueError:
            raise invalid from None
    raise invalid
