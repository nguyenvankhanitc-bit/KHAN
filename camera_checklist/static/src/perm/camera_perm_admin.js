/** @odoo-module **/
import { Component, onWillStart, useEffect, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/** Quản trị phân quyền Check Camera (danh sách nhóm quyền + ma trận Xem/Thêm/Sửa/Xóa/Xuất Excel + miền được xem). */
export class CameraPermAdmin extends Component {
    static template = "camera_checklist.PermAdmin";
    static props = { "*": true };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({ perm: null, permQ: "", permClosed: {}, permEdit: null });
        onWillStart(() => this.loadPerm());
        this.rootRef = useRef("root");
        // Bỏ tooltip debug của field (hiện khi di chuột vào ma trận ở chế độ ?debug=1)
        useEffect(() => {
            const el = this.rootRef.el;
            for (const node of [el, el?.closest("[data-tooltip-info]"), el?.closest(".o_field_widget")]) {
                if (node) {
                    for (const key of ["tooltip", "tooltipTemplate", "tooltipInfo"]) {
                        delete node.dataset[key];
                    }
                }
            }
        });
    }

    async loadPerm() {
        try {
            this.state.perm = await this.orm.call("camera.perm.rule", "get_rules", []);
            this.state.permEdit = null;
        } catch (error) {
            this.notifyError(error);
        }
    }

    get permList() {
        const q = this.state.permQ.trim().toLowerCase();
        return (this.state.perm?.rules || []).filter(
            (r) =>
                !q ||
                (r.group || "").toLowerCase().includes(q) ||
                (r.users || []).some((u) => (u.name || "").toLowerCase().includes(q))
        );
    }

    get permOps() {
        return [
            ["read", "Xem", "fa-eye"],
            ["create", "Thêm", "fa-plus"],
            ["write", "Sửa", "fa-pencil"],
            ["unlink", "Xóa", "fa-trash"],
            ["export", "Xuất Excel", "fa-file-excel-o"],
            ["approve", "Duyệt / Trả task", "fa-check-square-o"],
        ];
    }

    get permFolders() {
        const p = this.state.perm;
        if (!p) {
            return [];
        }
        return p.folders.map((f) => ({
            ...f,
            menus: p.menus.filter((m) => m.folder === f.id),
        }));
    }

    toggleFolder(id) {
        this.state.permClosed[id] = !this.state.permClosed[id];
    }

    folderChecked(f, op) {
        return f.menus.every((m) => this.state.permEdit.perms[m.key][op]);
    }

    onPermFolder(f, op, ev) {
        for (const m of f.menus) {
            this.onPermToggle(m.key, op, ev);
        }
    }

    permAll(r, key) {
        return Object.values(r.perms[key]).every(Boolean);
    }

    get permOverlaps() {
        const e = this.state.permEdit;
        if (!e) {
            return [];
        }
        const ids = new Set(e.users.map((u) => u.id));
        return (this.state.perm?.rules || [])
            .filter((r) => r.id !== e.id)
            .map((r) => ({ rule: r, users: r.users.filter((u) => ids.has(u.id)) }))
            .filter((o) => o.users.length)
            .map((o) => ({
                ...o,
                label: o.rule.group || o.rule.users.map((u) => u.name).join(", "),
            }));
    }

    permOtherGrant(key, op) {
        return this.permOverlaps
            .filter((o) => o.rule.perms?.[key]?.[op])
            .map((o) => o.label);
    }

    onPermOpenOther(rule) {
        this.onPermOpen(rule);
    }

    onPermOpen(rule) {
        const perms = {};
        for (const m of this.state.perm.menus) {
            perms[m.key] = {
                read: false,
                create: false,
                write: false,
                unlink: false,
                export: false,
                approve: false,
                ...(rule?.perms[m.key] || {}),
            };
        }
        this.state.permEdit = {
            src: rule || null,
            id: rule?.id || 0,
            group: rule?.group || "",
            users: [...(rule?.users || [])],
            perms,
            regions: rule?.regions ? [...rule.regions] : (this.state.perm.region_options || []).map((o) => o.value),
            lug: "",
        };
    }

    onPermClose() {
        this.state.permEdit = null;
    }

    onPermReset() {
        const e = this.state.permEdit;
        for (const k in e.perms) {
            Object.assign(e.perms[k], {
                read: false,
                create: false,
                write: false,
                unlink: false,
                export: false,
                approve: false,
            });
        }
    }

    onPermToggle(key, op, ev) {
        const v = ev.target.checked;
        for (const o of op === "all" ? ["read", "create", "write", "unlink", "export", "approve"] : [op]) {
            this.state.permEdit.perms[key][o] = v;
        }
    }

    onPermColumn(op, ev) {
        for (const k in this.state.permEdit.perms) {
            this.state.permEdit.perms[k][op] = ev.target.checked;
        }
    }

    onPermUserAdd(ev) {
        const e = this.state.permEdit;
        const u = this.state.perm.users.find((x) => x.name === ev.target.value.trim());
        ev.target.value = "";
        if (u && !e.users.some((x) => x.id === u.id)) {
            e.users.push(u);
        }
    }

    onPermLugGroup(ev) {
        const e = this.state.permEdit;
        const g = this.state.perm.groups.find((x) => x.name === ev.target.value);
        ev.target.value = "";
        for (const u of g?.users || []) {
            if (!e.users.some((x) => x.id === u.id)) {
                e.users.push(u);
            }
        }
    }

    onPermUserRemove(u) {
        const e = this.state.permEdit;
        e.users = e.users.filter((x) => x.id !== u.id);
    }

    async onPermSave() {
        const e = this.state.permEdit;
        if (!e.users.length) {
            return this.notification.add("Chọn ít nhất một user.", { type: "warning" });
        }
        try {
            const rules = this.state.perm.rules
                .filter((r) => r.id !== e.id || !e.id)
                .map(this.permPayload);
            rules.push(
                this.permPayload({
                    id: e.id,
                    group: e.group.trim(),
                    users: e.users,
                    perms: e.perms,
                    regions: e.regions,
                })
            );
            await this.orm.call("camera.perm.rule", "save_rules", [rules]);
            this.notification.add("Đã lưu phân quyền.", { type: "success" });
            return this.loadPerm();
        } catch (error) {
            this.notifyError(error);
        }
    }

    async onPermDelete() {
        const e = this.state.permEdit;
        try {
            const rules = this.state.perm.rules
                .filter((r) => r.id !== e.id)
                .map(this.permPayload);
            await this.orm.call("camera.perm.rule", "save_rules", [rules]);
            this.notification.add("Đã xóa nhóm phân quyền.", { type: "success" });
            return this.loadPerm();
        } catch (error) {
            this.notifyError(error);
        }
    }

    onPermRegion(value, ev) {
        const e = this.state.permEdit;
        e.regions = ev.target.checked ? [...new Set([...e.regions, value])] : e.regions.filter((v) => v !== value);
    }

    permPayload(r) {
        return {
            regions: r.regions === undefined ? null : r.regions,
            id: r.id,
            group: r.group,
            user_ids: r.users.map((u) => u.id),
            perms: r.perms,
        };
    }

    notifyError(error) {
        const message =
            error?.data?.message || error?.message || "Không mở được màn hình này.";
        this.notification.add(message, { type: "danger" });
    }
}

registry.category("fields").add("camera_perm_admin", {
    component: CameraPermAdmin,
    supportedTypes: ["char"],
});
