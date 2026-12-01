/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { user } from "@web/core/user";
import { evaluateExpr } from "@web/core/py_js/py";
import { Component, onWillStart, useState } from "@odoo/owl";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { PhanHeInternetShell } from "@lug_phan_he/internet_shell/phan_he_internet_shell";
import { CameraScheduleGrid } from "../schedule_grid/camera_schedule_grid";
import { CameraNoSaleReport } from "../report/camera_no_sale_report";

function normalizeViews(act, preferredType) {
    const views = Array.isArray(act.views) ? act.views.map((view) => [...view]) : [];
    if (!views.some((view) => view[1] === "form")) {
        views.push([false, "form"]);
    }
    if (preferredType !== "form" && !views.some((view) => view[1] === "list")) {
        views.push([false, "list"]);
    }
    if (!views.some((view) => view[1] === "search")) {
        views.push([false, "search"]);
    }
    return views;
}

export class CameraChecklistShell extends Component {
    static template = "camera_checklist.Shell";
    static components = { PhanHeInternetShell, CameraScheduleGrid, CameraNoSaleReport };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.state = useState({
            isManager: false,
            rights: null,
            activeNav: "overview",
            contentMode: "dashboard",
            openGroups: { work: true, settings: true },
            embeddedViewProps: null,
            viewKey: 1,
            overview: {
                date: "",
                check_count: 0,
                completion_rate: 0,
                violation_count: 0,
                pending_hrm_count: 0,
                checks: [],
            },
            perm: null,
            permQ: "",
            permClosed: {},
            permEdit: null,
        });
        onWillStart(async () => {
            const [isManager, rights] = await Promise.all([
                user.hasGroup("camera_checklist.group_camera_manager"),
                this.orm.call("camera.perm.rule", "get_my_rights", []),
            ]);
            this.state.isManager = isManager;
            this.state.rights = rights;
            if (this.showOverview) {
                await this.loadOverview();
            } else {
                const firstChild = this.navSections.flatMap((s) => s.children || [])[0];
                if (firstChild) {
                    await this.onNavChild(firstChild);
                }
            }
        });
    }

    get brand() {
        return "CHECK CAMERA";
    }

    get showOverview() {
        return !this.state.rights || Boolean(this.state.rights.overview?.read);
    }

    get navSections() {
        const rights = this.state.rights;
        const sections = [
            {
                id: "work",
                label: "Quản lý công việc",
                icon: "fa-check-square-o",
                iconTone: "manage",
                children: [
                    {
                        id: "schedule_grid",
                        label: "Lịch check camera",
                        icon: "fa-calendar",
                        iconTone: "store",
                    },
                    {
                        id: "checklist",
                        label: "Check list camera",
                        icon: "fa-video-camera",
                        iconTone: "active",
                    },
                    {
                        id: "schedule",
                        label: this.state.isManager ? "DS kiểm tra Camera" : "Lịch check của tôi",
                        icon: "fa-list",
                        iconTone: "alert",
                        action: this.state.isManager
                            ? "camera_checklist.action_camera_check_schedule"
                            : "camera_checklist.action_camera_check_schedule_my",
                    },
                    {
                        id: "schedule_review",
                        label: "DS đã kiểm tra",
                        icon: "fa-check-circle",
                        iconTone: "payment",
                        action: "camera_checklist.action_camera_check_schedule_review",
                    },
                ],
            },
            {
                id: "report",
                label: "Báo cáo",
                icon: "fa-bar-chart",
                iconTone: "report",
                children: [
                    {
                        id: "report_no_sale",
                        label: "Báo cáo No Sale",
                        icon: "fa-line-chart",
                        iconTone: "report",
                    },
                ],
            },
            {
                id: "settings",
                label: "Cài đặt",
                icon: "fa-cog",
                children: [
                    {
                        id: "config",
                        label: "Tên công việc Bảng A",
                        icon: "fa-list-ul",
                        action: "camera_checklist.action_camera_task_template",
                    },
                    {
                        id: "criteria",
                        label: "Tiêu chí đánh giá",
                        icon: "fa-check-square",
                        action: "camera_checklist.action_camera_criterion",
                    },
                    {
                        id: "store_setup",
                        label: "Cài đặt cửa hàng",
                        icon: "fa-building",
                        action: "camera_checklist.action_camera_store",
                    },
                    ...(this.state.isManager
                        ? [
                              {
                                  id: "access",
                                  label: "Phân quyền hệ thống",
                                  icon: "fa-shield",
                              },
                          ]
                        : []),
                ],
            },
        ];
        if (!rights) {
            return sections;
        }
        return sections
            .map((sec) => ({
                ...sec,
                children: sec.children.filter((c) => c.id !== "access" && Boolean(rights[c.id]?.read)),
            }))
            .filter((sec) => sec.children.length > 0);
    }

    formatDate(iso) {
        if (!iso || !iso.includes("-")) {
            return iso || "";
        }
        const [year, month, day] = iso.split("-");
        return `${day}/${month}/${year}`;
    }

    isGroupOpen(groupId) {
        return Boolean(this.state.openGroups[groupId]);
    }

    toggleGroup(groupId) {
        this.state.openGroups[groupId] = !this.state.openGroups[groupId];
    }

    navChildClass(child) {
        return (this.state.activeNav === child.id ? "is-active " : "") + (child.iconTone ? `is-icon-${child.iconTone}` : "");
    }

    async loadOverview() {
        this.state.overview = await this.orm.call(
            "camera.daily.check",
            "get_shell_overview",
            []
        );
    }

    onOverview() {
        if (!this.showOverview) {
            return;
        }
        this.state.activeNav = "overview";
        this.state.contentMode = "dashboard";
        this.state.embeddedViewProps = null;
        this.loadOverview();
    }

    async onNavChild(child) {
        if (!child) {
            return;
        }
        if (child.id === "access") {
            this.state.openGroups.settings = true;
            this.state.activeNav = "access";
            this.state.contentMode = "perm";
            this.state.embeddedViewProps = null;
            await this.loadPerm();
            return;
        }
        if (child.id === "report_no_sale") {
            this.state.openGroups.report = true;
            this.state.activeNav = child.id;
            this.state.contentMode = "report_no_sale";
            this.state.embeddedViewProps = null;
            return;
        }
        this.state.openGroups.work = true;
        if (child.id === "checklist") {
            await this.openChecklist();
            return;
        }
        if (child.id === "schedule_grid") {
            this.state.activeNav = child.id;
            this.state.contentMode = "schedule";
            this.state.embeddedViewProps = null;
            return;
        }
        if (child.action) {
            this.state.openGroups.settings = true;
            await this.openAction(child.action, child.id);
        }
    }

    async openChecklist() {
        try {
            const act = await this.orm.call(
                "camera.daily.check",
                "action_open_today_sheet",
                []
            );
            this.showWindow(act, "checklist", "form", act.res_id);
        } catch (error) {
            this.notifyError(error);
        }
    }

    async openCheck(resId) {
        this.showWindow(
            {
                res_model: "camera.daily.check",
                views: [[false, "form"]],
                domain: [],
                context: {},
            },
            "overview",
            "form",
            resId
        );
    }

    async openAction(xmlid, navId) {
        try {
            const act = await this.action.loadAction(xmlid);
            const viewMode = String(act.view_mode || "list,form");
            const type = viewMode.split(",")[0] === "form" ? "form" : "list";
            this.showWindow(act, navId, type, false);
        } catch (error) {
            this.notifyError(error);
        }
    }

    showWindow(act, navId, type, resId) {
        const views = normalizeViews(act, type);
        const typed = views.find((view) => view[1] === type);
        const viewProps = {
            resModel: act.res_model,
            type,
            views,
            domain: this.evalActionValue(act.domain, []),
            context: this.evalActionValue(act.context, {}),
            display: { controlPanel: {} },
            loadActionMenus: true,
            loadIrFilters: false,
            selectRecord: (id) => this.showWindow(act, navId, "form", id),
            createRecord: () => this.showWindow(act, navId, "form", false),
        };
        if (typed && typed[0]) {
            viewProps.viewId = typed[0];
        }
        if (type === "form") {
            viewProps.resId = resId || false;
        }
        this.state.viewKey += 1;
        this.state.activeNav = navId;
        this.state.embeddedViewProps = viewProps;
        this.state.contentMode = "view";
    }

    evalActionValue(value, fallback) {
        // loadAction trả context / domain dạng chuỗi Python, cần evaluate để giữ search_default_*
        if (!value) {
            return fallback;
        }
        if (typeof value !== "string") {
            return value;
        }
        try {
            return evaluateExpr(value, { ...user.context, uid: user.userId });
        } catch {
            return fallback;
        }
    }

    // ------------------------------------------------------------------
    // Quản trị phân quyền (ma trận giống Checklist Audit)
    // ------------------------------------------------------------------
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
                ...(rule?.perms[m.key] || {}),
            };
        }
        this.state.permEdit = {
            src: rule || null,
            id: rule?.id || 0,
            group: rule?.group || "",
            users: [...(rule?.users || [])],
            perms,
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
            });
        }
    }

    onPermToggle(key, op, ev) {
        const v = ev.target.checked;
        for (const o of op === "all" ? ["read", "create", "write", "unlink", "export"] : [op]) {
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

    permPayload(r) {
        return {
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

registry.category("actions").add("camera_checklist_shell", CameraChecklistShell);
