"""Bill maths in whole rupees, using only integers so there are no rounding surprises."""

import math

GST_PERCENTAGE = 5
DELIVERY_FEE_FOR_THE_FIRST_FEW_KM = 20
KM_COVERED_BY_THE_BASE_DELIVERY_FEE = 3
EXTRA_DELIVERY_FEE_PER_KM_AFTER_THAT = 6
HIGHEST_DELIVERY_FEE_WE_EVER_CHARGE = 60


def calculate_delivery_fee_from_distance(distance_in_km: float) -> int:
    extra_km_beyond_base = max(0, math.ceil(distance_in_km - KM_COVERED_BY_THE_BASE_DELIVERY_FEE))
    fee_before_cap = DELIVERY_FEE_FOR_THE_FIRST_FEW_KM + extra_km_beyond_base * EXTRA_DELIVERY_FEE_PER_KM_AFTER_THAT
    return min(fee_before_cap, HIGHEST_DELIVERY_FEE_WE_EVER_CHARGE)


def calculate_full_bill_with_delivery_fee_and_gst(items_subtotal: int, distance_in_km: float) -> dict[str, int]:
    if items_subtotal <= 0:
        return {"subtotal": 0, "delivery_fee": 0, "gst": 0, "total": 0}
    delivery_fee = calculate_delivery_fee_from_distance(distance_in_km)
    gst_rounded_half_up = (items_subtotal * GST_PERCENTAGE + 50) // 100
    return {
        "subtotal": items_subtotal,
        "delivery_fee": delivery_fee,
        "gst": gst_rounded_half_up,
        "total": items_subtotal + delivery_fee + gst_rounded_half_up,
    }
