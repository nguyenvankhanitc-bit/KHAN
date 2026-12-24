/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { user } from "@web/core/user";
import { session } from "@web/session";
import { evaluateExpr } from "@web/core/py_js/py";
import { Component, markup, onMounted, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { View } from "@web/views/view";
import { FormViewDialog } from "@web/views/view_dialogs/form_view_dialog";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { PhanHeInternetShell } from "@lug_phan_he/internet_shell/phan_he_internet_shell";

/**
 * Ngày nghỉ — dùng chung khung menu trái với Checklist Audit (PhanHeInternetShell).
 * Menu trái dựng từ menu gốc của app Ngày nghỉ (menu service đã lọc theo quyền),
 * nên menu do module khác thêm vào cũng tự hiện. Màn hình gốc nhúng ở khung phải.
 */

const ROOT_XMLID = "hr_holidays.menu_hr_holidays_root";
const ANALYTICS_REPORT_MODEL = "hr.leave.analytics.report";
const OVERVIEW_XMLID = "hr_holidays.menu_hr_holidays_dashboard";
const LEAVE_FORM_XMLID = "time_off_custom_ui.hr_leave_view_form_lug_layout";
const HANDOVER_MENU_XMLID = "time_off_custom_ui.menu_lug_leave_handover_me";
// Quản lý > Ngày nghỉ: số đơn đang chờ tôi duyệt (đỏ) + mặc định xem dạng danh sách
const APPROVE_MENU_XMLID = "hr_holidays.menu_open_department_leave_approve";
const DAILY_MENU_XMLID = "hr_leave_daily_report.menu_hr_leave_daily_report";
const CALENDAR_MENU_XMLID = "hr_holidays.hr_leave_menu_new_request";
const MY_LEAVE_MENU_XMLID = "hr_holidays.hr_leave_menu_my";
const LEAVE_KANBAN_MOBILE_XMLID = "time_off_custom_ui.hr_leave_view_kanban_lug_mobile";

// Tab trạng thái trên điện thoại
const MOBILE_TABS = [
    { key: "all", label: "Tất cả" },
    { key: "handover", label: "Chờ bàn giao" },
    { key: "approve", label: "Chờ duyệt" },
    { key: "validate", label: "Đã duyệt" },
    { key: "refuse", label: "Từ chối" },
    { key: "cancel", label: "Đã hủy" },
];

// xmlid menu -> [icon, màu icon của khung dùng chung]
// Đổi tên mục menu trong khung Ngày nghỉ (chỉ hiển thị, không đổi menu gốc)
const MENU_LABELS = {
    "hr_holidays.hr_leave_menu_new_request": "Lịch nghỉ phép",
    "hr_holidays.hr_leave_menu_my": "Theo dõi đơn nghỉ phép",
    "hr_holidays.menu_open_department_leave_approve": "Tất cả đơn nghỉ phép",
    "hr_holidays.menu_hr_holidays_dashboard": "Tổng quan ngày nghỉ",
};

// Màu biểu đồ Tổng quan (gán theo loại phép, giống nhau giữa các miền; đạt tương phản >= 4.5:1 với chữ trắng)
const OV_COLORS = ["#0e7490", "#b45309", "#15803d", "#4f46e5", "#7e22ce", "#b91c1c", "#be185d", "#0f766e", "#475569", "#4d7c0f"];

// Ẩn khỏi khung Ngày nghỉ (menu gốc vẫn giữ)
const HIDDEN_MENUS = new Set(["hr_holidays.menu_open_allocation"]);

/** Tháng hiện tại dạng "YYYY-MM". */
function currentMonth() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

/** Ngày hiện tại dạng "YYYY-MM-DD". */
function currentDate() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const MENU_ICONS = {
    "hr_holidays.menu_hr_holidays_my_leaves": ["fa-user", "active"],
    "hr_holidays.hr_leave_menu_new_request": ["fa-calendar", "manage"],
    "hr_holidays.hr_leave_menu_my": ["fa-plane", "payment"],
    "hr_holidays.menu_open_allocation": ["fa-gift", "store"],
    "time_off_custom_ui.menu_lug_leave_handover_me": ["fa-exchange", "alert"],
    "hr_holidays.menu_hr_holidays_management": ["fa-check-square-o", "manage"],
    "hr_holidays.menu_open_department_leave_approve": ["fa-check-circle", "active"],
    "hr_holidays.hr_holidays_menu_manager_approve_allocations": ["fa-calendar-plus-o", "payment"],
    "hr_holidays.menu_hr_holidays_report": ["fa-bar-chart", "report"],
    "hr_holidays.menu_hr_available_holidays_report_tree": ["fa-users", "report"],
    "hr_holidays.menu_hr_holidays_summary_all": ["fa-pie-chart", "store"],
    "hr_holidays.menu_hr_holidays_balance": ["fa-balance-scale", "payment"],
    "hr_holidays.menu_hr_holidays_configuration": ["fa-cog", ""],
    "hr_holidays.hr_holidays_status_menu_configuration": ["fa-tags", "manage"],
    "hr_holidays.hr_holidays_accrual_menu_configuration": ["fa-line-chart", "report"],
    "hr_holidays.hr_holidays_public_time_off_menu_configuration": ["fa-flag", "alert"],
    "hr_holidays.hr_holidays_mandatory_day_menu_configuration": ["fa-star", "store"],
    // Báo cáo (hr_leave_analytics)
    "hr_leave_analytics.menu_hr_leave_analytics_dashboard": ["fa-tachometer", "overview"],
    "hr_leave_analytics.menu_hr_leave_analytics_mien_nam": ["fa-map-marker", "physical"],
    "hr_leave_analytics.menu_hr_leave_analytics_mien_bac": ["fa-map-marker", "payment"],
    "hr_leave_analytics.menu_hr_leave_analytics_mien_dtt": ["fa-map-marker", "alert"],
    "hr_leave_analytics.menu_hr_leave_analytics_mien_vp": ["fa-building", "list"],
    "hr_leave_analytics.menu_hr_leave_analytics_mien_compare": ["fa-columns", "report"],
    "hr_leave_analytics.menu_hr_leave_analytics_employee_watch": ["fa-user-circle", "suspend"],
    "hr_leave_analytics.menu_hr_leave_analytics_store_rank": ["fa-trophy", "store"],
    "hr_leave_analytics.menu_hr_leave_analytics_store_alert": ["fa-exclamation-triangle", "overdue"],
    "hr_leave_analytics.menu_hr_leave_analytics_detail": ["fa-table", "manage"],
    "hr_leave_analytics.menu_hr_leave_history_report": ["fa-history", "virtual"],
};

const VIEW_TYPES = {
    calendar: ["fa-calendar", "Lịch"],
    list: ["fa-list-ul", "Danh sách"],
    kanban: ["fa-th-large", "Kanban"],
    pivot: ["fa-table", "Pivot"],
    graph: ["fa-area-chart", "Biểu đồ"],
    activity: ["fa-clock-o", "Hoạt động"],
    gantt: ["fa-tasks", "Gantt"],
    map: ["fa-map-marker", "Bản đồ"],
};

function menuIcon(node, fallback) {
    const [icon, tone] = MENU_ICONS[node.xmlid] || [fallback, ""];
    return { icon, iconTone: tone };
}

function leavesOf(node) {
    const kids = node.childrenTree || [];
    if (kids.length) {
        return kids.flatMap(leavesOf);
    }
    return node.actionID ? [node] : [];
}

export class LugTimeOffShell extends Component {
    static template = "time_off_custom_ui.Shell";
    static components = { PhanHeInternetShell, View };
    static props = { ...standardActionServiceProps, startActionId: { type: Number, optional: true },
        startResId: { type: Number, optional: true },
    };

    setup() {
        this.menu = useService("menu");
        this.action = useService("action");
        this.notification = useService("notification");
        this.dialog = useService("dialog");
        this.ui = useService("ui");
        this.orm = useService("orm");
        this.state = useState({
            badges: {},
            tab: "all",
            tabIds: null,
            activeNav: "",
            anaKpi: null,
            clientNav: "",
            clientKey: 0,
            openGroups: {},
            viewProps: null,
            viewKey: 1,
            viewType: "",
            title: "",
            prevType: "",
            menuXmlid: "",
            month: currentMonth(),
            approveStatus: "all",
            approveMien: "",
            approveStore: "",
            approveEmp: "",
            approveCounts: { all: 0, pending: 0, validate: 0, cancel: 0 },
            approveStores: [],
            approveMatchIds: null,
            flowStrip: [],
            approveTab: "list",
            flowBoard: [],
            flowBoardLoading: false,
            ovMonth: currentMonth(),
            ovData: null,
            ovLoading: false,
            flowIdx: 0,
            calSearch: "",
            calSearchOpen: false,
            calMatchIds: null,
            calHeaderLabel: "",
            myStatus: "all",
            myPeriod: `year:${new Date().getFullYear()}`,
            myType: "",
            myQuery: "",
            myCounts: { all: 0, pending: 0, validate: 0, cancel: 0 },
            myTypes: [],
            myMatchIds: null,
            dailyDate: currentDate(),
            dailyMien: "",
            dailyQuery: "",
            dailyStatus: "all",
            dailyCounts: { all: 0, pending: 0, validate: 0, cancel: 0 },
            dailyMatchIds: null,
            exporting: false,
            permRights: null,
            permCanManage: false,
            perm: null,
            permEdit: null,
            permQ: "",
            permClosed: {},
            permSaving: false,
        });
        this._filterTimer = null;
        this._calSearchTimer = null;
        this._myRows = [];
        this._myQueryTimer = null;
        this._dailyRows = [];
        this._dailyQueryTimer = null;
        this.current = null;
        this.clientAct = null;
        // Bấm Chấp nhận / Từ chối bàn giao (hoặc duyệt) ngay trên dòng → cập nhật lại số trên menu trái
        this._onBodyButtonClick = (ev) => {
            const btn = ev.target.closest && ev.target.closest(".o_lug_timeoff_body button[name]");
            if (btn && /handover|approve|validate|refuse/.test(btn.getAttribute("name") || "")) {
                setTimeout(() => this.loadBadges(), 1500);
            }
        };
        onMounted(() => document.addEventListener("click", this._onBodyButtonClick, true));
        onWillUnmount(() => document.removeEventListener("click", this._onBodyButtonClick, true));
        this.navSections = [];
        onWillStart(async () => {
            // Phân quyền hạng mục Ngày nghỉ: nạp quyền trước rồi mới dựng menu trái
            await this.loadPermRights();
            this.navSections = this.buildNav();
            for (const s of this.navSections) {
                this.state.openGroups[s.id] = true;
            }
            await Promise.all([this.openStart(), this.loadBadges()]);
        });
    }

    /** Số đơn đang chờ mình xác nhận bàn giao (badge cạnh mục "Bàn giao công việc"). */
    async loadBadges() {
        try {
            this.state.badges = await this.orm.call("hr.leave", "lug_shell_badges", [], {
                month: this.state.month || false,
            });
        } catch {
            this.state.badges = {};
        }
    }

    get brand() {
        return "NGÀY NGHỈ";
    }

    buildNav() {
        const app = this.menu.getApps().find((a) => a.xmlid === ROOT_XMLID);
        this.overviewMenu = null;
        if (!app) {
            return [];
        }
        const tree = this.menu.getMenuAsTree(app.id);
        const toChild = (node) => ({
            id: `m${node.id}`,
            label: MENU_LABELS[node.xmlid] || node.name,
            actionID: node.actionID,
            xmlid: node.xmlid,
            ...(node.xmlid === HANDOVER_MENU_XMLID ? { badgeKey: "handover", tone: "warn" } : {}),
            ...(node.xmlid === APPROVE_MENU_XMLID ? { badgeKey: "approve", tone: "danger" } : {}),
            ...menuIcon(node, "fa-circle-o"),
        });
        const sections = [];
        const loose = [];
        for (const node of tree.childrenTree || []) {
            if (node.xmlid === OVERVIEW_XMLID) {
                if (this.permCan(node.xmlid, "read")) {
                    this.overviewMenu = toChild(node);
                }
                continue;
            }
            if (!(node.childrenTree || []).length) {
                if (node.actionID && !HIDDEN_MENUS.has(node.xmlid) && this.permCan(node.xmlid || `menu_${node.id}`, "read")) {
                    loose.push(toChild(node));
                }
                continue;
            }
            const children = leavesOf(node)
                .filter((n) => !HIDDEN_MENUS.has(n.xmlid) && this.permCan(n.xmlid || `menu_${n.id}`, "read"))
                .map(toChild);
            if (children.length) {
                sections.push({ id: `s${node.id}`, label: node.name, ...menuIcon(node, "fa-folder-o"), children });
            }
        }
        if (loose.length) {
            sections.push({ id: "other", label: "Khác", icon: "fa-th", iconTone: "", children: loose });
        }
        // Cài đặt › Phân quyền (chỉ Admin / Time Off Administrator)
        if (this.state.permCanManage) {
            sections.push({
                id: "s_lug_perm",
                label: "Cài đặt",
                icon: "fa-cog",
                iconTone: "",
                children: [{ id: "lug_perm", label: "Phân quyền", icon: "fa-shield", iconTone: "", xmlid: "" }],
            });
        }
        return sections;
    }

    get firstChild() {
        return this.navSections[0]?.children[0] || this.overviewMenu;
    }

    get showOverview() {
        return Boolean(this.overviewMenu);
    }

    async openStart() {
        // Mở 1 đơn từ Thảo luận / thông báo / link → vào đúng mục rồi bật popup đơn
        const resId = this.props.startResId;
        if (resId) {
            let xmlid = false;
            try {
                xmlid = await this.orm.call("hr.leave", "lug_shell_target", [resId]);
            } catch {
                xmlid = false;
            }
            const all = this.navSections.flatMap((s) => s.children);
            const target = all.find((c) => c.xmlid === xmlid) || this.firstChild;
            if (target) {
                await this.openMenu(target, target === this.overviewMenu ? "overview" : target.id);
            }
            if (this.current?.act.res_model === "hr.leave") {
                this.openForm(resId);
            }
            return;
        }
        // Đến từ link / bookmark / menu của màn hình gốc → mở đúng mục đó trong khung
        const startId = this.props.startActionId;
        if (startId) {
            if (this.overviewMenu?.actionID === startId) {
                return this.openMenu(this.overviewMenu, "overview");
            }
            const hit = this.navSections.flatMap((s) => s.children).find((c) => c.actionID === startId);
            if (hit) {
                return this.openMenu(hit, hit.id);
            }
        }
        const first = this.firstChild;
        if (first) {
            await this.openMenu(first, first === this.overviewMenu ? "overview" : first.id);
        }
    }

    // --- khung dùng chung ---
    isGroupOpen(id) {
        return Boolean(this.state.openGroups[id]);
    }

    toggleGroup(id) {
        this.state.openGroups[id] = !this.state.openGroups[id];
    }

    navChildClass(child) {
        return (this.state.activeNav === child.id ? "is-active " : "") + (child.iconTone ? `is-icon-${child.iconTone}` : "");
    }

    onOverview() {
        const target = this.overviewMenu || this.firstChild;
        if (target) {
            this.openMenu(target, this.overviewMenu ? "overview" : target.id);
        }
    }

    onNavChild(child) {
        if (child && child.id === "lug_perm") {
            this.openPermPage();
            return;
        }
        if (child) {
            this.openMenu(child, child.id);
        }
    }

    // --- mở màn hình gốc trong khung phải ---
    async openMenu(child, navId) {
        try {
            const act = await this.action.loadAction(child.actionID);
            // Báo cáo / Dashboard (client action) → hiện ngay trong khung phải, không rời menu trái
            if (this.openClientAction(act, child, navId)) {
                return;
            }
            if (act.type !== "ir.actions.act_window" || act.target === "new" || !act.res_model) {
                await this.action.doAction(act);
                return;
            }
            this.current = {
                act,
                domain: this.evalValue(act.domain, []),
                context: { ...this.evalValue(act.context, {}) },
            };
            if (child.xmlid === APPROVE_MENU_XMLID && this.storeScopeDomain?.length) {
                this.current.domain = [...(this.current.domain || []), ...this.storeScopeDomain];
            }
            this.state.activeNav = navId;
            if (navId === "overview") {
                this.loadRegionOverview();
            }
            this.state.menuXmlid = child.xmlid || "";
            this.state.title = MENU_LABELS[child.xmlid] || act.display_name || act.name || child.label;
            this.state.prevType = "";
            this.loadBadges();
            this.state.tab = "all";
            this.state.tabIds = null;
            if (child.xmlid === APPROVE_MENU_XMLID) {
                this.state.approveStatus = "all";
                this.state.approveMien = "";
                this.state.approveStore = "";
                this.state.approveEmp = "";
                this.state.approveMatchIds = null;
            }
            if (child.xmlid === CALENDAR_MENU_XMLID) {
                this.state.calSearch = "";
                this.state.calMatchIds = null;
                this.state.calHeaderLabel = "";
            }
            if (child.xmlid === MY_LEAVE_MENU_XMLID || child.xmlid === HANDOVER_MENU_XMLID) {
                this.state.myStatus = "all";
                this.state.myPeriod = `year:${new Date().getFullYear()}`;
                this.state.myType = "";
                this.state.myQuery = "";
                this.state.myMatchIds = null;
            }
            if (child.xmlid === DAILY_MENU_XMLID || act.res_model === "hr.leave.daily.report") {
                this.state.dailyDate = currentDate();
                this.state.dailyMien = "";
                this.state.dailyQuery = "";
                this.state.dailyStatus = "all";
                this.state.dailyMatchIds = null;
            }
            let first = this.viewTypes[0] || "list";
            // Điện thoại: đơn nghỉ phép hiện dạng thẻ
            if (this.isMobileLeave && ["list", "kanban"].includes(first)) {
                first = "kanban";
            } else if (!this.ui.isSmall && first === "kanban" && this.viewTypes.includes("list")) {
                // Máy tính: mặc định xem dạng danh sách (nút thẻ đã ẩn trên máy tính)
                first = "list";
            }
            this.showView(first);
            if (act.res_model === ANALYTICS_REPORT_MODEL) {
                this.loadAnalyticsKpi();
            }
            if (child.xmlid === APPROVE_MENU_XMLID) {
                this.loadApproveSummary(false);
            } else if (child.xmlid === MY_LEAVE_MENU_XMLID || child.xmlid === HANDOVER_MENU_XMLID) {
                this.loadMyLeaves(false);
            } else if (child.xmlid === DAILY_MENU_XMLID || act.res_model === "hr.leave.daily.report") {
                this.loadDailyLeaves(false);
            }
            if (this.isMobileLeave) {
                this.loadTabCounts();
            }
        } catch (error) {
            this.notifyError(error);
        }
    }

    openClientAction(act, child, navId) {
        if (act.type !== "ir.actions.client" || act.target === "new" || act.tag === "time_off_custom_ui.shell") {
            return false;
        }
        const Comp = registry.category("actions").get(act.tag, null);
        if (!Comp || !(Comp.prototype instanceof Component)) {
            return false;
        }
        this.clientAct = {
            Comp,
            props: { action: act, actionId: act.id, updateActionState: () => {}, className: "o_lug_client_action" },
        };
        this.current = null;
        this.state.viewProps = null;
        this.state.viewType = "";
        this.state.menuXmlid = child.xmlid || "";
        this.state.title = act.display_name || act.name || child.label;
        this.state.activeNav = navId;
        this.state.clientNav = navId;
        this.state.clientKey = (this.state.clientKey || 0) + 1;
        return true;
    }

    get showClientAct() {
        return Boolean(this.clientAct) && this.state.clientNav === this.state.activeNav;
    }

    // ---- Chi tiết phân tích nghỉ phép: thẻ KPI phía trên bảng ----
    get showAnalyticsKpi() {
        return this.current?.act.res_model === ANALYTICS_REPORT_MODEL && !this.isForm;
    }

    async loadAnalyticsKpi() {
        this.state.anaKpi = null;
        try {
            this.state.anaKpi = await this.orm.call(ANALYTICS_REPORT_MODEL, "lug_kpi_summary", []);
        } catch {
            this.state.anaKpi = { failed: true };
        }
    }

    get anaKpiCards() {
        const k = this.state.anaKpi;
        if (!k || k.failed) {
            return [];
        }
        const fmt = (n) => Number(n || 0).toFixed(2);
        let sub = "";
        let subTone = "";
        if (k.change_pct !== null && k.change_pct !== undefined) {
            sub = `${k.change_pct > 0 ? "+" : ""}${k.change_pct}% vs tháng trước`;
            subTone = k.change_pct > 0 ? "up" : k.change_pct < 0 ? "down" : "";
        } else {
            sub = `Tháng này: ${fmt(k.this_month)} ngày`;
        }
        // Màu theo loại: không lương (O) đỏ, phép năm (P1) xanh, còn lại xám; hiện 3 loại nhiều nhất, xếp theo tên
        const toneOf = (name) => (/\(O\)|không lương/i.test(name) ? "red" : /\(P1\)/.test(name) ? "blue" : "gray");
        const cards = [{ key: "total", label: "Tổng số ngày nghỉ", value: fmt(k.total), sub, subTone, tone: "total" }];
        const top = (k.types || []).slice(0, 3).sort((a, b) => {
            const ra = toneOf(a.name) === "red" ? 1 : 0;
            const rb = toneOf(b.name) === "red" ? 1 : 0;
            return ra - rb || a.name.localeCompare(b.name);
        });
        top.forEach((t, i) => {
            cards.push({ key: `t${i}`, label: t.name, value: fmt(t.days), sub: `${t.pct}%`, subTone: "", tone: toneOf(t.name) });
        });
        return cards;
    }

    get isMobileLeave() {
        return Boolean(this.ui.isSmall && this.current?.act.res_model === "hr.leave");
    }

    get showTabs() {
        return this.isMobileLeave && this.state.viewType === "kanban" && this.state.tabIds;
    }

    get mobileTabs() {
        const ids = this.state.tabIds || {};
        return MOBILE_TABS.filter((t) => t.key === "all" || (ids[t.key] || []).length).map((t) => ({
            ...t,
            count: (ids[t.key] || []).length,
            active: t.key === this.state.tab,
        }));
    }

    async loadTabCounts() {
        try {
            this.state.tabIds = await this.orm.call("hr.leave", "lug_mobile_tab_counts", [this.current.domain], {
                context: this.current.context,
            });
        } catch {
            this.state.tabIds = null;
        }
    }

    onTab(key) {
        if (key !== this.state.tab) {
            this.state.tab = key;
            this.showView(this.state.viewType);
        }
    }

    get actViews() {
        let views = (this.current?.act.views || []).filter((v) => v[1] !== "search" && session.view_info?.[v[1]]);
        if (this.isMobileLeave && views.some((v) => ["list", "kanban"].includes(v[1]))) {
            // thẻ điện thoại thay cho kanban gốc (đặt ngay đầu)
            views = [[false, "kanban"], ...views.filter((v) => v[1] !== "kanban")];
        }
        if (!views.some((v) => v[1] === "form")) {
            views.push([false, "form"]);
        }
        return views;
    }

    /** Các kiểu xem để chuyển qua lại (không tính form). */
    get viewTypes() {
        return this.actViews.map((v) => v[1]).filter((t) => t !== "form");
    }

    get switchButtons() {
        if (this.state.viewType === "form") {
            return [];
        }
        // Máy tính: ẩn nút xem dạng thẻ (kanban) khi còn kiểu xem khác
        let types = this.viewTypes;
        if (!this.ui.isSmall && types.length > 1) {
            types = types.filter((t) => t !== "kanban");
        }
        return types.map((t) => ({
            type: t,
            icon: (VIEW_TYPES[t] || ["fa-eye"])[0],
            label: (VIEW_TYPES[t] || [t])[1],
            active: t === this.state.viewType,
        }));
    }

    get isForm() {
        return this.state.viewType === "form";
    }

    showView(type, resId = false) {
        const { act } = this.current;
        let { domain, context } = this.current;
        const views = this.actViews;
        // Danh sách trong khung: cột ký hiệu loại nghỉ + ngày tạo định dạng mới
        context = { ...context, lug_shell: true };
        // Phân quyền hạng mục Ngày nghỉ: không có quyền Tạo / Xóa thì ẩn nút tương ứng
        if (!this.permCan(this.state.menuXmlid, "create")) {
            context = { ...context, create: false };
        }
        if (!this.permCan(this.state.menuXmlid, "unlink")) {
            context = { ...context, delete: false };
        }
        // Quản lý > Ngày nghỉ: ẩn "Mới" + "Nhóm ngày nghỉ mới" (màn hình chỉ để duyệt)
        if (this.state.menuXmlid === APPROVE_MENU_XMLID) {
            context = { ...context, lug_hide_group_btn: true, lug_approve_view: true };
            // Bỏ bộ lọc mặc định "Chờ tôi" — mở ra thấy toàn bộ đơn
            delete context.search_default_waiting_for_me;
            delete context.search_default_waiting_for_me_manager;
            delete context.search_default_current_year;
            if (act.res_model === "hr.leave") {
                // Lọc theo tháng
                if (this.state.month) {
                    const [y, m] = this.state.month.split("-").map(Number);
                    const start = `${y}-${String(m).padStart(2, "0")}-01`;
                    const end = m === 12 ? `${y + 1}-01-01` : `${y}-${String(m + 1).padStart(2, "0")}-01`;
                    domain = [...domain, ["request_date_from", "<", end], ["request_date_to", ">=", start]];
                }
                // Lọc theo miền
                if (this.state.approveMien) {
                    domain = [...domain, ["employee_leave_mien", "=", this.state.approveMien]];
                }
                // Lọc theo cửa hàng / tìm nhân viên (đã giải quyết phía server)
                if (Array.isArray(this.state.approveMatchIds)) {
                    domain = [...domain, ["id", "in", this.state.approveMatchIds]];
                }
                // Lọc theo thẻ trạng thái
                if (this.state.approveStatus === "pending") {
                    domain = [...domain, ["state", "in", ["confirm", "validate1"]]];
                } else if (this.state.approveStatus === "validate") {
                    domain = [...domain, ["state", "=", "validate"]];
                } else if (this.state.approveStatus === "cancel") {
                    domain = [...domain, ["state", "in", ["refuse", "cancel"]]];
                }
            }
        }
        // Lịch nghỉ phép: luôn mở chế độ Tháng hiện tại cho mọi user + lọc tìm kiếm nếu có
        if (this.state.menuXmlid === CALENDAR_MENU_XMLID) {
            context = { ...context, lug_force_month: true };
            if (Array.isArray(this.state.calMatchIds)) {
                domain = [...domain, ["id", "in", this.state.calMatchIds]];
            }
        }
        // Theo dõi đơn nghỉ phép & Bàn giao công việc: dùng cột gọn (Bước duyệt badge + Thời gian nghỉ gộp) + bộ lọc riêng
        if ((this.state.menuXmlid === MY_LEAVE_MENU_XMLID || this.state.menuXmlid === HANDOVER_MENU_XMLID) && act.res_model === "hr.leave") {
            context = {
                ...context,
                lug_approve_view: true,
                ...(this.state.menuXmlid === HANDOVER_MENU_XMLID ? { lug_handover_view: true } : {}),
            };
            if (this.state.myPeriod && this.state.myPeriod.startsWith("year:")) {
                const y = Number(this.state.myPeriod.slice(5));
                domain = [...domain, ["request_date_from", "<", `${y + 1}-01-01`], ["request_date_to", ">=", `${y}-01-01`]];
            } else if (this.state.myPeriod && this.state.myPeriod.includes("-")) {
                const [y, m] = this.state.myPeriod.split("-").map(Number);
                const start = `${y}-${String(m).padStart(2, "0")}-01`;
                const end = m === 12 ? `${y + 1}-01-01` : `${y}-${String(m + 1).padStart(2, "0")}-01`;
                domain = [...domain, ["request_date_from", "<", end], ["request_date_to", ">=", start]];
            }
            if (Array.isArray(this.state.myMatchIds)) {
                domain = [...domain, ["id", "in", this.state.myMatchIds]];
            }
            if (this.state.myStatus === "pending") {
                domain = [...domain, ["state", "in", ["confirm", "validate1"]]];
            } else if (this.state.myStatus === "validate") {
                domain = [...domain, ["state", "=", "validate"]];
            } else if (this.state.myStatus === "cancel") {
                domain = [...domain, ["state", "in", ["refuse", "cancel"]]];
            }
        }
        // Ngày nghỉ theo ngày: dùng bộ lọc Ngày (mặc định Hôm nay) / Miền / Tìm kiếm / Trạng thái riêng
        if (act.res_model === "hr.leave.daily.report") {
            delete context.search_default_today;
            if (this.state.dailyDate) {
                domain = [...domain, ["request_date_from", "<=", this.state.dailyDate], ["request_date_to", ">=", this.state.dailyDate]];
            }
            if (this.state.dailyMien) {
                domain = [...domain, ["employee_leave_mien", "=", this.state.dailyMien]];
            }
            if (Array.isArray(this.state.dailyMatchIds)) {
                domain = [...domain, ["id", "in", this.state.dailyMatchIds]];
            }
            if (this.state.dailyStatus === "pending") {
                domain = [...domain, ["state", "in", ["confirm", "validate1"]]];
            } else if (this.state.dailyStatus === "validate") {
                domain = [...domain, ["state", "=", "validate"]];
            } else if (this.state.dailyStatus === "cancel") {
                domain = [...domain, ["state", "in", ["refuse", "cancel"]]];
            }
        }
        // Quản lý > Ngày nghỉ: đơn chờ duyệt lên đầu, sau đó theo ngày bắt đầu mới nhất
        const orderBy =
            this.state.menuXmlid === APPROVE_MENU_XMLID && act.res_model === "hr.leave"
                ? [{ name: "lug_pending_rank", asc: true }, { name: "date_from", asc: false }]
                : undefined;
        if (this.isMobileLeave && type === "kanban") {
            context = { ...context, kanban_view_ref: LEAVE_KANBAN_MOBILE_XMLID };
            const ids = this.state.tabIds?.[this.state.tab];
            if (this.state.tab !== "all" && ids) {
                domain = [...domain, ["id", "in", ids]];
            }
        }
        const searchId = Array.isArray(act.search_view_id) ? act.search_view_id[0] : act.search_view_id || false;
        const typed = views.find((v) => v[1] === type);
        const props = {
            resModel: act.res_model,
            type,
            views: [...views, [searchId, "search"]],
            domain,
            context,
            ...(orderBy ? { orderBy } : {}),
            // Ẩn bảng lọc bên trái của Odoo (Trạng thái / Phòng ban / Miền) — trùng với menu trái của khung
            display: { controlPanel: {}, searchPanel: false },
            loadActionMenus: true,
            loadIrFilters: true,
            selectRecord: (id) => this.openForm(id),
            createRecord: () => this.openForm(false),
        };
        if (typed && typed[0]) {
            props.viewId = typed[0];
        }
        if (searchId) {
            props.searchViewId = searchId;
        }
        if (type === "form") {
            props.resId = resId || false;
        }
        const ctxGroupBy = context.group_by;
        if (type === "list" && ctxGroupBy && ctxGroupBy.length) {
            props.groupBy = Array.isArray(ctxGroupBy) ? ctxGroupBy : [ctxGroupBy];
        }
        this.state.viewType = type;
        this.state.viewKey += 1;
        this.state.viewProps = props;
        if (this.showFlowTabs && act.res_model === "hr.leave") {
            this._flowDomain = domain;
            if (this.state.approveTab === "flow") {
                this.loadFlowBoard();
            }
        } else {
            this.state.flowStrip = [];
            this.state.flowBoard = [];
        }
    }

    // ---- Banner & công cụ "Lịch nghỉ phép" ----
    get showCalendarUI() {
        return this.state.menuXmlid === CALENDAR_MENU_XMLID && !this.isForm;
    }

    get calDefaultMonthLabel() {
        const d = new Date();
        return `Tháng ${d.getMonth() + 1}/${d.getFullYear()}`;
    }

    _syncCalHeaderLabel() {
        setTimeout(() => {
            const h5 = document.querySelector(".o_lug_calendar_body .o_calendar_header h5");
            const txt = (h5?.textContent || "").trim();
            if (txt) {
                // "Tháng 12 2026" -> "Tháng 12/2026"
                this.state.calHeaderLabel = txt.replace(/^Tháng\s+(\d+)\s+(\d{4})$/i, "Tháng $1/$2");
            }
        }, 80);
    }

    onCalStep(dir) {
        const sel = dir === "prev" ? ".o_calendar_button_prev" : ".o_calendar_button_next";
        document.querySelector(`.o_lug_calendar_body ${sel}`)?.click();
        this._syncCalHeaderLabel();
    }

    onCalToday() {
        document.querySelector(".o_lug_calendar_body .o_calendar_button_today")?.click();
        this._syncCalHeaderLabel();
    }

    onCalCreate() {
        this.openForm(false);
    }

    onCalToggleFilter() {
        document.querySelector(".o_lug_calendar_body .o_sidebar_toggler .btn")?.click();
    }

    onCalSearchToggle() {
        this.state.calSearchOpen = !this.state.calSearchOpen;
        if (this.state.calSearchOpen) {
            setTimeout(() => document.querySelector(".o_lug_cal_search_input")?.focus(), 40);
        }
    }

    onCalSearchBlur() {
        if (!(this.state.calSearch || "").trim()) {
            this.state.calSearchOpen = false;
        }
    }

    onCalSearchInput(ev) {
        this.state.calSearch = ev.target.value || "";
        clearTimeout(this._calSearchTimer);
        this._calSearchTimer = setTimeout(async () => {
            const q = this.state.calSearch.trim();
            if (!q) {
                this.state.calMatchIds = null;
                this.showView(this.state.viewType);
                return;
            }
            try {
                const res = await this.orm.call("hr.leave", "lug_approve_filter_summary", [this.current.domain], {
                    month: false,
                    mien: false,
                    store_query: "",
                    emp_query: q,
                });
                this.state.calMatchIds = Array.isArray(res.ids) ? res.ids : [];
            } catch {
                this.state.calMatchIds = null;
            }
            this.showView(this.state.viewType);
        }, 250);
    }

    async onCalExportExcel() {
        if (!this.current || this.state.exporting) {
            return;
        }
        this.state.exporting = true;
        try {
            const res = await this.orm.call("hr.leave", "lug_export_approve_xlsx", [this.current.domain], {
                month: false,
                mien: false,
                store_query: "",
                emp_query: this.state.calSearch || "",
                status_tab: "all",
            });
            const bin = atob(res.content_b64 || "");
            const bytes = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) {
                bytes[i] = bin.charCodeAt(i);
            }
            const blob = new Blob([bytes], {
                type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = res.filename || "lich_nghi_phep.xlsx";
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
        } catch (error) {
            this.notifyError(error);
        } finally {
            this.state.exporting = false;
        }
    }

    // ---- Banner & bộ lọc "Theo dõi đơn nghỉ phép" & "Bàn giao công việc" ----
    get showMyLeaveUI() {
        return (this.state.menuXmlid === MY_LEAVE_MENU_XMLID || this.state.menuXmlid === HANDOVER_MENU_XMLID) && !this.isForm;
    }

    get isHandoverMenu() {
        return this.state.menuXmlid === HANDOVER_MENU_XMLID;
    }

    get myHeroIcon() {
        return this.isHandoverMenu ? "fa-exchange" : "fa-calendar-check-o";
    }

    get myHeroTitle() {
        const prefix = this.isHandoverMenu ? "BÀN GIAO CÔNG VIỆC" : "THEO DÕI ĐƠN NGHỈ PHÉP";
        const p = this.state.myPeriod || "";
        if (p.startsWith("year:")) {
            return `${prefix} • NĂM ${p.slice(5)}`;
        }
        if (p.includes("-")) {
            const [y, m] = p.split("-");
            return `${prefix} • THÁNG ${Number(m)}/${y}`;
        }
        return `${prefix} • TẤT CẢ`;
    }

    get myHeroSub() {
        return this.isHandoverMenu
            ? "Danh sách đơn nghỉ phép cần xác nhận bàn giao công việc và theo dõi tiến độ xử lý"
            : "Tra cứu danh sách đơn đã gửi, tiến độ duyệt qua từng cấp (Bàn giao → ASM → Sale Admin) và trạng thái xử lý";
    }

    get myPeriodOptions() {
        const y = new Date().getFullYear();
        const opts = [{ value: `year:${y}`, label: `Năm ${y}` }];
        for (let m = 12; m >= 1; m--) {
            opts.push({ value: `${y}-${String(m).padStart(2, "0")}`, label: `Tháng ${m}/${y}` });
        }
        opts.push({ value: "", label: "Tất cả" });
        return opts;
    }

    get myStatusPills() {
        const c = this.state.myCounts || {};
        return [
            { key: "all", label: "Tất cả", count: c.all || 0, active: this.state.myStatus === "all" },
            { key: "pending", label: "Chờ duyệt", count: c.pending || 0, active: this.state.myStatus === "pending" },
            { key: "validate", label: "Đã duyệt", count: c.validate || 0, active: this.state.myStatus === "validate" },
            { key: "cancel", label: "Đã hủy", count: c.cancel || 0, active: this.state.myStatus === "cancel" },
        ];
    }

    _recomputeMyFilters(refreshView = false) {
        const typeFilter = this.state.myType || "";
        const q = (this.state.myQuery || "").trim().toLowerCase();
        const filtered = (this._myRows || []).filter((r) => {
            if (typeFilter && (r.lug_type_code || "") !== typeFilter) {
                return false;
            }
            if (q) {
                const hay = `${r.leave_reason_display || ""} ${r.handover_recipient_display || ""} ${r.handover_work_content_display || ""} ${r.lug_type_code || ""}`.toLowerCase();
                if (!hay.includes(q)) {
                    return false;
                }
            }
            return true;
        });
        this.state.myCounts = {
            all: filtered.length,
            pending: filtered.filter((r) => ["confirm", "validate1"].includes(r.state)).length,
            validate: filtered.filter((r) => r.state === "validate").length,
            cancel: filtered.filter((r) => ["refuse", "cancel"].includes(r.state)).length,
        };
        this.state.myMatchIds = typeFilter || q ? filtered.map((r) => r.id) : null;
        if (refreshView && this.state.viewType && this.state.viewType !== "form") {
            this.showView(this.state.viewType);
        }
    }

    async loadMyLeaves(refreshView = false) {
        if (!this.current || (this.state.menuXmlid !== MY_LEAVE_MENU_XMLID && this.state.menuXmlid !== HANDOVER_MENU_XMLID)) {
            return;
        }
        let dom = [...(this.current.domain || [])];
        const p = this.state.myPeriod || "";
        if (p.startsWith("year:")) {
            const y = Number(p.slice(5));
            dom = [...dom, ["request_date_from", "<", `${y + 1}-01-01`], ["request_date_to", ">=", `${y}-01-01`]];
        } else if (p.includes("-")) {
            const [y, m] = p.split("-").map(Number);
            const start = `${y}-${String(m).padStart(2, "0")}-01`;
            const end = m === 12 ? `${y + 1}-01-01` : `${y}-${String(m + 1).padStart(2, "0")}-01`;
            dom = [...dom, ["request_date_from", "<", end], ["request_date_to", ">=", start]];
        }
        try {
            const rows = await this.orm.searchRead("hr.leave", dom, [
                "id",
                "state",
                "lug_type_code",
                "leave_reason_display",
                "handover_recipient_display",
                "handover_work_content_display",
            ]);
            this._myRows = rows || [];
            this.state.myTypes = [...new Set(this._myRows.map((r) => r.lug_type_code).filter(Boolean))].sort();
        } catch {
            this._myRows = [];
            this.state.myTypes = [];
        }
        this._recomputeMyFilters(refreshView);
    }

    onMyStatus(key) {
        if (key !== this.state.myStatus) {
            this.state.myStatus = key;
            this.showView(this.state.viewType);
        }
    }

    onMyPeriodChange(ev) {
        this.state.myPeriod = ev.target.value || "";
        this.loadMyLeaves(true);
    }

    onMyTypeChange(ev) {
        this.state.myType = ev.target.value || "";
        this._recomputeMyFilters(true);
    }

    onMyQueryInput(ev) {
        this.state.myQuery = ev.target.value || "";
        clearTimeout(this._myQueryTimer);
        this._myQueryTimer = setTimeout(() => this._recomputeMyFilters(true), 200);
    }

    // ---- Banner & bộ lọc "Ngày nghỉ theo ngày" ----
    get showDailyUI() {
        return (this.state.menuXmlid === DAILY_MENU_XMLID || this.current?.act.res_model === "hr.leave.daily.report") && !this.isForm;
    }

    get isDailyToday() {
        return this.state.dailyDate === currentDate();
    }

    get dailyHeroTitle() {
        if (!this.state.dailyDate) {
            return "NGÀY NGHỈ THEO NGÀY • TẤT CẢ CÁC NGÀY";
        }
        const [y, m, d] = this.state.dailyDate.split("-");
        const tag = this.isDailyToday ? "HÔM NAY " : "";
        return `NGÀY NGHỈ THEO NGÀY • ${tag}${d}/${m}/${y}`;
    }

    get dailyStatusPills() {
        const c = this.state.dailyCounts || {};
        return [
            { key: "all", label: "Tất cả", count: c.all || 0, active: this.state.dailyStatus === "all" },
            { key: "pending", label: "Chờ duyệt", count: c.pending || 0, active: this.state.dailyStatus === "pending" },
            { key: "validate", label: "Đã duyệt", count: c.validate || 0, active: this.state.dailyStatus === "validate" },
            { key: "cancel", label: "Đã hủy", count: c.cancel || 0, active: this.state.dailyStatus === "cancel" },
        ];
    }

    _recomputeDailyFilters(refreshView = false) {
        const q = (this.state.dailyQuery || "").trim().toLowerCase();
        const filtered = (this._dailyRows || []).filter((r) => {
            if (!q) {
                return true;
            }
            const hay = `${r.employee_name || ""} ${r.employee_id_hrm || ""} ${r.employee_ma_bo_phan || ""} ${r.job_title_display || ""}`.toLowerCase();
            return hay.includes(q);
        });
        this.state.dailyCounts = {
            all: filtered.length,
            pending: filtered.filter((r) => ["confirm", "validate1"].includes(r.state)).length,
            validate: filtered.filter((r) => r.state === "validate").length,
            cancel: filtered.filter((r) => ["refuse", "cancel"].includes(r.state)).length,
        };
        this.state.dailyMatchIds = q ? filtered.map((r) => r.id) : null;
        if (refreshView && this.state.viewType && this.state.viewType !== "form") {
            this.showView(this.state.viewType);
        }
    }

    async loadDailyLeaves(refreshView = false) {
        if (!this.current || (this.state.menuXmlid !== DAILY_MENU_XMLID && this.current.act.res_model !== "hr.leave.daily.report")) {
            return;
        }
        let dom = [...(this.current.domain || [])];
        if (this.state.dailyDate) {
            dom = [...dom, ["request_date_from", "<=", this.state.dailyDate], ["request_date_to", ">=", this.state.dailyDate]];
        }
        if (this.state.dailyMien) {
            dom = [...dom, ["employee_leave_mien", "=", this.state.dailyMien]];
        }
        try {
            this._dailyRows = (await this.orm.searchRead("hr.leave.daily.report", dom, [
                "id",
                "state",
                "employee_name",
                "employee_id_hrm",
                "employee_ma_bo_phan",
                "job_title_display",
            ])) || [];
        } catch {
            this._dailyRows = [];
        }
        this._recomputeDailyFilters(refreshView);
    }

    onDailyStatus(key) {
        if (key !== this.state.dailyStatus) {
            this.state.dailyStatus = key;
            this.showView(this.state.viewType);
        }
    }

    onDailyToday() {
        this.state.dailyDate = currentDate();
        this.loadDailyLeaves(true);
    }

    onDailyDateChange(ev) {
        this.state.dailyDate = ev.target.value || "";
        this.loadDailyLeaves(true);
    }

    onDailyMienChange(ev) {
        this.state.dailyMien = ev.target.value || "";
        this.loadDailyLeaves(true);
    }

    onDailyQueryInput(ev) {
        this.state.dailyQuery = ev.target.value || "";
        clearTimeout(this._dailyQueryTimer);
        this._dailyQueryTimer = setTimeout(() => this._recomputeDailyFilters(true), 200);
    }

    // ---- Banner & bộ lọc "Tất cả đơn nghỉ phép" ----
    /** Tab "Danh sách" / "Sơ đồ quy trình duyệt phép": Tất cả đơn nghỉ phép + Theo dõi đơn nghỉ phép + Bàn giao công việc */
    get showFlowTabs() {
        return this.showApproveUI || this.showMyLeaveUI;
    }

    get showApproveUI() {
        return this.state.menuXmlid === APPROVE_MENU_XMLID && !this.isForm;
    }

    get approveHeroTitle() {
        if (!this.state.month) {
            return "TẤT CẢ ĐƠN NGHỈ PHÉP • TẤT CẢ CÁC THÁNG";
        }
        const [y, m] = this.state.month.split("-");
        return `TẤT CẢ ĐƠN NGHỈ PHÉP • THÁNG ${Number(m)}/${y}`;
    }

    get approveStatusPills() {
        const c = this.state.approveCounts || {};
        return [
            { key: "all", label: "Tất cả", count: c.all || 0, active: this.state.approveStatus === "all" },
            { key: "pending", label: "Chờ duyệt", count: c.pending || 0, active: this.state.approveStatus === "pending" },
            { key: "validate", label: "Đã duyệt", count: c.validate || 0, active: this.state.approveStatus === "validate" },
            { key: "cancel", label: "Đã hủy", count: c.cancel || 0, active: this.state.approveStatus === "cancel" },
        ];
    }

    get approveMonthOptions() {
        const nowYear = new Date().getFullYear();
        const activeYear = this.state.month ? Number(this.state.month.split("-")[0]) : nowYear;
        const opts = [];
        for (let m = 12; m >= 1; m--) {
            opts.push({
                value: `${activeYear}-${String(m).padStart(2, "0")}`,
                label: `Tháng ${m}`,
            });
        }
        opts.push({ value: "", label: "Tất cả tháng" });
        return opts;
    }

    // ---- Sơ đồ duyệt phía trên bảng (đơn đang chờ duyệt, bấm ‹ › để xem đơn khác) ----
    async loadFlowStrip(domain) {
        try {
            const rows = await this.orm.call("hr.leave", "lug_flow_strip", [domain || []]);
            this.state.flowStrip = rows || [];
        } catch {
            this.state.flowStrip = [];
        }
        if (this.state.flowIdx >= this.state.flowStrip.length) {
            this.state.flowIdx = 0;
        }
    }

    get flowCurrent() {
        return this.state.flowStrip[this.state.flowIdx] || null;
    }

    get flowHtml() {
        return markup(this.flowCurrent ? this.flowCurrent.html : "");
    }

    // ---- Phân quyền hạng mục Ngày nghỉ (giống Checklist Audit) ----
    async loadPermRights() {
        try {
            const res = await this.orm.call("lug.leave.perm.rule", "get_my_rights", []);
            this.state.permRights = res.rights || null;
            this.state.permCanManage = Boolean(res.can_manage);
        } catch {
            this.state.permRights = null;
            this.state.permCanManage = false;
        }
        // NT / CHT: Tất cả đơn nghỉ phép chỉ hiện đơn của NT, CHT, Nhân viên CH
        try {
            this.storeScopeDomain = await this.orm.call("hr.leave", "lug_store_scope_domain", []);
        } catch {
            this.storeScopeDomain = [];
        }
    }

    /** true nếu user được phép thao tác op ở hạng mục key (không cấu hình = được phép). */
    permCan(key, op) {
        const rights = this.state.permRights;
        if (!rights || !key || !(key in rights)) {
            return true;
        }
        return Boolean(rights[key] && rights[key][op]);
    }

    get canCreateHere() {
        return this.permCan(this.state.menuXmlid, "create");
    }

    get canExportHere() {
        return this.permCan(this.state.menuXmlid, "export");
    }

    get showPermPage() {
        return this.state.activeNav === "lug_perm";
    }

    async openPermPage() {
        this.state.activeNav = "lug_perm";
        this.state.menuXmlid = "";
        this.state.title = "Phân quyền";
        this.state.permEdit = null;
        try {
            this.state.perm = await this.orm.call("lug.leave.perm.rule", "get_rules", []);
        } catch (e) {
            this.state.perm = null;
            this.notification.add(e?.data?.message || "Không tải được phân quyền.", { type: "danger" });
        }
    }

    get permList() {
        const q = (this.state.permQ || "").trim().toLowerCase();
        const rules = this.state.perm ? this.state.perm.rules : [];
        if (!q) {
            return rules;
        }
        return rules.filter(
            (r) => (r.group || "").toLowerCase().includes(q) || r.users.some((u) => u.name.toLowerCase().includes(q))
        );
    }

    get permOps() {
        return this.state.perm ? this.state.perm.ops : [];
    }

    _permBlank() {
        const perms = {};
        for (const f of this.state.perm.folders) {
            for (const m of f.menus) {
                perms[m.key] = { read: false, create: false, write: false, unlink: false, export: false };
            }
        }
        return perms;
    }

    onPermOpen(rule) {
        const blank = this._permBlank();
        if (rule) {
            const perms = {};
            for (const k of Object.keys(blank)) {
                perms[k] = { ...blank[k], ...(rule.perms[k] || {}) };
            }
            this.state.permEdit = {
                id: rule.id,
                group: rule.group,
                users: [...(rule.manual_users || rule.users)],
                lugGroups: [...(rule.lug_groups || [])],
                perms,
            };
        } else {
            this.state.permEdit = { id: 0, group: "", users: [], lugGroups: [], perms: blank };
        }
    }

    onPermClose() {
        this.state.permEdit = null;
    }

    onPermKeydown(ev) {
        if (ev.key === "Escape") {
            ev.preventDefault();
            this.onPermClose();
        }
    }

    onFlowCardKeydown(ev, id) {
        if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            this.openForm(id);
        }
    }

    onPermUserAdd(ev) {
        const name = ev.target.value;
        const u = this.state.perm.users.find((x) => x.name === name);
        if (u && !this.state.permEdit.users.some((x) => x.id === u.id)) {
            this.state.permEdit.users.push(u);
        }
        ev.target.value = "";
    }

    onPermLugGroup(ev) {
        const g = this.state.perm.groups.find((x) => x.name === ev.target.value);
        const ed = this.state.permEdit;
        if (g && !ed.lugGroups.some((x) => x.id === g.id)) {
            // Liên kết cả nhóm: user mới thêm vào nhóm sau này cũng tự có quyền
            ed.lugGroups.push(g);
            const ids = new Set(g.users.map((u) => u.id));
            ed.users = ed.users.filter((u) => !ids.has(u.id));
        }
        ev.target.value = "";
    }

    onPermLugGroupRemove(g) {
        this.state.permEdit.lugGroups = this.state.permEdit.lugGroups.filter((x) => x.id !== g.id);
    }

    /** User hiệu lực của nhóm đang sửa (chọn tay + thành viên các nhóm liên kết). */
    get permEditUsers() {
        const ed = this.state.permEdit;
        const map = new Map();
        for (const u of ed.users) {
            map.set(u.id, u);
        }
        for (const g of ed.lugGroups || []) {
            for (const u of g.users) {
                map.set(u.id, u);
            }
        }
        return [...map.values()];
    }

    onPermUserRemove(u) {
        this.state.permEdit.users = this.state.permEdit.users.filter((x) => x.id !== u.id);
    }

    onPermToggle(key, op, ev) {
        const on = ev.target.checked;
        const p = this.state.permEdit.perms[key];
        if (op === "all") {
            for (const o of this.permOps) {
                p[o[0]] = on;
            }
        } else {
            p[op] = on;
            if (on && op !== "read") {
                p.read = true; // có thao tác thì phải thấy mục
            }
        }
    }

    onPermColumn(op, ev) {
        for (const f of this.state.perm.folders) {
            for (const m of f.menus) {
                this.onPermToggle(m.key, op, ev);
            }
        }
    }

    onPermFolder(folder, op, ev) {
        for (const m of folder.menus) {
            this.onPermToggle(m.key, op, ev);
        }
    }

    folderChecked(folder, op) {
        return folder.menus.length > 0 && folder.menus.every((m) => this.state.permEdit.perms[m.key][op]);
    }

    permAll(key) {
        const p = this.state.permEdit.perms[key];
        return this.permOps.every((o) => p[o[0]]);
    }

    togglePermFolder(id) {
        this.state.permClosed[id] = !this.state.permClosed[id];
    }

    /** User trong nhóm đang sửa mà đang thuộc nhóm khác (sẽ được chuyển sang nhóm này khi lưu). */
    get permOverlaps() {
        const ed = this.state.permEdit;
        if (!ed || !this.state.perm) {
            return [];
        }
        const ids = new Set(ed.users.map((u) => u.id));
        const out = [];
        // chỉ cảnh báo user chọn tay; user theo nhóm liên kết vẫn giữ ở cả hai nhóm
        for (const r of this.state.perm.rules) {
            if (r.id === ed.id) {
                continue;
            }
            const users = (r.manual_users || r.users).filter((u) => ids.has(u.id));
            if (users.length) {
                out.push({ id: r.id, label: r.group || "(Chưa đặt tên)", names: users.map((u) => u.name).join(", ") });
            }
        }
        return out;
    }

    onPermReset() {
        this.state.permEdit.perms = this._permBlank();
    }

    async _permSaveAll(rules) {
        this.state.permSaving = true;
        try {
            await this.orm.call("lug.leave.perm.rule", "save_rules", [rules]);
            this.notification.add("Đã lưu phân quyền.", { type: "success" });
            this.state.permEdit = null;
            await this.openPermPage();
        } catch (e) {
            this.notification.add(e?.data?.message || "Lưu phân quyền thất bại.", { type: "danger" });
        }
        this.state.permSaving = false;
    }

    _permPayload(r) {
        const isEdit = "lugGroups" in r;
        const manual = isEdit ? r.users : r.manual_users || r.users;
        const groups = isEdit ? r.lugGroups : r.lug_groups;
        return {
            id: r.id || 0,
            group: r.group || "",
            user_ids: manual.map((u) => u.id),
            lug_group_ids: (groups || []).map((g) => g.id),
            perms: r.perms,
        };
    }

    async onPermSave() {
        const ed = this.state.permEdit;
        if (!(ed.group || "").trim()) {
            this.notification.add("Vui lòng nhập tên nhóm quyền.", { type: "warning" });
            return;
        }
        const others = this.state.perm.rules.filter((r) => r.id !== ed.id).map((r) => this._permPayload(r));
        // nhóm đang sửa gửi cuối cùng → user trùng được chuyển sang nhóm này
        await this._permSaveAll([...others, this._permPayload(ed)]);
    }

    async onPermDelete() {
        const ed = this.state.permEdit;
        const others = this.state.perm.rules.filter((r) => r.id !== ed.id).map((r) => this._permPayload(r));
        await this._permSaveAll(others);
    }

    // ---- Tổng quan: biểu đồ tròn số ngày nghỉ theo miền ----
    get showRegionOverview() {
        return this.state.activeNav === "overview" && !this.isForm;
    }

    get ovMonthOptions() {
        const d = new Date();
        const opts = [];
        for (let i = -12; i <= 3; i++) {
            const t = new Date(d.getFullYear(), d.getMonth() + i, 1);
            const y = t.getFullYear();
            const m = String(t.getMonth() + 1).padStart(2, "0");
            opts.push({ value: `${y}-${m}`, label: `Tháng ${m}/${y}` });
        }
        return opts.reverse();
    }

    onOvMonthChange(ev) {
        this.state.ovMonth = ev.target.value;
        this.loadRegionOverview();
    }

    async loadRegionOverview() {
        this.state.ovLoading = true;
        try {
            const res = await this.orm.call("hr.leave", "lug_overview_region", [this.state.ovMonth || currentMonth()]);
            this.state.ovData = this._buildOverview(res);
        } catch {
            this.state.ovData = null;
        }
        this.state.ovLoading = false;
    }

    _buildOverview(res) {
        const fmt = (v) => (Number.isInteger(v) ? String(v) : v.toFixed(1));
        // Màu theo loại phép: loại nhiều ngày nhất (toàn công ty) lấy màu đầu tiên
        const totals = {};
        for (const r of res.regions) {
            for (const it of r.items) {
                totals[it.code] = (totals[it.code] || 0) + it.days;
            }
        }
        const colorOf = {};
        Object.keys(totals)
            .sort((a, b) => totals[b] - totals[a])
            .forEach((code, i) => (colorOf[code] = OV_COLORS[i % OV_COLORS.length]));
        const cx = 150, cy = 125, R = 72, LR = 112;
        const C = 2 * Math.PI * R;
        const regions = res.regions.map((r) => {
            let acc = 0;
            const segs = r.items.map((it) => {
                const frac = r.total ? it.days / r.total : 0;
                const len = frac * C;
                const mid = ((acc + len / 2) / C) * 2 * Math.PI - Math.PI / 2;
                const cos = Math.cos(mid), sin = Math.sin(mid);
                const seg = {
                    code: it.code,
                    name: it.name,
                    days: fmt(it.days),
                    pct: Math.round(frac * 100),
                    color: colorOf[it.code],
                    dash: `${len} ${C - len}`,
                    offset: -acc,
                    px: cx + R * cos,
                    py: cy + R * sin + 4,
                    showPct: frac >= 0.06,
                    lx1: cx + (R + 17) * cos,
                    ly1: cy + (R + 17) * sin,
                    lx2: cx + (LR - 8) * cos,
                    ly2: cy + (LR - 8) * sin,
                    tx: cx + LR * cos,
                    ty: cy + LR * sin,
                    anchor: cos > 0.25 ? "start" : cos < -0.25 ? "end" : "middle",
                };
                acc += len;
                return seg;
            });
            return { key: r.key, label: r.label, total: fmt(r.total), segs };
        });
        return { label: res.month_label, total: fmt(res.total), regions, cx, cy, R };
    }

    // ---- Tab "Danh sách" / "Sơ đồ quy trình duyệt" ----
    setApproveTab(tab) {
        this.state.approveTab = tab;
        if (tab === "flow") {
            this.loadFlowBoard();
        }
    }

    async loadFlowBoard() {
        this.state.flowBoardLoading = true;
        try {
            const rows = await this.orm.call("hr.leave", "lug_flow_strip", [this._flowDomain || []], {
                limit: 200,
                pending_only: false,
            });
            // Đơn đã hoàn tất (đã duyệt) thì không hiện trên sơ đồ
            this.state.flowBoard = (rows || []).filter((r) => r.state !== "validate").map((r) => ({ ...r, htmlMarkup: markup(r.html || "") }));
        } catch {
            this.state.flowBoard = [];
        }
        this.state.flowBoardLoading = false;
    }

    shiftFlow(delta) {
        const n = this.state.flowStrip.length;
        if (n) {
            this.state.flowIdx = (this.state.flowIdx + delta + n) % n;
        }
    }

    async loadApproveSummary(refreshView = false) {
        if (!this.current || this.state.menuXmlid !== APPROVE_MENU_XMLID) {
            return;
        }
        try {
            const res = await this.orm.call("hr.leave", "lug_approve_filter_summary", [this.current.domain], {
                month: this.state.month || false,
                mien: this.state.approveMien || false,
                store_query: this.state.approveStore || "",
                emp_query: this.state.approveEmp || "",
            });
            this.state.approveCounts = res.counts || { all: 0, pending: 0, validate: 0, cancel: 0 };
            this.state.approveStores = res.stores || [];
            this.state.approveMatchIds = Array.isArray(res.ids) ? res.ids : null;
        } catch {
            this.state.approveMatchIds = null;
        }
        if (refreshView && this.state.viewType && this.state.viewType !== "form") {
            this.showView(this.state.viewType);
        }
    }

    onApproveStatus(key) {
        if (key !== this.state.approveStatus) {
            this.state.approveStatus = key;
            this.showView(this.state.viewType);
        }
    }

    onApproveMonthChange(ev) {
        this.state.month = ev.target.value || "";
        this.loadApproveSummary(true);
        this.loadBadges();
    }

    onApproveMienChange(ev) {
        this.state.approveMien = ev.target.value || "";
        this.loadApproveSummary(true);
    }

    _scheduleApproveTextFilter() {
        clearTimeout(this._filterTimer);
        this._filterTimer = setTimeout(() => this.loadApproveSummary(true), 250);
    }

    onApproveStoreInput(ev) {
        this.state.approveStore = ev.target.value || "";
        this._scheduleApproveTextFilter();
    }

    onApproveEmpInput(ev) {
        this.state.approveEmp = ev.target.value || "";
        this._scheduleApproveTextFilter();
    }

    async onExportExcel() {
        if (!this.current || this.state.exporting) {
            return;
        }
        this.state.exporting = true;
        try {
            const res = await this.orm.call("hr.leave", "lug_export_approve_xlsx", [this.current.domain], {
                month: this.state.month || false,
                mien: this.state.approveMien || false,
                store_query: this.state.approveStore || "",
                emp_query: this.state.approveEmp || "",
                status_tab: this.state.approveStatus || "all",
            });
            const bin = atob(res.content_b64 || "");
            const bytes = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) {
                bytes[i] = bin.charCodeAt(i);
            }
            const blob = new Blob([bytes], {
                type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = res.filename || "tat_ca_don_nghi_phep.xlsx";
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
        } catch (error) {
            this.notifyError(error);
        } finally {
            this.state.exporting = false;
        }
    }

    /** Bấm mở / tạo dòng: bật popup form thay vì chuyển trang. */
    async openForm(id) {
        const { act, context } = this.current;
        const formView = this.actViews.find((v) => v[1] === "form");
        // Đơn nghỉ phép: dùng form bố cục mới (cùng nút duyệt / quy tắc của form gốc)
        const isLeave = act.res_model === "hr.leave";
        // Không phải người tạo đơn -> popup chỉ đọc (vẫn bấm được Duyệt / Từ chối / Bàn giao)
        let readonly = false;
        if (!id && !this.permCan(this.state.menuXmlid, "create")) {
            this.notification.add("Bạn không có quyền tạo đơn ở mục này.", { type: "warning" });
            return;
        }
        if (id && !this.permCan(this.state.menuXmlid, "write")) {
            readonly = true; // vẫn bấm được Duyệt / Từ chối / Bàn giao
        } else if (isLeave && id) {
            try {
                readonly = !(await this.orm.call("hr.leave", "lug_can_edit_content", [[id]]));
            } catch {
                readonly = false;
            }
        }
        this.dialog.add(FormViewDialog, {
            readonly,
            resModel: act.res_model,
            resId: id || false,
            context: isLeave
                ? { ...context, form_view_ref: LEAVE_FORM_XMLID, lug_shell_dialog: true }
                : { ...context, lug_shell_dialog: true },
            viewId: isLeave ? false : (formView && formView[0]) || false,
            title: isLeave ? "Đơn xin nghỉ phép" : this.state.title,
            canExpand: false,
            size: "xl",
            onRecordSaved: () => this.reloadView(),
        }, {
            // Đóng popup (vd sau Chấp nhận / Từ chối bàn giao) → nạp lại danh sách + badge
            onClose: () => this.reloadView(),
        });
    }

    /** Lưu trong popup xong thì nạp lại màn hình đang xem. */
    reloadView() {
        if (this.current && this.state.viewType && this.state.viewType !== "form") {
            if (this.state.menuXmlid === APPROVE_MENU_XMLID) {
                this.loadApproveSummary(true);
            } else if (this.state.menuXmlid === MY_LEAVE_MENU_XMLID || this.state.menuXmlid === HANDOVER_MENU_XMLID) {
                this.loadMyLeaves(true);
            } else if (this.state.menuXmlid === DAILY_MENU_XMLID || this.current.act.res_model === "hr.leave.daily.report") {
                this.loadDailyLeaves(true);
            } else {
                this.showView(this.state.viewType);
            }
            if (this.isMobileLeave) {
                this.loadTabCounts();
            }
        }
        this.loadBadges();
    }

    onSwitch(type) {
        if (type !== this.state.viewType) {
            this.showView(type);
        }
    }

    onBack() {
        this.showView(this.state.prevType || this.viewTypes[0] || "list");
        this.state.prevType = "";
    }

    evalValue(value, fallback) {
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
        const message = error?.data?.message || error?.message || "Không mở được màn hình này.";
        this.notification.add(message, { type: "danger" });
    }
}

registry.category("actions").add("time_off_custom_ui.shell", LugTimeOffShell);

/** id các action (act_window) gắn với menu của app Ngày nghỉ. */
function timeOffActionIds(menu) {
    const app = menu.getApps().find((a) => a.xmlid === ROOT_XMLID);
    if (!app) {
        return new Set();
    }
    return new Set(leavesOf(menu.getMenuAsTree(app.id)).map((n) => n.actionID));
}

/**
 * Mở màn hình gốc của Ngày nghỉ (link /odoo/time-off..., bookmark, menu trên thanh tím)
 * thì chuyển sang khung menu trái và mở đúng mục đó.
 * Form đơn nghỉ phép mở trang riêng (từ Thảo luận, thông báo, link...) cũng chuyển vào khung,
 * mở đúng mục ở menu trái và bật popup đơn đó.
 */
registry.category("services").add("time_off_custom_ui_redirect", {
    dependencies: ["action", "menu"],
    start(env, { action, menu }) {
        let busy = false;
        env.bus.addEventListener("ACTION_MANAGER:UI-UPDATED", () => {
            if (busy) {
                return;
            }
            const ctrl = action.currentController;
            const act = ctrl?.action;
            if (!act || act.target === "new") {
                return;
            }
            let props = null;
            if (act.type === "ir.actions.client") {
                // Dashboard của app Ngày nghỉ mở bằng link / menu trên → vào khung menu trái
                if (act.tag !== "time_off_custom_ui.shell" && timeOffActionIds(menu).has(act.id)) {
                    props = { startActionId: act.id };
                }
            } else if (act.type !== "ir.actions.act_window") {
                return;
            } else if (ctrl.view?.type === "form") {
                const resId = ctrl.props?.resId;
                if (act.res_model === "hr.leave" && typeof resId === "number") {
                    props = { startResId: resId };
                }
            } else if (timeOffActionIds(menu).has(act.id)) {
                props = { startActionId: act.id };
            }
            if (!props) {
                return;
            }
            busy = true;
            action
                .doAction("time_off_custom_ui.action_time_off_custom_ui_shell", {
                    clearBreadcrumbs: true,
                    props,
                })
                .finally(() => {
                    busy = false;
                });
        });
    },
});
