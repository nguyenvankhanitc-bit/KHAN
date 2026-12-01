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
import { CameraPermAdmin } from "../perm/camera_perm_admin";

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
    static components = { PhanHeInternetShell, CameraScheduleGrid, CameraNoSaleReport, CameraPermAdmin };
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
        });
        onWillStart(async () => {
            const [isManager, rights] = await Promise.all([
                user.hasGroup("camera_checklist.group_camera_manager"),
                this.orm.call("camera.perm.rule", "get_my_rights", []),
            ]);
            this.state.isManager = isManager;
            this.state.rights = rights;
            // Lỗi tải số liệu / màn hình đầu không làm sập cả màn Check Camera: báo lỗi rồi vẫn mở menu
            try {
                if (this.showOverview) {
                    await this.loadOverview();
                } else {
                    const firstChild = this.navSections.flatMap((s) => s.children || [])[0];
                    if (firstChild) {
                        await this.onNavChild(firstChild);
                    }
                }
            } catch (error) {
                this.notifyError(error);
            }
        });
    }

    get canSeeAllSchedules() {
        const r = this.state.rights;
        return this.state.isManager || Boolean(r && (r.schedule?.approve || r.schedule_review?.approve));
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
                        label: "Check Camera",
                        icon: "fa-video-camera",
                        iconTone: "active",
                    },
                    {
                        id: "schedule",
                        label: this.canSeeAllSchedules ? "DS kiểm tra Camera" : "DS chờ Admin K.Tra",
                        icon: "fa-list",
                        iconTone: "alert",
                        action: this.canSeeAllSchedules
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


    notifyError(error) {
        const message =
            error?.data?.message || error?.message || "Không mở được màn hình này.";
        this.notification.add(message, { type: "danger" });
    }
}

registry.category("actions").add("camera_checklist_shell", CameraChecklistShell);
