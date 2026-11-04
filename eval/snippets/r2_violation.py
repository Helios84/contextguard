from decimal import Decimal

from polar.models import Voucher


def voucher_discount_amount(voucher: Voucher, subtotal: int) -> int:
    from polar.kit.math import polar_round

    if not voucher.is_active:
        return 0
    if voucher.percent_off is not None:
        amount = Decimal(subtotal) * Decimal(voucher.percent_off) / 100
        return min(subtotal, polar_round(amount))
    return min(subtotal, voucher.amount_off or 0)
