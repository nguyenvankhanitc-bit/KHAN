# -*- coding: utf-8 -*-


def lug_roman(number):
    """Số La Mã của số thứ tự giai đoạn: 1 → I, 8 → VIII."""
    result = ""
    for value, symbol in ((50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while number >= value:
            result += symbol
            number -= value
    return result


def lug_stage_label(name, number):
    """Nhãn giai đoạn: «II. CTKM», hoặc «Giai đoạn II» khi chưa đặt tên."""
    name = (name or "").strip()
    return "%s. %s" % (lug_roman(number), name) if name else "Giai đoạn %s" % lug_roman(number)
