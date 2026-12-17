/** @odoo-module **/

import { Component, useRef, useState } from "@odoo/owl";

const fold = (v) =>
    String(v || "")
        .normalize("NFD")
        .replace(/[̀-ͯ]/g, "")
        .replace(/đ/g, "d")
        .replace(/Đ/g, "D")
        .toLowerCase();

/**
 * Ô nhập tên cửa hàng có gợi ý (thay cho <select> cửa hàng).
 * Gõ để lọc (không phân biệt dấu), ↑↓ + Enter hoặc bấm để chọn.
 * onChange nhận đối tượng giống sự kiện: { target: { value } } — dùng lại được các hàm onXxxFilter cũ.
 */
export class StoreCombo extends Component {
    static template = "store_checklist.StoreCombo";
    static props = {
        options: { type: Array, optional: true },
        value: { optional: true },
        onChange: Function,
        emptyLabel: { type: String, optional: true }, // có → thêm dòng "Tất cả ..." (giá trị rỗng)
        placeholder: { type: String, optional: true },
        labelKey: { type: String, optional: true },
        disabled: { type: Boolean, optional: true },
        bare: { type: Boolean, optional: true }, // không viền (nằm trong khung đã có viền)
        className: { type: String, optional: true },
    };

    setup() {
        this.state = useState({ open: false, q: "", hi: 0 });
        this.inputRef = useRef("input");
    }

    labelOf(o) {
        if (!o) {
            return "";
        }
        const key = this.props.labelKey;
        return (key && o[key]) || o.display_name || o.name || o.label || "";
    }

    get selected() {
        const v = this.props.value;
        if (v === undefined || v === null || v === "" || v === false) {
            return null;
        }
        return (this.props.options || []).find((o) => String(o.id) === String(v)) || null;
    }

    get inputValue() {
        if (this.state.open) {
            return this.state.q;
        }
        return this.labelOf(this.selected);
    }

    get placeholderText() {
        if (this.state.open) {
            return "Nhập tên cửa hàng...";
        }
        return this.props.emptyLabel || this.props.placeholder || "Nhập tên cửa hàng...";
    }

    /** Danh sách hiển thị: [{ id, label, isEmpty }] */
    get items() {
        const q = fold(this.state.q).trim();
        const out = [];
        if (this.props.emptyLabel && !q) {
            out.push({ id: "", label: this.props.emptyLabel, isEmpty: true });
        }
        for (const o of this.props.options || []) {
            const label = this.labelOf(o);
            if (!q || fold(label).includes(q) || fold(o.code || "").includes(q)) {
                out.push({ id: o.id, label, isEmpty: false });
            }
            if (out.length >= 300) {
                break;
            }
        }
        return out;
    }

    get wrapClass() {
        let c = "o_sc_combo";
        if (this.props.bare) {
            c += " is-bare";
        }
        if (this.state.open) {
            c += " is-open";
        }
        if (this.props.disabled) {
            c += " is-disabled";
        }
        if (this.props.className) {
            c += " " + this.props.className;
        }
        return c;
    }

    itemClass(it, index) {
        let c = "sc_it";
        if (it.isEmpty) {
            c += " is-empty";
        }
        if (index === this.state.hi) {
            c += " is-hi";
        }
        const cur = this.props.value;
        const curEmpty = cur === undefined || cur === null || cur === "" || cur === false;
        if ((it.isEmpty && curEmpty) || (!it.isEmpty && !curEmpty && String(it.id) === String(cur))) {
            c += " is-sel";
        }
        return c;
    }

    onFocus(ev) {
        if (this.props.disabled) {
            return;
        }
        this.state.q = "";
        this.state.hi = 0;
        this.state.open = true;
        ev.target.select?.();
    }

    onInput(ev) {
        this.state.q = ev.target.value;
        this.state.hi = 0;
        this.state.open = true;
    }

    onKey(ev) {
        const list = this.items;
        if (ev.key === "ArrowDown") {
            ev.preventDefault();
            if (!this.state.open) {
                        this.state.open = true;
            }
            this.state.hi = Math.min(this.state.hi + 1, Math.max(list.length - 1, 0));
        } else if (ev.key === "ArrowUp") {
            ev.preventDefault();
            this.state.hi = Math.max(this.state.hi - 1, 0);
        } else if (ev.key === "Enter") {
            ev.preventDefault();
            const it = list[this.state.hi];
            if (it) {
                this.pick(it);
            }
            ev.target.blur();
        } else if (ev.key === "Escape") {
            this.close();
            ev.target.blur();
        }
    }

    onBlur() {
        this.close();
    }

    close() {
        this.state.open = false;
        this.state.q = "";
    }

    pick(it) {
        this.close();
        const cur = this.props.value;
        const curStr = cur === undefined || cur === null || cur === false ? "" : String(cur);
        const val = it.isEmpty ? "" : String(it.id);
        if (val === curStr) {
            return;
        }
        this.props.onChange({ target: { value: val } });
    }

    clear() {
        this.close();
        if (this.selected) {
            this.props.onChange({ target: { value: "" } });
        }
    }
}
