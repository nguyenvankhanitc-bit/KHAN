/** @odoo-module **/
/* Quản lý dịch vụ › Cấu hình › Phân quyền: Nhóm quyền ma trận (giống Phân quyền app Dự án) */

import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";

const OPS = [
    ["read", "Xem", "fa-eye"],
    ["create", "Thêm", "fa-plus"],
    ["write", "Sửa", "fa-pencil"],
    ["unlink", "Xóa", "fa-trash"],
    ["export", "Xuất Excel", "fa-file-excel-o"],
];
const OP_KEYS = OPS.map((op) => op[0]);

export class PhanHePermRules extends Component {
    static template = "lug_phan_he.PhanHePermRules";
    static props = { onSaved: { type: Function, optional: true } };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.dialog = useService("dialog");
        this.state = useState({ loading: true, saving: false, perm: null, q: "", edit: null, closed: {} });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        try {
            this.state.perm = await this.orm.call("phan.he.perm.rule", "get_rules", []);
            const closed = {};
            (this.state.perm.folders || []).forEach((f, i) => { closed[f.id] = i > 0; });
            this.state.closed = closed;
        } finally {
            this.state.loading = false;
        }
    }

    get ops() {
        return OPS;
    }

    get list() {
        const q = this.state.q.trim().toLowerCase();
        return (this.state.perm?.rules || []).filter(
            (r) => !q || (r.group || "").toLowerCase().includes(q) || r.users.some((u) => (u.name || "").toLowerCase().includes(q))
        );
    }

    /** Chức năng gom theo thư mục như thanh bên. */
    get folders() {
        const p = this.state.perm;
        return p.folders.map((f) => ({ ...f, menus: p.menus.filter((m) => m.folder === f.id) }));
    }

    grantedCount(rule) {
        return Object.values(rule.perms || {}).filter((flags) => flags.read).length;
    }

    toggleFolder(id) {
        this.state.closed[id] = !this.state.closed[id];
    }

    folderChecked(f, op) {
        return f.menus.length > 0 && f.menus.every((m) => this.state.edit.perms[m.key][op]);
    }

    columnChecked(op) {
        return Object.values(this.state.edit.perms).every((flags) => flags[op]);
    }

    rowAll(key) {
        return OP_KEYS.every((op) => this.state.edit.perms[key][op]);
    }

    /** Các nhóm KHÁC có chung user với nhóm đang sửa (mỗi user chỉ thuộc 1 nhóm). */
    get overlaps() {
        const e = this.state.edit;
        if (!e) {
            return [];
        }
        const ids = new Set(e.users.map((u) => u.id));
        return (this.state.perm?.rules || [])
            .filter((r) => r.id !== e.id)
            .map((r) => ({ rule: r, users: r.users.filter((u) => ids.has(u.id)) }))
            .filter((o) => o.users.length)
            .map((o) => ({ ...o, label: o.rule.group || o.rule.users.map((u) => u.name).join(", ") }));
    }

    otherGrant(key, op) {
        return this.overlaps.filter((o) => o.rule.perms?.[key]?.[op]).map((o) => o.label);
    }

    /** Mở popup thiết lập: sửa bản sao, chỉ ghi khi bấm "Lưu thay đổi". */
    open(rule) {
        const perms = {};
        for (const m of this.state.perm.menus) {
            perms[m.key] = { read: false, create: false, write: false, unlink: false, export: false, ...(rule?.perms?.[m.key] || {}) };
        }
        this.state.edit = { id: rule?.id || 0, group: rule?.group || "", users: [...(rule?.users || [])], perms };
    }

    close() {
        this.state.edit = null;
    }

    reset() {
        for (const key in this.state.edit.perms) {
            for (const op of OP_KEYS) {
                this.state.edit.perms[key][op] = false;
            }
        }
    }

    /** Tích 1 ô; tích Thêm/Sửa/Xóa/Xuất thì tự tích Xem, bỏ Xem thì bỏ hết dòng. */
    setFlag(key, op, value) {
        const flags = this.state.edit.perms[key];
        flags[op] = value;
        if (value && op !== "read") {
            flags.read = true;
        }
        if (!value && op === "read") {
            for (const o of OP_KEYS) {
                flags[o] = false;
            }
        }
    }

    onToggle(key, op, ev) {
        const value = ev.target.checked;
        for (const o of op === "all" ? OP_KEYS : [op]) {
            this.setFlag(key, o, value);
        }
    }

    onFolder(f, op, ev) {
        for (const m of f.menus) {
            this.setFlag(m.key, op, ev.target.checked);
        }
    }

    onColumn(op, ev) {
        for (const key in this.state.edit.perms) {
            this.setFlag(key, op, ev.target.checked);
        }
    }

    onUserAdd(ev) {
        const e = this.state.edit;
        const name = ev.target.value.trim();
        const u = this.state.perm.users.find((x) => x.name === name);
        ev.target.value = "";
        if (u && !e.users.some((x) => x.id === u.id)) {
            e.users.push(u);
        } else if (name && !u) {
            this.notification.add(`Không tìm thấy user "${name}".`, { type: "warning" });
        }
    }

    /** Nạp toàn bộ user của một nhóm LUG Permission. */
    onLugGroup(ev) {
        const e = this.state.edit;
        const g = this.state.perm.groups.find((x) => x.name === ev.target.value);
        ev.target.value = "";
        const allowed = new Set(this.state.perm.users.map((u) => u.id));
        for (const u of g?.users || []) {
            if (allowed.has(u.id) && !e.users.some((x) => x.id === u.id)) {
                e.users.push(u);
            }
        }
    }

    onUserRemove(u) {
        this.state.edit.users = this.state.edit.users.filter((x) => x.id !== u.id);
    }

    payload(r) {
        return { id: r.id, group: r.group, user_ids: r.users.map((u) => u.id), perms: r.perms };
    }

    async _save(rules, message) {
        this.state.saving = true;
        try {
            await this.orm.call("phan.he.perm.rule", "save_rules", [rules]);
        } finally {
            this.state.saving = false;
        }
        this.notification.add(message, { type: "success" });
        this.state.edit = null;
        await this.load();
        this.props.onSaved?.();
    }

    async save() {
        const e = this.state.edit;
        if (!e.group.trim()) {
            this.notification.add("Nhập tên nhóm quyền.", { type: "warning" });
            return;
        }
        if (!e.users.length) {
            this.notification.add("Chọn ít nhất một user.", { type: "warning" });
            return;
        }
        const rules = this.state.perm.rules.filter((r) => r.id !== e.id).map((r) => this.payload(r));
        rules.push(this.payload({ id: e.id, group: e.group.trim(), users: e.users, perms: e.perms }));
        await this._save(rules, "Đã lưu phân quyền.");
    }

    remove() {
        const e = this.state.edit;
        this.dialog.add(ConfirmationDialog, {
            title: "Xóa nhóm quyền",
            body: `Xóa nhóm quyền "${e.group || ""}"? User trong nhóm sẽ quay về phân quyền cũ (Nhóm quyền / Ma trận theo user).`,
            confirmLabel: "Xóa nhóm",
            cancelLabel: "Hủy",
            confirm: () => this._save(
                this.state.perm.rules.filter((r) => r.id !== e.id).map((r) => this.payload(r)),
                "Đã xóa nhóm quyền."
            ),
            cancel: () => {},
        });
    }
}
