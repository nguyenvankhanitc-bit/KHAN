/** @odoo-module **/

const SYMBOLS = [
    [50, "L"],
    [40, "XL"],
    [10, "X"],
    [9, "IX"],
    [5, "V"],
    [4, "IV"],
    [1, "I"],
];

/** Số La Mã của số thứ tự giai đoạn: 1 → I, 8 → VIII. */
export function lugRoman(number) {
    let result = "";
    for (const [value, symbol] of SYMBOLS) {
        while (number >= value) {
            result += symbol;
            number -= value;
        }
    }
    return result;
}
