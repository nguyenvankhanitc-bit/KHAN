/** @odoo-module **/
/* lps-ui: gantt-compact-v5 trash-label-thung-rac-v2 access-panel-v1 rail-fix-v6 shell-flex-fix-v2 sidebar-dwd-v1 topbar-login-v1 */

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadBundle } from "@web/core/assets";
import {
    Component,
    onError,
    onMounted,
    onWillStart,
    onWillUnmount,
    useEffect,
    useRef,
    useState,
    useSubEnv,
} from "@odoo/owl";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { View, getDefaultConfig } from "@web/views/view";
import { LugProjectTrack } from "../track/lug_project_track";
import { LugProjectList } from "../list/lug_project_list";
import { LugProjectAppPerm } from "../app_perm/lug_project_app_perm";
import { LugProjectPermRules } from "../app_perm/lug_project_perm_rules";
import { LugProjectExportModal } from "../export_modal/lug_project_export_modal";
import { LugGanttMatrix } from "../gantt/lug_gantt_matrix";
import { LugGanttList } from "../gantt/lug_gantt_list";
import { LugAssignBoard } from "../assign/lug_assign_board";
import { LugViolationBoard } from "../violation/lug_violation_board";

const SIDEBAR_WIDTH_KEY = "lug_project_sidebar_width";
const SIDEBAR_COLLAPSED_KEY = "lug_project_sidebar_collapsed";
const SIDEBAR_WIDTH_DEFAULT = 250;
const SIDEBAR_WIDTH_MIN = 200;
const SIDEBAR_WIDTH_MAX = 420;
const SIDEBAR_WIDTH_COLLAPSED = 72;
const MOBILE_BREAKPOINT = 900;
const RAIL_WIDTH_KEY = "lug_project_rail_width";
const RAIL_COLLAPSED_KEY = "lug_project_rail_collapsed";
const RAIL_WIDTH_DEFAULT = 196;
const RAIL_WIDTH_MIN = 72;
const RAIL_WIDTH_MAX = 280;
const RAIL_WIDTH_COLLAPSED = 72;

const RAIL_ORDER = [
    { xmlid: "mail.menu_root_discuss", icon: "fa-comments" },
    { xmlid: "project_todo.menu_todo_todos", icon: "fa-check-square-o" },
    { xmlid: "daily_work_task.menu_daily_work_root", icon: "fa-clipboard" },
    { xmlid: "spreadsheet_dashboard.spreadsheet_dashboard_menu_root", icon: "fa-bar-chart" },
    { xmlid: "hr.menu_hr_root", icon: "fa-users" },
    { xmlid: "hr_holidays.menu_hr_holidays_root", icon: "fa-plane" },
];

const NAV_SECTIONS = [
    {
        key: "project",
        label: "DỰ ÁN",
        emoji: "📁",
        items: [
            // "Tổng quan" chuyển từ thanh trên xuống đây, nằm trên "Thêm dự án".
            { code: "kpi", key: "overview", label: "Tổng quan", icon: "fa-pie-chart" },
            { code: "intake", label: "Thêm dự án", icon: "fa-plus", cta: true },
            { code: "list", label: "Danh sách dự án", icon: "fa-folder-open-o", badgeKey: "list" },
            { code: "track", label: "Dự án hoàn thành", icon: "fa-check-circle-o" },
            { code: "gantt", label: "Gantt Chart", icon: "fa-align-left" },
            { code: "assign", label: "Phân công nhân sự", icon: "fa-users" },
            { code: "overdue", label: "Dự án trễ hạn", icon: "fa-exclamation-triangle", badgeKey: "overdue" },
            { code: "milestones", label: "Nhắc mốc dự án", icon: "fa-bell-o" },
        ],
    },
    {
        key: "report",
        label: "BÁO CÁO DỰ ÁN",
        emoji: "📊",
        items: [
            { code: "report_all", label: "Báo cáo tổng thể", icon: "fa-bar-chart" },
            { code: "perf", label: "Báo cáo hiệu suất", icon: "fa-line-chart" },
            { code: "violation", label: "Biên bản", icon: "fa-file-text-o" },
        ],
    },
    {
        key: "config",
        label: "CẤU HÌNH",
        emoji: "⚙️",
        items: [
            { code: "cfg_phase", label: "Giai đoạn", icon: "fa-sitemap" },
            { code: "cfg_work_item", label: "Công việc dự án Event", icon: "fa-list-ol" },
            { code: "cfg_intem", label: "Công việc in tem", icon: "fa-print" },
            { code: "archived", label: "Thùng rác", icon: "fa-trash", badgeKey: "archived" },
            { code: "types", label: "Loại dự án", icon: "fa-tags" },
            { code: "cfg_status", label: "Trạng thái", icon: "fa-flag-o" },
            { code: "cfg_priority", label: "Mức độ ưu tiên", icon: "fa-signal" },
            { code: "cfg_access", label: "Phân quyền", icon: "fa-lock" },
        ],
    },
    // Đã bỏ nhóm "TIỆN ÍCH" (Danh bạ) theo yêu cầu.
];
/** Match daily_work: topbar + one left menu (no SATACO app rail). */
const SHOW_SATACO_RAIL = false;

const TOP_NAV = [
    { code: "list", label: "Dự án" },
    { code: "assign", label: "Nhiệm vụ" },
    { code: "report_all", label: "Báo cáo" },
    { code: "cfg_phase", label: "Cấu hình" },
];

const NAV_ITEMS = NAV_SECTIONS.flatMap((section) => section.items);

const CONFIG_CODES = ["cfg_phase", "cfg_work_item", "cfg_intem", "types", "cfg_status", "cfg_priority"];
/** Codes rendered inside the shell (others open a separate action / notification). */
const IN_SHELL_CODES = [
    "kpi", "intake", "list", "track", "gantt", "assign", "overdue", "milestones",
    "report_all", "people", "perf", "archived", "violation",
];

/** Sidebar code → group key of lug.project.app.perm. */
function permGroupOf(code) {
    if (code === "export_report") {
        return "report_all";
    }
    return CONFIG_CODES.includes(code) ? "config" : code;
}

function topNavActive(code, active) {
    if (code === "list") {
        return ["list", "intake", "track", "gantt", "overdue", "milestones", "templates"].includes(active);
    }
    if (code === "cfg_phase") {
        return ["cfg_phase", "cfg_work_item", "cfg_intem", "archived", "types", "cfg_status", "cfg_priority", "cfg_access"].includes(active);
    }
    if (code === "assign") {
        return ["assign", "people"].includes(active);
    }
    if (code === "report_all") {
        return ["report_all", "perf"].includes(active);
    }
    return active === code;
}

const STATUS_PIE_COLORS = ["#16a34a", "#f59e0b", "#dc2626", "#64748b"];

const PROJECT_CHIP_COLORS = [
    { bg: "#dbeafe", bd: "#2563eb", fg: "#1e3a8a" },
    { bg: "#dcfce7", bd: "#16a34a", fg: "#14532d" },
    { bg: "#fef3c7", bd: "#d97706", fg: "#92400e" },
    { bg: "#fce7f3", bd: "#db2777", fg: "#9d174d" },
    { bg: "#ede9fe", bd: "#7c3aed", fg: "#5b21b6" },
    { bg: "#cffafe", bd: "#0891b2", fg: "#155e75" },
    { bg: "#ffedd5", bd: "#ea580c", fg: "#9a3412" },
    { bg: "#e0e7ff", bd: "#4f46e5", fg: "#3730a3" },
    { bg: "#f1f5f9", bd: "#475569", fg: "#0f172a" },
    { bg: "#fee2e2", bd: "#dc2626", fg: "#991b1b" },
];

function readStoredSidebarWidth() {
    try {
        const n = Number(window.localStorage.getItem(SIDEBAR_WIDTH_KEY));
        if (Number.isFinite(n) && n > 0) {
            return Math.min(SIDEBAR_WIDTH_MAX, Math.max(SIDEBAR_WIDTH_MIN, Math.round(n)));
        }
    } catch (_e) {
        /* ignore */
    }
    return SIDEBAR_WIDTH_DEFAULT;
}

function readStoredSidebarCollapsed() {
    try {
        return window.localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "1";
    } catch (_e) {
        return false;
    }
}

function readStoredRailWidth() {
    try {
        const n = Number(window.localStorage.getItem(RAIL_WIDTH_KEY));
        if (Number.isFinite(n)) {
            return Math.min(RAIL_WIDTH_MAX, Math.max(RAIL_WIDTH_MIN, Math.round(n)));
        }
    } catch (_e) {
        /* ignore */
    }
    return RAIL_WIDTH_DEFAULT;
}

function readStoredRailCollapsed() {
    try {
        return window.localStorage.getItem(RAIL_COLLAPSED_KEY) === "1";
    } catch (_e) {
        return false;
    }
}

function emptyDashboard() {
    return {
        kpis: [],
        months: [],
        upcoming: [],
        personnel: [],
        activities: [],
        overdue_count: 0,
        project_count: 0,
        archived_count: 0,
        featured_title: "Báo cáo KPI dự án",
        status: [],
        status_pie: [],
        gantt: [],
        gantt_axis: [],
        gantt_today: 0,
        gantt_cal: { months: [], days: [], count: 0, today: 0, day_px: 22 },
        progress: [],
        at_risk_tasks: [],
        heatmap: { months: [], rows: [] },
        filter_projects: [],
        filter_project_id: false,
        staff_load: [],
        cost_top: [],
        perf: [],
        project_types: [],
        period: "month",
        type_id: false,
    };
}

export class LugProjectShell extends Component {
    static template = "lug_project.LugProjectShell";
    static components = { View, LugProjectList, LugProjectTrack, LugProjectAppPerm, LugProjectPermRules, LugProjectExportModal, LugGanttMatrix, LugGanttList, LugAssignBoard, LugViolationBoard };
    static props = { ...standardActionServiceProps, "*": true };
    // Must match action_lug_project_shell path (same as workspace: /odoo/du-an).
    static path = "du-an";

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.menu = useService("menu");
        this.notification = useService("notification");
        this.navSections = NAV_SECTIONS;
        this.navItems = NAV_ITEMS;
        this.topNavItems = TOP_NAV;
        this.showSatacoRail = SHOW_SATACO_RAIL;
        this._sidebarResize = null;
        this.staffChart = null;
        this.trendChart = null;
        this.costChart = null;
        this.perfChart = null;
        this.staffRef = useRef("staffChart");
        this.trendRef = useRef("trendChart");
        this.costRef = useRef("costChart");
        this.perfRef = useRef("perfChart");
        this.overviewScrollRef = useRef("overviewScroll");
        this.state = useState({
            // Tăng lên để vẽ lại view nhúng (vd: sau khi đóng popup Biên bản)
            viewRev: 0,
            typeChartPick: {},
            overviewProjectId: "",
            typeGridLimit: 8,
            active: "kpi",
            showExportModal: false,
            query: "",
            viewError: "",
            loading: true,
            sidebarCollapsed: readStoredSidebarCollapsed(),
            sidebarWidth: readStoredSidebarWidth(),
            sidebarResizing: false,
            isMobile: typeof window !== "undefined" && window.innerWidth < MOBILE_BREAKPOINT,
            mobileMenuOpen: false,
            railWidth: readStoredRailWidth(),
            railCollapsed: readStoredRailCollapsed(),
            railResizing: false,
            apps: [],
            companyName: "CÔNG TY TNHH SÁNG TÂM",
            companyAddress: "",
            companyLogoUrl: "/lug_project/static/src/img/lug_logo.png",
            userName: "",
            userLogin: "",
            userRole: "Người dùng",
            userInitial: "U",
            avatarUrl: false,
            greeting: {
                headline: "Xin chào!",
                today_label_full: "",
                primary_line: "",
            },
            dashboard: emptyDashboard(),
            ganttCollapsed: {},
            filterProjectId: 0,
            filterOpen: false,
            filterQuery: "",
            overviewPeriod: "month",
            overviewTypeId: 0,
            overviewExporting: false,
            access: {
                can_edit: false,
                note: "",
                roles: [],
                candidates: [],
                loading: false,
                saving: false,
                pickUserId: 0,
                pickRole: "user",
            },
            appPerm: { full: false, configured: false, groups: {} },
            // Trang Phân quyền: "rules" = Nhóm quyền (ma trận) | "users" = Phân quyền theo user (cũ)
            accessTab: "rules",
            report: {
                loading: false,
                seq: 0,
                rows: [],
                task_segments: [],
                status_segments: [],
                types: [],
                statuses: [],
                project_count: 0,
                task_total: 0,
                typeId: 0,
                status: "",
                // Ô kính lúp: lọc thẻ dự án theo mã / tên (chỉ ẩn thẻ, biểu đồ giữ nguyên)
                q: "",
            },
            perfReport: {
                loading: false,
                saving: false,
                loaded: false,
                year: 0,
                month: 0,
                period_label: "",
                groups: [],
                staff_count: 0,
                closedDepts: {},
                edits: {},
            },
            projPerf: {
                loading: false,
                loaded: false,
                year: 0,
                month: 0,
                period_label: "",
                rows: [],
                project_count: 0,
                summary: {},
                openRows: {},
            },
        });
        this.reportCharts = [];
        // Mở từ menu Cấu hình / đường dẫn cũ: vào thẳng mục được yêu cầu (vd. Công việc dự án).
        const startCode = this.props.action?.context?.lug_shell_active;
        if (["cfg_work_item", "cfg_intem", "cfg_phase", "types"].includes(startCode)) {
            this.state.active = startCode;
        }
        useSubEnv({ config: getDefaultConfig() });
        onMounted(() => {
            document.body.classList.add("o_lug_shell_active");
            if (SHOW_SATACO_RAIL) {
                this._ensureRailVisible();
            }
            this._injectCriticalShellCss();
            this._fixShellFlexLayout();
            this._injectOverviewScrollCss();
            this._lockOverviewScrollPane();
            this._onViewportResize = () => {
                const mobile = window.innerWidth < MOBILE_BREAKPOINT;
                if (this.state.isMobile !== mobile) {
                    this.state.isMobile = mobile;
                    if (!mobile) {
                        this.state.mobileMenuOpen = false;
                    }
                    this._lockOverviewScrollPane();
                }
            };
            this._onKeyDown = (ev) => {
                if (ev.key === "Escape" && this.state.mobileMenuOpen) {
                    this.state.mobileMenuOpen = false;
                }
            };
            window.addEventListener("resize", this._onViewportResize, { passive: true });
            window.addEventListener("keydown", this._onKeyDown);
        });
        onWillUnmount(() => {
            document.body.classList.remove("o_lug_shell_active");
            if (this._onViewportResize) {
                window.removeEventListener("resize", this._onViewportResize);
            }
            if (this._onKeyDown) {
                window.removeEventListener("keydown", this._onKeyDown);
            }
        });
        onWillStart(async () => {
            try {
                await this.loadShellData();
            } catch (error) {
                console.error(error);
                this.state.dashboard = emptyDashboard();
                this.state.loading = false;
            }
        });
        onError((error) => {
            console.error(error);
            this.state.viewError = error?.message || String(error);
            try {
                document.body.classList.remove("o_lug_shell_active");
            } catch (_e) {
                // ignore
            }
        });
        useEffect(
            () => {
                this._lockOverviewScrollPane();
                const timer = setTimeout(() => {
                    this.renderCharts().catch((error) => console.error(error));
                }, 80);
                return () => {
                    clearTimeout(timer);
                    this.destroyCharts();
                };
            },
            () => [
                this.state.active,
                this.state.loading,
                this.state.overviewPeriod,
                this.state.overviewTypeId,
                (this.state.dashboard.kpis || []).length,
                (this.state.dashboard.staff_load || []).length,
                (this.state.dashboard.months || []).length,
                (this.state.dashboard.cost_top || []).length,
                (this.state.dashboard.perf || []).length,
                this.state.report.seq,
            ]
        );
        useEffect(
            () => {
                const close = () => {
                    if (this.state.filterOpen) {
                        this.state.filterOpen = false;
                    }
                };
                document.addEventListener("pointerdown", close);
                return () => document.removeEventListener("pointerdown", close);
            },
            () => [this.state.filterOpen]
        );
        onWillUnmount(() => {
            this._stopSidebarResize();
            this.destroyCharts();
        });
    }

    get activeItem() {
        return this.navItems.find((item) => item.code === this.state.active) || this.navItems[0];
    }

    get sidebarClass() {
        let cls = "o_lps_sidebar";
        if (this.state.isMobile) {
            cls += " is-mobile";
            if (this.state.mobileMenuOpen) {
                cls += " is-mobile-open";
            }
        } else if (this.state.sidebarCollapsed) {
            cls += " collapsed";
        }
        if (this.state.sidebarResizing) {
            cls += " is-resizing";
        }
        return cls;
    }

    get sidebarStyle() {
        if (this.state.isMobile) {
            return "";
        }
        const width = this.state.sidebarCollapsed
            ? SIDEBAR_WIDTH_COLLAPSED
            : this.state.sidebarWidth;
        return `width: ${width}px;position:relative;overflow:visible;`;
    }

    get isHome() {
        return this.state.active === "kpi";
    }

    get overviewTypes() {
        return this.state.dashboard.project_types || [];
    }

    get overviewKpis() {
        return (this.state.dashboard.kpis || []).map((kpi) => {
            const tone = kpi.tone || "blue";
            const alert = kpi.key === "overdue" && Number(kpi.value) > 0;
            return {
                ...kpi,
                hint: kpi.hint || "",
                cardClass: `o_lps_ov_kpi tone-${tone}${alert ? " is-alert" : ""}`,
                iconClass: `fa ${kpi.icon || "fa-folder-open"}`,
            };
        });
    }

    /** 4 biểu đồ tròn theo Loại dự án: % công việc Hoàn thành / Đang làm / Chưa làm. */
    /** Hàng 4 thẻ KPI Tổng quan (máy chủ đếm, mỗi dự án 1 lần). */
    get overviewKpi() {
        return this.state.dashboard.overview_kpi || { total: 0, done: 0, running: 0, late: 0 };
    }

    /** 4 biểu đồ Tổng quan theo Loại dự án — đếm SỐ LƯỢNG DỰ ÁN theo 3 trạng thái
     *  (run_state do máy chủ tính: Hoàn thành / Đang chạy / Chưa chạy). Dropdown "Tháng" lọc theo tháng bắt đầu. */
    /** Tiêu đề thanh trên cùng: mục thanh bên đang mở. */
    get topbarTitle() {
        const item = NAV_ITEMS.find((it) => it.code === this.state.active && !it.cta)
            || NAV_ITEMS.find((it) => it.code === this.state.active);
        return item ? { label: item.label, icon: item.icon } : { label: "Dự án", icon: "fa-folder-open" };
    }

    get typeCharts() {
        const meta = {
            EVENT: { sub: "Trạng thái dự án Sự kiện", icon: "fa-calendar" },
            "Khai_trương": { sub: "Trạng thái dự án Khai trương", icon: "fa-building" },
            "Out_Quầy": { sub: "Trạng thái dự án Out quầy", icon: "fa-archive" },
            BT: { sub: "Trạng thái dự án Thi công, sửa chữa", icon: "fa-wrench" },
        };
        const pctOf = (n, total) => (total ? Math.round((n * 100) / total) : 0);
        return (this.state.dashboard.type_charts || []).map((chart) => {
            const pick = this.state.typeChartPick[chart.id] || "";
            const rows = pick ? chart.projects.filter((pj) => pj.month === pick) : chart.projects;
            const total = rows.length;
            const done = rows.filter((r) => r.run_state === "done").length;
            const running = rows.filter((r) => r.run_state === "running").length;
            const todo = total - done - running;
            const donePct = pctOf(done, total);
            const runningPct = pctOf(running, total);
            const todoPct = total ? Math.max(0, 100 - donePct - runningPct) : 0;
            const a = donePct;
            const b = donePct + runningPct;
            const donutStyle = total
                ? `background: conic-gradient(#10b981 0 ${a}%, #f59e0b ${a}% ${b}%, #d1d5db ${b}% 100%);`
                : "background: #e5e7eb;";
            const monthCount = {};
            for (const pj of chart.projects) {
                if (pj.month) {
                    monthCount[pj.month] = (monthCount[pj.month] || 0) + 1;
                }
            }
            const months = Object.keys(monthCount).sort().map((key) => {
                const [y, m] = key.split("-");
                return { key, label: `Tháng ${m}/${y}: ${monthCount[key]} dự án`, selected: key === pick };
            });
            const m = meta[chart.code] || {};
            return {
                id: chart.id,
                name: chart.name,
                subtitle: m.sub || `Trạng thái dự án ${String(chart.name || "").toLowerCase()}`,
                icon: m.icon || "fa-folder",
                allLabel: `Tháng: ${chart.projects.length} dự án`,
                months,
                pick,
                total,
                done,
                running,
                todo,
                donePct,
                runningPct,
                todoPct,
                donutStyle,
            };
        });
    }

    pickTypeChart(typeId, projectId) {
        this.state.typeChartPick[typeId] = projectId || "";
    }

    /** % Hoàn thành / Đang làm / Chưa làm tính theo tổng số đầu việc (không lấy trung bình %). */
    _ovDonut(rows) {
        let done = 0;
        let progress = 0;
        let todo = 0;
        for (const row of rows) {
            done += row.done || 0;
            progress += row.progress || 0;
            todo += row.todo || 0;
        }
        const total = done + progress + todo;
        const donePct = total ? Math.round((done * 100) / total) : 0;
        const progressPct = total ? Math.round((progress * 100) / total) : 0;
        const todoPct = total ? Math.max(0, 100 - donePct - progressPct) : 0;
        const b = donePct + progressPct;
        return {
            done,
            progress,
            todo,
            total,
            donePct,
            progressPct,
            todoPct,
            donutStyle: total
                ? `background: conic-gradient(#10b981 0 ${donePct}%, #f59e0b ${donePct}% ${b}%, #dbe1ec ${b}% 100%);`
                : "background: #e5e7eb;",
        };
    }

    /** Loại DA đang chọn ở bộ lọc (kèm danh sách dự án của loại đó). */
    get overviewTypeChart() {
        const typeId = Number(this.state.overviewTypeId) || 0;
        if (!typeId) {
            return null;
        }
        return (this.state.dashboard.type_charts || []).find((chart) => chart.id === typeId) || null;
    }

    /** Bộ lọc thời gian: Tháng 1..12 (năm hiện tại), Quý này, Năm nay. "month" = tháng hiện tại. */
    get overviewPeriodOptions() {
        const now = new Date();
        let pick = this.state.overviewPeriod || "month";
        if (pick === "month") {
            pick = `m${now.getMonth() + 1}`;
        }
        const options = [];
        for (let m = 1; m <= 12; m++) {
            options.push({ value: `m${m}`, label: `Tháng ${m}` });
        }
        options.push({ value: "quarter", label: "Quý này" });
        options.push({ value: "year", label: `Năm ${now.getFullYear()}` });
        return options.map((opt) => ({ ...opt, selected: opt.value === pick }));
    }

    get overviewTypeOptions() {
        const typeId = Number(this.state.overviewTypeId) || 0;
        return this.overviewTypes.map((ptype) => ({ ...ptype, selected: ptype.id === typeId }));
    }

    /** Dropdown "Dự án": chỉ các dự án thuộc Loại DA đang chọn (hoặc mọi loại). */
    get overviewProjectOptions() {
        const charts = this.overviewTypeChart
            ? [this.overviewTypeChart]
            : this.state.dashboard.type_charts || [];
        const pick = String(this.state.overviewProjectId || "");
        const options = [];
        for (const chart of charts) {
            for (const pj of chart.projects || []) {
                options.push({
                    id: pj.id,
                    label: pj.code ? `[${pj.code}] ${pj.name}` : pj.name,
                    selected: String(pj.id) === pick,
                    project: pj,
                    typeName: chart.name,
                });
            }
        }
        return options;
    }

    get overviewTypeBadge() {
        const chart = this.overviewTypeChart;
        return chart ? `${chart.name} · ${(chart.projects || []).length} dự án` : "";
    }

    /** all = lưới 4 loại; type = lưới từng dự án của 1 loại; project = chi tiết 1 dự án. */
    get overviewMode() {
        if (this.overviewProjectOptions.some((opt) => opt.selected)) {
            return "project";
        }
        return this.overviewTypeChart ? "type" : "all";
    }

    _ovProjectCard(pj) {
        return {
            id: pj.id,
            title: pj.code ? `${pj.code}: ${pj.name}` : pj.name,
            store: pj.store || "",
            ...this._ovDonut([pj]),
        };
    }

    get overviewTypeGrid() {
        const chart = this.overviewTypeChart;
        if (!chart) {
            return null;
        }
        const projects = chart.projects || [];
        const cards = projects.map((pj) => this._ovProjectCard(pj));
        const limit = this.state.typeGridLimit || 8;
        const visible = cards.slice(0, limit);
        return {
            name: chart.name,
            count: projects.length,
            summary: this._ovDonut(projects),
            cards: visible,
            shown: visible.length,
            more: Math.max(0, cards.length - visible.length),
            canCollapse: cards.length > 8 && visible.length === cards.length,
        };
    }

    get overviewProjectDetail() {
        const opt = this.overviewProjectOptions.find((item) => item.selected);
        if (!opt) {
            return null;
        }
        const pj = opt.project;
        return {
            ...this._ovProjectCard(pj),
            typeName: opt.typeName,
            phases: (pj.phases || []).map((ph) => ({
                key: ph.key,
                name: ph.name,
                ...this._ovDonut([ph]),
            })),
        };
    }

    onOverviewProjectChange(ev) {
        this.state.overviewProjectId = ev.target.value || "";
    }

    showMoreTypeGrid() {
        this.state.typeGridLimit = (this.state.typeGridLimit || 8) + 8;
    }

    collapseTypeGrid() {
        this.state.typeGridLimit = 8;
    }

    get overviewStaff() {
        return this.state.dashboard.staff_load || [];
    }

    get overviewMonths() {
        return this.state.dashboard.months || [];
    }

    get overviewCosts() {
        return this.state.dashboard.cost_top || [];
    }

    get overviewPerf() {
        return this.state.dashboard.perf || [];
    }

    get isProjectList() {
        return ["list", "archived", "overdue"].includes(this.state.active);
    }

    get isProjectTrack() {
        return this.state.active === "track";
    }

    get isGantt() {
        return this.state.active === "gantt";
    }

    get isAssign() {
        return this.state.active === "assign";
    }

    get isAccess() {
        return this.state.active === "cfg_access";
    }

    get isReportAll() {
        return this.state.active === "report_all";
    }

    get isPerf() {
        return this.state.active === "people";
    }

    get isProjPerf() {
        return this.state.active === "perf";
    }

    get projPerfMonthValue() {
        const p = this.state.projPerf;
        if (!p.year || !p.month) {
            return "";
        }
        return `${p.year}-${String(p.month).padStart(2, "0")}`;
    }

    async loadProjPerfReport() {
        const p = this.state.projPerf;
        p.loading = true;
        try {
            const data = await this.orm.call("project.project", "get_lug_project_perf_report", [], {
                year: p.year || false,
                month: p.month || false,
            });
            Object.assign(p, {
                period_label: data.period_label || "",
                rows: data.rows || [],
                project_count: data.project_count || 0,
                summary: data.summary || {},
            });
        } catch (error) {
            console.error(error);
            this.notification.add(
                error?.data?.message || error?.message || "Không tải được báo cáo hiệu suất.",
                { type: "danger" }
            );
            p.rows = [];
        } finally {
            p.loading = false;
            p.loaded = true;
        }
    }

    async onProjPerfMonthChange(ev) {
        const [year, month] = String(ev.target.value || "").split("-").map(Number);
        Object.assign(this.state.projPerf, { year: year || 0, month: month || 0 });
        await this.loadProjPerfReport();
    }

    /** Ô chọn Tháng / Năm tiếng Việt (thay ô chọn tháng của trình duyệt, vốn hiện theo ngôn ngữ trình duyệt). */
    get lugMonthOptions() {
        return [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map((m) => ({ value: m, label: `Tháng ${m}` }));
    }

    lugYearOptions(selected) {
        const now = new Date().getFullYear();
        const years = [];
        for (let y = now + 1; y >= now - 4; y--) {
            years.push(y);
        }
        if (selected && !years.includes(selected)) {
            years.push(selected);
            years.sort((a, b) => b - a);
        }
        return years;
    }

    _lugPickValue(current, part, ev) {
        const today = new Date();
        let year = current.year || today.getFullYear();
        let month = current.month || today.getMonth() + 1;
        const val = Number(ev.target.value) || 0;
        if (part === "year") {
            year = val || year;
        } else {
            month = val || month;
        }
        return `${year}-${String(month).padStart(2, "0")}`;
    }

    async onProjPerfPick(part, ev) {
        if (!ev.target.value) {
            return this.onProjPerfAllTime();
        }
        await this.onProjPerfMonthChange({ target: { value: this._lugPickValue(this.state.projPerf, part, ev) } });
    }

    async onPerfPick(part, ev) {
        const p = this.state.perfReport;
        const before = part === "year" ? p.year : p.month;
        const fake = { target: { value: this._lugPickValue(p, part, ev) } };
        await this.onPerfMonthChange(fake);
        if ((part === "year" ? p.year : p.month) === before) {
            ev.target.value = String(before || "");  // đã hủy (còn thay đổi chưa lưu) → trả ô chọn về giá trị cũ
        }
    }

    async onProjPerfAllTime() {
        Object.assign(this.state.projPerf, { year: 0, month: 0 });
        await this.loadProjPerfReport();
    }

    toggleProjPerfRow(id) {
        const open = this.state.projPerf.openRows;
        if (open[id]) {
            delete open[id];
        } else {
            open[id] = true;
        }
    }

    isProjPerfOpen(id) {
        return Boolean(this.state.projPerf.openRows[id]);
    }

    get perfMonthValue() {
        const p = this.state.perfReport;
        if (!p.year || !p.month) {
            return "";
        }
        return `${p.year}-${String(p.month).padStart(2, "0")}`;
    }

    get perfDirtyCount() {
        return Object.keys(this.state.perfReport.edits).length;
    }

    async loadPerfReport() {
        const p = this.state.perfReport;
        p.loading = true;
        try {
            const data = await this.orm.call("project.project", "get_lug_perf_report", [], {
                year: p.year || false,
                month: p.month || false,
            });
            this._applyPerfData(data);
        } catch (error) {
            console.error(error);
            this.notification.add(
                error?.data?.message || error?.message || "Không tải được báo cáo hiệu suất.",
                { type: "danger" }
            );
            p.groups = [];
        } finally {
            p.loading = false;
            p.loaded = true;
        }
    }

    _applyPerfData(data) {
        const p = this.state.perfReport;
        Object.assign(p, {
            year: data.year || p.year,
            month: data.month || p.month,
            period_label: data.period_label || "",
            groups: data.groups || [],
            staff_count: data.staff_count || 0,
            edits: {},
        });
    }

    async onPerfMonthChange(ev) {
        const [year, month] = String(ev.target.value || "").split("-").map(Number);
        if (!year || !month) {
            return;
        }
        if (this.perfDirtyCount && !window.confirm("Bỏ các thay đổi QL đánh giá chưa lưu?")) {
            ev.target.value = this.perfMonthValue;
            return;
        }
        Object.assign(this.state.perfReport, { year, month });
        await this.loadPerfReport();
    }

    togglePerfDept(key) {
        const closed = this.state.perfReport.closedDepts;
        if (closed[key]) {
            delete closed[key];
        } else {
            closed[key] = true;
        }
    }

    isPerfDeptOpen(key) {
        return !this.state.perfReport.closedDepts[key];
    }

    perfInitials(name) {
        const parts = String(name || "").trim().split(/\s+/).filter(Boolean);
        if (!parts.length) {
            return "?";
        }
        const last = parts[parts.length - 1][0] || "";
        const first = parts.length > 1 ? parts[0][0] : "";
        return (first + last).toUpperCase();
    }

    perfEffClass(v) {
        const n = Number(v) || 0;
        return n >= 85 ? "is-good" : n >= 70 ? "is-ok" : n >= 50 ? "is-mid" : "is-bad";
    }

    perfFmt(v) {
        const n = Number(v) || 0;
        return Number.isInteger(n) ? String(n) : n.toFixed(1);
    }

    perfShown(row) {
        const edits = this.state.perfReport.edits;
        if (row.id in edits) {
            return edits[row.id];
        }
        return row.manager_perf === null || row.manager_perf === undefined || row.manager_perf === false
            ? ""
            : row.manager_perf;
    }

    isPerfDirty(row) {
        return row.id in this.state.perfReport.edits;
    }

    onManagerPerf(row, ev) {
        const raw = String(ev.target.value ?? "").trim();
        const saved =
            row.manager_perf === null || row.manager_perf === undefined || row.manager_perf === false
                ? ""
                : String(row.manager_perf);
        const edits = this.state.perfReport.edits;
        if (raw === saved || (raw && saved && Number(raw) === Number(saved))) {
            delete edits[row.id];
        } else {
            edits[row.id] = raw;
        }
    }

    onCancelPerf() {
        this.state.perfReport.edits = {};
    }

    async onSavePerf() {
        const p = this.state.perfReport;
        const values = Object.entries(p.edits).map(([userId, percent]) => ({
            user_id: Number(userId),
            percent: percent === "" ? false : percent,
        }));
        if (!values.length) {
            return;
        }
        for (const item of values) {
            const n = Number(item.percent);
            if (item.percent !== false && (Number.isNaN(n) || n < 0 || n > 100)) {
                this.notification.add("% QL đánh giá tổng phải từ 0 đến 100.", { type: "warning" });
                return;
            }
        }
        p.saving = true;
        try {
            const data = await this.orm.call("project.project", "save_lug_manager_perf", [
                p.year,
                p.month,
                values,
            ]);
            this._applyPerfData(data);
            this.notification.add("Đã lưu QL đánh giá tổng.", { type: "success" });
        } catch (error) {
            this.notification.add(
                error?.data?.message || error?.message || "Không lưu được.",
                { type: "danger" }
            );
        } finally {
            p.saving = false;
        }
    }

    async loadProjectReport() {
        const report = this.state.report;
        report.loading = true;
        try {
            const data = await this.orm.call("project.project", "get_lug_project_report", [], {
                type_id: report.typeId || false,
                status: report.status || false,
            });
            Object.assign(report, {
                rows: data.rows || [],
                task_segments: data.task_segments || [],
                status_segments: data.status_segments || [],
                types: data.types || [],
                statuses: data.statuses || [],
                project_count: data.project_count || 0,
                task_total: data.task_total || 0,
            });
        } catch (error) {
            console.error(error);
            this.notification.add(
                error?.data?.message || error?.message || "Không tải được báo cáo.",
                { type: "danger" }
            );
            report.rows = [];
        } finally {
            report.loading = false;
            report.seq++;
        }
    }

    async onReportTypeChange(ev) {
        this.state.report.typeId = Number(ev.target.value) || 0;
        await this.loadProjectReport();
    }

    reportMatch(row) {
        const q = (this.state.report.q || "").trim().toLowerCase();
        if (!q) {
            return true;
        }
        return [row.code, row.name, row.display_name, row.store_name]
            .some((v) => (v || "").toString().toLowerCase().includes(q));
    }

    get reportShownCount() {
        return this.state.report.rows.filter((row) => this.reportMatch(row)).length;
    }

    async onReportStatusChange(ev) {
        this.state.report.status = ev.target.value || "";
        await this.loadProjectReport();
    }

    reportLegend(segments) {
        const total = segments.reduce((n, s) => n + (Number(s.value) || 0), 0);
        return segments.map((s) => ({
            ...s,
            pct: total ? Math.round((s.value * 100) / total) : 0,
        }));
    }

    _reportDoughnut(canvas, segments, cutout = "68%") {
        const values = segments.map((s) => Number(s.value) || 0);
        const empty = !values.some(Boolean);
        return this._makeChart(canvas, {
            type: "doughnut",
            data: {
                labels: empty ? ["Chưa có dữ liệu"] : segments.map((s) => s.label),
                datasets: [
                    {
                        data: empty ? [1] : values,
                        backgroundColor: empty ? ["#e2e8f0"] : segments.map((s) => s.color),
                        borderWidth: 2,
                        borderColor: "#fff",
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: false,
                cutout,
                plugins: {
                    legend: { display: false },
                    tooltip: { enabled: !empty },
                },
            },
        });
    }

    _renderReportCharts() {
        const report = this.state.report;
        const root = document.querySelector(".o_lps_report");
        if (!root) {
            return;
        }
        for (const row of report.rows) {
            const canvas = root.querySelector(`canvas[data-lps-report-chart='p${row.id}']`);
            this.reportCharts.push(this._reportDoughnut(canvas, row.segments));
        }
    }

    get kpiStatus() {
        return this.state.dashboard.status || [];
    }

    get kpiStatusTotal() {
        const rows = this.kpiStatus;
        const sum = rows.reduce((acc, row) => acc + (Number(row.pct) || 0), 0);
        return sum ? sum.toFixed(1) : "100.0";
    }

    get displayUserName() {
        return this.state.userName || this.state.userLogin || "User";
    }

    hasPerm(code, perm = "view") {
        if (code === "cfg_access") {
            return Boolean(this.state.appPerm.full);
        }
        // User thuộc nhóm quyền ma trận: xét đúng từng mục thanh bên.
        const menu = this.state.appPerm.menus?.[code];
        if (menu) {
            const op = { view: "read", others: "create" }[perm] || perm;
            return op === "read"
                ? Object.values(menu).some(Boolean)
                : Boolean(menu[op]);
        }
        const group = this.state.appPerm.groups?.[permGroupOf(code)];
        return group ? group[perm] !== false : true;
    }

    get visibleNavSections() {
        return this.navSections
            .map((section) => ({
                ...section,
                items: section.items.filter((item) =>
                    item.code === "intake" ? this.hasPerm("intake", "others") : this.hasPerm(item.code)
                ),
            }))
            .filter((section) => section.items.length);
    }

    get visibleTopNavItems() {
        return this.topNavItems.filter((nav) => this.hasPerm(nav.code));
    }

    get listPerm() {
        const code = this.isProjectList || this.isProjectTrack ? this.state.active : "list";
        return {
            group: code,
            write: this.hasPerm(code, "write"),
            export: this.hasPerm(code, "export"),
            create: this.hasPerm("intake", "others") || this.hasPerm(code, "others"),
            // Tab Công việc cá nhân / Sơ đồ quy trình (ma trận phân quyền)
            people: this.hasPerm("people_tab"),
            flow: this.hasPerm("flow_tab"),
            // Administrator / Quản lý dự án: được mở lại công việc đã Hoàn thành
            full: Boolean(this.state.appPerm.full),
            // Nút «Sửa dự án» theo quyền Sửa của dòng «Thêm dự án»
            editProject: this.hasPerm("intake", "write"),
        };
    }

    get noAppAccess() {
        return !IN_SHELL_CODES.some((code) => this.hasPerm(code));
    }

    _ensureAllowedActive() {
        if (
            this.hasPerm(this.state.active) ||
            (this.state.active === "intake" && this.hasPerm("intake", "others")) ||
            this.noAppAccess
        ) {
            return false;
        }
        this.state.active = IN_SHELL_CODES.find((code) => this.hasPerm(code));
        return true;
    }

    get shellClass() {
        let cls = "o_lug_project_shell o_action";
        if (this.state.isMobile) {
            cls += " is-mobile";
            if (this.state.mobileMenuOpen) {
                cls += " is-mobile-menu-open";
            }
        } else if (this.state.sidebarCollapsed) {
            cls += " is-collapsed";
        }
        if (this.state.railCollapsed) {
            cls += " rail-collapsed";
        }
        if (this.state.railResizing || this.state.sidebarResizing) {
            cls += " is-resizing";
        }
        if (this.state.railWidth < 100 || this.state.railCollapsed) {
            cls += " rail-narrow";
        }
        if (this.isProjectList) {
            cls += " is-plist-mode";
        }
        return cls;
    }

    isTopNavActive(code) {
        return topNavActive(code, this.state.active);
    }

    get railClass() {
        let cls = "o_lps_rail";
        if (this.state.railWidth < 100 || this.state.railCollapsed) {
            cls += " collapsed";
        }
        if (this.state.railResizing) {
            cls += " is-resizing";
        }
        return cls;
    }

    get railStyle() {
        if (this.state.railCollapsed) {
            // Icon rail stays visible so App Center / Trang chủ remain reachable
            return `width:${RAIL_WIDTH_COLLAPSED}px;min-width:${RAIL_WIDTH_COLLAPSED}px;position:relative;overflow:visible;`;
        }
        return `width: ${this.state.railWidth}px;position:relative;overflow:visible;`;
    }

    get railResizerClass() {
        let cls = "o_lps_ruler o_lps_ruler--rail";
        if (this.state.railResizing) {
            cls += " active";
        }
        if (this.state.railCollapsed) {
            cls += " is-collapsed";
        }
        return cls;
    }

    get sidebarResizerClass() {
        let cls = "o_lps_ruler o_lps_ruler--side";
        if (this.state.sidebarResizing) {
            cls += " active";
        }
        if (this.state.sidebarCollapsed) {
            cls += " is-collapsed";
        }
        return cls;
    }

    get statusPie() {
        return this.state.dashboard.status_pie || [];
    }

    get ganttCal() {
        return (
            this.state.dashboard.gantt_cal || {
                months: [],
                days: [],
                count: 0,
                today: 0,
                day_px: 22,
            }
        );
    }

    get ganttCalWidth() {
        return "100%";
    }

    get ganttBoardStyle() {
        const count = Math.max(Number(this.ganttCal.count) || 1, 1);
        const px = Number(this.ganttCal.day_px) || 32;
        return `--lps-gantt-days:${count};--lps-gantt-px:${px}px`;
    }

    get ganttCalStyle() {
        const count = Math.max(Number(this.ganttCal.count) || 1, 1);
        const px = Number(this.ganttCal.day_px) || 32;
        const width = count * px;
        return `width:${width}px;min-width:${width}px;max-width:${width}px`;
    }

    get ganttPeopleCols() {
        return [
            { key: "staff", full: "staff_full", label: "Nhân sự thực hiện", cls: "is-doers" },
            { key: "pic", full: "pic_full", label: "Người phụ trách", cls: "is-pic" },
            // Cột "Người giám sát" đã ẩn theo yêu cầu
        ];
    }

    get ganttVisibleRows() {
        const collapsed = this.state.ganttCollapsed || {};
        const selected = Number(this.state.filterProjectId) || 0;
        let rows = this.state.dashboard.gantt || [];
        if (selected) {
            rows = rows.filter((row) => Number(row.project_id) === selected);
        }
        const out = [];
        let index = 0;
        for (const row of rows) {
            if (row.kind !== "project" && collapsed[row.project_id]) {
                continue;
            }
            index += 1;
            out.push({ ...row, index, ms: row.ms || [] });
        }
        return out;
    }

    get ganttTodayLeft() {
        const count = Math.max(Number(this.ganttCal.count) || 1, 1);
        const today = Number(this.ganttCal.today) || 0;
        return `${((today + 0.5) * 100) / count}%`;
    }

    get filterProjectLabel() {
        if (!this.state.filterProjectId) {
            return "[All Projects]";
        }
        const rows = this.state.dashboard.filter_projects || [];
        const match = rows.find((row) => row.id === this.state.filterProjectId);
        return (match && match.name) || "[All Projects]";
    }

    get visibleFilterProjects() {
        const q = (this.state.filterQuery || "").trim().toLowerCase();
        const rows = this.state.dashboard.filter_projects || [];
        if (!q) {
            return rows;
        }
        return rows.filter((row) => (row.name || "").toLowerCase().includes(q));
    }

    get overdueCount() {
        return Number(this.state.dashboard.overdue_count) || 0;
    }

    get projectCount() {
        return Number(this.state.dashboard.project_count) || 0;
    }

    get archivedCount() {
        return Number(this.state.dashboard.archived_count) || 0;
    }

    get filteredUpcoming() {
        const q = (this.state.query || "").trim().toLowerCase();
        const rows = this.state.dashboard.upcoming || [];
        if (!q) {
            return rows;
        }
        return rows.filter(
            (row) =>
                (row.name || "").toLowerCase().includes(q) ||
                (row.code || "").toLowerCase().includes(q)
        );
    }

    get filteredActivities() {
        const q = (this.state.query || "").trim().toLowerCase();
        const rows = this.state.dashboard.activities || [];
        if (!q) {
            return rows;
        }
        return rows.filter(
            (row) =>
                (row.text || "").toLowerCase().includes(q) ||
                (row.project || "").toLowerCase().includes(q) ||
                (row.author || "").toLowerCase().includes(q)
        );
    }

    get viewProps() {
        const projectDomain = [["is_template", "=", false]];
        const taskDomain = [
            ["has_template_ancestor", "=", false],
            ["has_project_template", "=", false],
        ];
        const map = {
            intake: {
                resModel: "project.project",
                type: "form",
                resId: false,
                resIds: [],
                domain: [["id", "=", 0]],
                context: {
                    default_allow_milestones: true,
                    form_view_ref: "lug_project.view_project_intake_form",
                    default_type: "form",
                },
                onSave: () => this.afterIntakeSave(),
            },
            list: {
                resModel: "project.project",
                type: "list",
                domain: projectDomain,
                context: {
                    display_milestone_deadline: true,
                    form_view_ref: "lug_project.view_project_intake_form",
                },
            },
            track: {
                resModel: "project.project",
                type: "kanban",
                domain: projectDomain,
                context: {
                    display_milestone_deadline: true,
                    form_view_ref: "lug_project.view_project_intake_form",
                },
                groupBy: ["last_update_status"],
            },
            timeline: {
                resModel: "project.project",
                type: "calendar",
                domain: projectDomain,
                context: {
                    form_view_ref: "lug_project.view_project_intake_form",
                },
            },
            assign: {
                resModel: "project.task",
                type: "kanban",
                domain: taskDomain,
                context: { search_default_open_tasks: 1 },
                groupBy: ["user_ids"],
            },
            overdue: {
                resModel: "project.project",
                type: "list",
                domain: [
                    ["is_template", "=", false],
                    ["last_update_status", "!=", "done"],
                ],
                context: {
                    search_default_lug_overdue: 1,
                    form_view_ref: "lug_project.view_project_intake_form",
                },
            },
            people: {
                resModel: "project.task",
                type: "kanban",
                domain: taskDomain,
                context: { search_default_open_tasks: 1 },
                groupBy: ["user_ids"],
            },
            templates: {
                resModel: "project.project",
                type: "list",
                domain: [["is_template", "=", true]],
                context: {
                    form_view_ref: "lug_project.view_project_intake_form",
                },
            },
            report_all: {
                resModel: "report.project.task.user",
                type: "pivot",
                domain: [
                    ["has_template_ancestor", "=", false],
                    ["project_id.is_template", "=", false],
                ],
                context: {
                    group_by: ["project_id"],
                },
            },
            perf: {
                resModel: "report.project.task.user",
                type: "pivot",
                domain: [
                    ["has_template_ancestor", "=", false],
                    ["project_id.is_template", "=", false],
                ],
                groupBy: ["user_ids"],
                context: {
                    group_by: ["user_ids"],
                },
            },
            milestones: {
                resModel: "project.milestone",
                type: "list",
                domain: [["project_id.is_template", "=", false]],
            },
            cfg_phase: { resModel: "lug.project.phase", type: "list", context: { lug_in_shell: true } },
            cfg_work_item: { resModel: "lug.project.work.item", type: "list", context: { lug_in_shell: true } },
            cfg_intem: { resModel: "lug.intem.work.item", type: "list", context: { lug_in_shell: true } },
            types: { resModel: "lug.project.type", type: "list", context: { lug_in_shell: true } },
            // Biên bản vi phạm deadline: bấm dòng / Mới → mở form trong popup, đóng popup thì tải lại danh sách
            violation: {
                resModel: "project.deadline.violation",
                type: "list",
                selectRecord: (resId) => this._openViolation(resId),
                createRecord: () => this._openViolation(false),
            },
        };
        const base = map[this.state.active] || map.list;
        return {
            ...base,
            views: [
                [false, base.type],
                [false, "search"],
            ],
            display: { controlPanel: this.state.active !== "intake" },
            loadIrFilters: false,
            loadActionMenus: true,
            className: "o_lps_embedded_view",
        };
    }

    async _openViolation(resId) {
        await this.action.doAction(
            {
                type: "ir.actions.act_window",
                name: "Biên bản vi phạm deadline",
                res_model: "project.deadline.violation",
                res_id: resId || false,
                views: [[false, "form"]],
                target: "new",
                context: { dialog_size: "extra-large" },
            },
            { onClose: () => { this.state.viewRev = (this.state.viewRev || 0) + 1; } }
        );
    }

    async loadShellData() {
        this.state.loading = true;
        try {
            const data = await this.orm.call("project.project", "get_lug_shell_data", [], {
                project_id: this.state.filterProjectId || false,
                period: this.state.overviewPeriod || "month",
                type_id: this.state.overviewTypeId || false,
                perm_group: this.state.active === "gantt" ? "gantt" : "kpi",
            });
            this.state.appPerm = data.app_perm || { full: false, configured: false, groups: {} };
            const redirected = this._ensureAllowedActive();
            this.state.companyName = data.company_name || this.state.companyName;
            this.state.companyAddress = data.company_address || "";
            this.state.companyLogoUrl =
                data.company_logo_url || this.state.companyLogoUrl;
            this.state.userName = data.user_name || "";
            this.state.userLogin = data.user_login || "";
            this.state.userRole = data.user_role || "Người dùng";
            this.state.userInitial = data.user_initial || "U";
            this.state.avatarUrl = data.avatar_url || false;
            const g = data.greeting || {};
            this.state.greeting = {
                headline: g.headline || `Xin chào, ${this.state.userName}!`,
                today_label_full: g.today_label_full || g.today_label || "",
                primary_line: g.primary_line || "Theo dõi tiến độ và hạn các dự án.",
            };
            this.state.dashboard = { ...emptyDashboard(), ...(data.dashboard || {}) };
            if (data.dashboard?.period) {
                this.state.overviewPeriod = data.dashboard.period;
            }
            if (data.dashboard?.type_id !== undefined) {
                this.state.overviewTypeId = data.dashboard.type_id || 0;
            }
            this.state.apps = this._collectRailApps();
            if (redirected && this.state.active === "gantt") {
                this.loadShellData();
            }
            if (redirected && this.state.active === "report_all") {
                this.loadProjectReport();
            }
            if (this.state.active === "people" && !this.state.perfReport.loaded) {
                this.loadPerfReport();
            }
            if (this.state.active === "perf" && !this.state.projPerf.loaded) {
                this.loadProjPerfReport();
            }
        } catch (error) {
            console.error(error);
            this.state.dashboard = emptyDashboard();
            this.state.apps = this._collectRailApps();
        } finally {
            this.state.loading = false;
        }
    }

    _collectRailApps() {
        const apps = this.menu.getApps() || [];
        const byXml = {};
        for (const app of apps) {
            if (app?.xmlid) {
                byXml[app.xmlid] = app;
            }
        }
        return RAIL_ORDER.map((spec) => {
            const app = byXml[spec.xmlid];
            if (!app) {
                return null;
            }
            return {
                id: app.id,
                xmlid: spec.xmlid,
                name: app.name,
                actionID: app.actionID,
                icon: spec.icon,
            };
        }).filter(Boolean);
    }

    itemBadge(item) {
        if (item.badgeKey === "overdue") {
            return this.overdueCount;
        }
        if (item.badgeKey === "list") {
            return this.projectCount;
        }
        if (item.badgeKey === "archived") {
            return this.archivedCount;
        }
        return 0;
    }

    heatClass(value) {
        const n = Number(value) || 0;
        if (n >= 75) {
            return "h-red";
        }
        if (n >= 50) {
            return "h-orange";
        }
        if (n >= 25) {
            return "h-yellow";
        }
        return "h-green";
    }

    barStyle(row) {
        return `left:${row.left}%;width:${row.width}%;background:${row.color};`;
    }

    ganttMonthStyle(month) {
        const count = Math.max(Number(this.ganttCal.count) || 1, 1);
        return `width:${((Number(month.days) || 0) * 100) / count}%`;
    }

    ganttDayClass(day) {
        let cls = "";
        if (day.we) {
            cls += " is-we";
        }
        if (day.su) {
            cls += " is-sun";
        }
        if (day.t) {
            cls += " is-today";
        }
        return cls;
    }

    ganttDayStyle(day) {
        if (day.t) {
            return "background:#fef9c3;color:#854d0e;";
        }
        if (day.su) {
            return "background:#fecaca;color:#991b1b;";
        }
        if (day.we) {
            return "background:#e2e8f0;color:#64748b;";
        }
        return "";
    }

    _projectChip(projectId) {
        const n = Number(projectId) || 0;
        const mixed = ((n * 2654435761) >>> 0) % PROJECT_CHIP_COLORS.length;
        return PROJECT_CHIP_COLORS[mixed];
    }

    ganttNameRowStyle(row) {
        const taskLike = row.kind === "task" || row.kind === "milestone";
        const compact = taskLike
            ? "flex:0 0 28px;height:28px;min-height:28px;max-height:28px;"
            : "flex:0 0 32px;height:32px;min-height:32px;max-height:32px;";
        const box = "box-sizing:border-box;overflow:hidden;display:flex;align-items:center;";
        if (row.kind === "project") {
            const chip = this._projectChip(row.project_id);
            return `${compact}${box}background:${chip.bg};border:1.5px solid ${chip.bd};color:${chip.fg};font-weight:800;`;
        }
        if (row.kind === "task") {
            const color = row.color || "#3b82f6";
            return `${compact}${box}background:#fff;border:1px solid ${color};`;
        }
        return compact + box;
    }

    ganttTrackStyle(row) {
        if (row.kind === "task" || row.kind === "milestone") {
            return "flex:0 0 28px;height:28px;min-height:28px;max-height:28px;";
        }
        return "flex:0 0 32px;height:32px;min-height:32px;max-height:32px;";
    }

    ganttBarStyle(row) {
        const count = Math.max(Number(this.ganttCal.count) || 1, 1);
        const left = ((Number(row.start) || 0) * 100) / count;
        const width = (Math.max(Number(row.span) || 1, 1) * 100) / count;
        const color = row.color || (row.kind === "task" ? "#3b82f6" : "#334155");
        return `left:${left}%;width:${width}%;background:${color};`;
    }

    ganttLabelStyle(row) {
        const count = Math.max(Number(this.ganttCal.count) || 1, 1);
        const left =
            (((Number(row.start) || 0) + Math.max(Number(row.span) || 1, 1)) * 100) / count;
        return `left:calc(${left}% + 6px);`;
    }

    ganttMsStyle(ms) {
        const count = Math.max(Number(this.ganttCal.count) || 1, 1);
        return `left:${(((Number(ms) || 0) + 0.5) * 100) / count}%`;
    }

    isGanttCollapsed(projectId) {
        return Boolean(this.state.ganttCollapsed[projectId]);
    }

    toggleGanttGroup(projectId) {
        this.state.ganttCollapsed[projectId] = !this.state.ganttCollapsed[projectId];
    }

    toggleProjectFilter() {
        this.state.filterOpen = !this.state.filterOpen;
        if (!this.state.filterOpen) {
            this.state.filterQuery = "";
        }
    }

    onFilterSearch(ev) {
        this.state.filterQuery = ev.target.value || "";
    }

    onProjectFilterChange(projectId) {
        if (this.env.bus) {
            this.env.bus.trigger("LUG_PROJECT_FILTER", { project_id: projectId || false });
        }
    }

    async selectProjectFilter(projectId) {
        const nextId = projectId || 0;
        this.state.filterProjectId = nextId;
        this.state.filterOpen = false;
        this.state.filterQuery = "";
        this.state.ganttCollapsed = {};
        this.onProjectFilterChange(nextId);
        await this.loadShellData();
    }

    onGanttRowClick(row) {
        if (row.kind === "task") {
            this.openTask(row.res_id, row.model);
            return;
        }
        this.openProject(row.project_id || row.res_id);
    }

    async onOverviewPeriodChange(ev) {
        this.state.overviewPeriod = ev.target.value || "month";
        await this.loadShellData();
    }

    async onOverviewTypeChange(ev) {
        this.state.overviewTypeId = Number(ev.target.value) || 0;
        this.state.overviewProjectId = "";
        this.state.typeGridLimit = 8;
        await this.loadShellData();
    }

    _downloadBase64Excel(b64, filename) {
        const link = document.createElement("a");
        link.href = `data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,${b64}`;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
    }

    async exportOverview() {
        this.state.overviewExporting = true;
        try {
            const result = await this.orm.call("project.project", "export_lug_overview_xlsx", [], {
                period: this.state.overviewPeriod || "month",
                type_id: this.state.overviewTypeId || false,
            });
            if (!result?.file_base64) {
                this.notification.add("Không có dữ liệu để xuất.", { type: "warning" });
                return;
            }
            this._downloadBase64Excel(result.file_base64, result.filename || "bao_cao_tong_quan.xlsx");
        } catch (error) {
            console.error(error);
            this.notification.add("Xuất báo cáo thất bại.", { type: "danger" });
        } finally {
            this.state.overviewExporting = false;
        }
    }

    _ensureRailVisible() {
        // Always restore full SATACO rail — collapsed/narrow (72px) looks "missing".
        try {
            window.localStorage.setItem(RAIL_COLLAPSED_KEY, "0");
            window.localStorage.setItem(RAIL_WIDTH_KEY, String(RAIL_WIDTH_DEFAULT));
        } catch (_e) {
            /* ignore */
        }
        this.state.railCollapsed = false;
        this.state.railWidth = RAIL_WIDTH_DEFAULT;
    }

    _fixShellFlexLayout() {
        // DOM-level fix: stale bundle CSS once set .o_lps_shell to row (topbar = tall purple column).
        const root = this.el || document.querySelector(".o_lug_project_shell");
        if (!root) {
            return;
        }
        const shell = root.querySelector(".o_lps_shell");
        const body = root.querySelector(".o_lps_body");
        const topbar = root.querySelector(".o_lps_topbar");
        if (shell) {
            shell.style.setProperty("display", "flex", "important");
            shell.style.setProperty("flex-direction", "column", "important");
            shell.style.setProperty("flex", "1 1 auto", "important");
            shell.style.setProperty("min-height", "0", "important");
            shell.style.setProperty("height", "100%", "important");
            shell.style.setProperty("width", "100%", "important");
            shell.style.setProperty("overflow", "hidden", "important");
        }
        if (body) {
            body.style.setProperty("display", "flex", "important");
            body.style.setProperty("flex-direction", "row", "important");
            body.style.setProperty("flex", "1 1 auto", "important");
            body.style.setProperty("min-height", "0", "important");
            body.style.setProperty("align-items", "stretch", "important");
        }
        if (topbar) {
            topbar.style.setProperty("display", "flex", "important");
            topbar.style.setProperty("flex-direction", "row", "important");
            topbar.style.setProperty("flex-shrink", "0", "important");
            topbar.style.setProperty("width", "100%", "important");
            topbar.style.setProperty("min-height", "52px", "important");
            topbar.style.setProperty("max-height", "64px", "important");
        }
    }

    _injectCriticalShellCss() {
        // Drop any older critical style tags that forced shell into row.
        for (const oldId of ["lug-shell-critical-css", "lug-shell-critical-css-v1", "lug-shell-critical-css-v2"]) {
            document.getElementById(oldId)?.remove();
        }
        const id = "lug-shell-critical-css-v3";
        let style = document.getElementById(id);
        if (!style) {
            style = document.createElement("style");
            style.id = id;
            document.head.appendChild(style);
        }
        style.textContent = `
body.o_lug_shell_active .o_action_manager { flex: 1 1 auto !important; min-height: 0 !important; }
.o_action_manager > .o_lug_project_shell.o_action,
.o_lug_project_shell {
  display: flex !important;
  flex-direction: column !important;
  height: 100% !important;
  min-height: 0 !important;
  overflow: hidden !important;
  background: #f1f5f9 !important;
}
.o_lug_project_shell > .o_lps_shell {
  display: flex !important;
  flex-direction: column !important;
  flex: 1 1 auto !important;
  min-height: 0 !important;
  height: 100% !important;
  width: 100% !important;
  overflow: hidden !important;
}
.o_lug_project_shell .o_lps_body {
  display: flex !important;
  flex-direction: row !important;
  flex: 1 1 auto !important;
  min-height: 0 !important;
  height: 100% !important;
  overflow: hidden !important;
  align-items: stretch !important;
}
.o_lug_project_shell .o_lps_topbar {
  display: flex !important;
  flex-direction: row !important;
  flex-shrink: 0 !important;
  width: 100% !important;
  min-height: 52px !important;
  max-height: 64px !important;
  background: linear-gradient(90deg, #4c1d95 0%, #5b21b6 55%, #6d28d9 100%) !important;
  color: #fff !important;
}
.o_lug_project_shell .o_lps_rail {
  display: flex !important;
  flex-direction: column !important;
  flex-shrink: 0 !important;
  min-width: ${RAIL_WIDTH_COLLAPSED}px !important;
  background: linear-gradient(180deg, #2e1065 0%, #3b0764 100%) !important;
  color: #ede9fe !important;
  overflow: visible !important;
}
.o_lug_project_shell .o_lps_content {
  flex: 1 1 auto !important;
  min-height: 0 !important;
  min-width: 0 !important;
  overflow: hidden !important;
  position: relative !important;
}
`;
    }

    _injectOverviewScrollCss() {
        const id = "lug-overview-scroll-css";
        let style = document.getElementById(id);
        if (!style) {
            style = document.createElement("style");
            style.id = id;
            document.head.appendChild(style);
        }
        style.textContent = `
.o_lug_project_shell .o_lps_content { position: relative !important; overflow: hidden !important; min-height: 0 !important; }
.o_lug_project_shell .o_lps_scroll {
  position: absolute !important;
  top: 0 !important; right: 0 !important; bottom: 0 !important; left: 0 !important;
  overflow-y: auto !important;
  overflow-x: hidden !important;
  overscroll-behavior: contain !important;
  -webkit-overflow-scrolling: touch !important;
}
@media (min-width: 900px) and (pointer: fine) {
  .o_lug_project_shell .o_lps_scroll {
    overflow-y: scroll !important;
    padding-right: 4px !important;
    scrollbar-gutter: stable both-edges;
    scrollbar-width: auto !important;
    scrollbar-color: #4c1d95 #c4b5fd !important;
  }
  .o_lug_project_shell .o_lps_scroll::-webkit-scrollbar { width: 14px !important; background: #e2e8f0 !important; }
  .o_lug_project_shell .o_lps_scroll::-webkit-scrollbar-track {
    background: #f1f5f9 !important;
    border-left: 1px solid #e2e8f0 !important;
  }
  .o_lug_project_shell .o_lps_scroll::-webkit-scrollbar-thumb {
    background: #94a3b8 !important;
    border-radius: 7px !important;
    border: 3px solid #f1f5f9 !important;
    min-height: 48px !important;
  }
  .o_lug_project_shell .o_lps_scroll::-webkit-scrollbar-thumb:hover { background: #64748b !important; }
}
.o_lug_project_shell .o_lps_overview { padding-bottom: 72px !important; box-sizing: border-box !important; }
.o_lug_project_shell .o_lps_scroll_spacer { height: 48px; width: 100%; }
.o_lug_project_shell .o_lps_scroll_controls {
  position: absolute !important;
  right: 22px !important;
  bottom: 18px !important;
  z-index: 40 !important;
  display: flex !important;
  flex-direction: column !important;
  gap: 6px !important;
}
.o_lug_project_shell .o_lps_scroll_btn {
  width: 36px !important;
  height: 36px !important;
  border: 0 !important;
  border-radius: 10px !important;
  background: #0071ec !important;
  color: #fff !important;
  font-size: 14px !important;
  font-weight: 700 !important;
  line-height: 36px !important;
  text-align: center !important;
  box-shadow: 0 8px 18px rgba(0, 113, 236, 0.28) !important;
  cursor: pointer !important;
}
.o_lug_project_shell .o_lps_scroll_btn:hover { background: #0062ce !important; }
`;
    }

    _lockOverviewScrollPane() {
        if (this.state.active !== "kpi") {
            return;
        }
        const el = this.overviewScrollRef?.el || this.el?.querySelector?.(".o_lps_scroll");
        if (!el) {
            return;
        }
        const isMobile = this.state.isMobile || window.innerWidth < MOBILE_BREAKPOINT;
        el.style.setProperty("position", "absolute", "important");
        el.style.setProperty("top", "0", "important");
        el.style.setProperty("right", "0", "important");
        el.style.setProperty("bottom", "0", "important");
        el.style.setProperty("left", "0", "important");
        el.style.setProperty("overflow-y", isMobile ? "auto" : "scroll", "important");
        el.style.setProperty("overflow-x", "hidden", "important");

        const overview = el.querySelector(".o_lps_overview");
        if (overview) {
            if (isMobile) {
                overview.style.removeProperty("min-height");
                overview.style.setProperty("padding-bottom", "calc(96px + env(safe-area-inset-bottom, 0px))", "important");
            } else {
                const need = Math.max(overview.scrollHeight, el.clientHeight + 220);
                overview.style.setProperty("min-height", `${need}px`, "important");
                overview.style.setProperty("padding-bottom", "72px", "important");
            }
        }
    }

    scrollOverviewUp() {
        const el = this.overviewScrollRef?.el;
        if (!el) {
            return;
        }
        el.scrollTop = Math.max(0, el.scrollTop - 280);
    }

    scrollOverviewDown() {
        const el = this.overviewScrollRef?.el;
        if (!el) {
            return;
        }
        el.scrollTop = Math.min(el.scrollHeight - el.clientHeight, el.scrollTop + 280);
    }

    _makeChart(canvas, config) {
        if (!canvas || typeof Chart === "undefined") {
            return null;
        }
        try {
            const existing = typeof Chart.getChart === "function" ? Chart.getChart(canvas) : null;
            if (existing) {
                existing.destroy();
            }
            return new Chart(canvas, config);
        } catch (error) {
            console.error("Lug chart create failed", error);
            return null;
        }
    }

    async renderCharts() {
        this.destroyCharts();
        const isReport = this.isReportAll && !this.state.report.loading;
        if (this.state.loading || (this.state.active !== "kpi" && !isReport)) {
            return;
        }
        try {
            if (typeof Chart === "undefined") {
                await loadBundle("web.chartjs_lib");
            }
        } catch (error) {
            console.error("Không tải được Chart.js", error);
            return;
        }
        if (typeof Chart === "undefined") {
            return;
        }
        if (isReport) {
            this._renderReportCharts();
            return;
        }
        const staff = this.overviewStaff;
        if (this.staffRef.el && staff.length) {
            this.staffChart = this._makeChart(this.staffRef.el, {
                type: "bar",
                data: {
                    labels: staff.map((row) => row.name),
                    datasets: [
                        {
                            label: "Số lượng dự án",
                            data: staff.map((row) => row.value),
                            backgroundColor: "#7c3aed",
                            borderRadius: 8,
                        },
                    ],
                },
                options: {
                    indexAxis: "y",
                    responsive: true,
                    maintainAspectRatio: false,
                    animation: false,
                    plugins: { legend: { display: false } },
                    scales: {
                        x: { grid: { display: false }, ticks: { precision: 0 } },
                        y: { grid: { display: false } },
                    },
                },
            });
        }
        const months = this.overviewMonths;
        if (this.trendRef.el && months.length) {
            this.trendChart = this._makeChart(this.trendRef.el, {
                type: "line",
                data: {
                    labels: months.map((m) => m.label),
                    datasets: [
                        {
                            label: "Mới tạo",
                            data: months.map((m) => m.created || m.ongoing || 0),
                            borderColor: "#3b82f6",
                            backgroundColor: "rgba(59, 130, 246, 0.12)",
                            fill: true,
                            tension: 0.4,
                        },
                        {
                            label: "Hoàn thành",
                            data: months.map((m) => m.done || 0),
                            borderColor: "#10b981",
                            tension: 0.4,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    animation: false,
                    plugins: { legend: { position: "bottom" } },
                    scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
                },
            });
        }
        const costs = this.overviewCosts;
        if (this.costRef.el && costs.length) {
            this.costChart = this._makeChart(this.costRef.el, {
                type: "bar",
                data: {
                    labels: costs.map((row) => row.name),
                    datasets: [
                        {
                            label: "Chi phí (Triệu VNĐ)",
                            data: costs.map((row) => row.value),
                            backgroundColor: "#10b981",
                            borderRadius: 8,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    animation: false,
                    plugins: { legend: { display: false } },
                    scales: {
                        x: { grid: { display: false } },
                        y: { beginAtZero: true },
                    },
                },
            });
        }
        const perf = this.overviewPerf;
        if (this.perfRef.el && perf.length) {
            this.perfChart = this._makeChart(this.perfRef.el, {
                type: "doughnut",
                data: {
                    labels: perf.map((row) => row.label),
                    datasets: [
                        {
                            data: perf.map((row) => row.count),
                            backgroundColor: perf.map((row) => row.color),
                            borderWidth: 2,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    animation: false,
                    cutout: "70%",
                    plugins: { legend: { position: "bottom" } },
                },
            });
        }
    }

    destroyCharts() {
        for (const chart of this.reportCharts || []) {
            try {
                chart?.destroy();
            } catch (_e) {
                // canvas may already be detached by OWL
            }
        }
        this.reportCharts = [];
        for (const key of ["staffChart", "trendChart", "costChart", "perfChart"]) {
            if (this[key]) {
                try {
                    this[key].destroy();
                } catch (_e) {
                    // canvas may already be detached by OWL
                }
                this[key] = null;
            }
        }
    }

    openExportModal() {
        this.state.showExportModal = true;
    }

    closeExportModal() {
        this.state.showExportModal = false;
    }

    async exportTimelineProjects(projectIds) {
        try {
            const result = await this.orm.call("project.project", "export_lug_timeline_xlsx", [], {
                project_ids: projectIds,
            });
            if (result && result.file_base64) {
                this._downloadBase64Excel(
                    result.file_base64,
                    result.filename || "bao_cao_tien_do_thi_cong.xlsx"
                );
                this.notification.add("Xuất báo cáo tiến độ thành công.", { type: "success" });
            }
        } catch (error) {
            this.notification.add(
                error?.data?.message || error?.message || "Xuất báo cáo thất bại.",
                { type: "danger" }
            );
            throw error;
        }
    }

    async setActive(code) {
        this.closeMobileMenu();
        if (code === "export_report") {
            if (!this.hasPerm("export_report", "export") && !this.hasPerm("export_report", "view")) {
                this.notification.add("Bạn không có quyền xuất báo cáo.", { type: "warning" });
                return;
            }
            this.openExportModal();
            return;
        }
        if (code === "intake") {
            if (!this.hasPerm("intake", "others")) {
                this.notification.add("Bạn không có quyền thêm mới dự án.", { type: "warning" });
                return;
            }
        } else if (!this.hasPerm(code)) {
            this.notification.add("Bạn không có quyền xem mục này.", { type: "warning" });
            return;
        }
        if (code === "contacts") {
            await this.openContacts();
            return;
        }
        // Giai đoạn / Công việc dự án / Loại dự án: mở ngay trong khung, giữ thanh sidebar (xem viewProps).
        const cfgNotes = {
            cfg_status: "Trạng thái công việc: Chưa bắt đầu, Đang thực hiện, Chờ duyệt, Hoàn thành, Hủy.",
            cfg_priority: "Mức độ ưu tiên nằm trên từng dự án (Cao / Trung bình / Thấp).",
        };
        if (cfgNotes[code]) {
            this.notification.add(cfgNotes[code], { type: "info" });
            return;
        }
        this.state.viewError = "";
        const prev = this.state.active;
        this.state.active = code;
        const scopeSwitch =
            ["kpi", "gantt"].includes(code) &&
            prev !== code &&
            this.hasPerm("kpi", "others") !== this.hasPerm("gantt", "others");
        if (scopeSwitch) {
            await this.loadShellData();
        }
        if (code === "report_all") {
            await this.loadProjectReport();
        }
        if (code === "people") {
            await this.loadPerfReport();
        }
        if (code === "perf") {
            await this.loadProjPerfReport();
        }
    }

    _applyAccessData(data) {
        this.state.access.can_edit = Boolean(data?.can_edit);
        this.state.access.note = data?.note || "";
        this.state.access.roles = data?.roles || [];
        this.state.access.candidates = data?.candidates || [];
        const stillPickable = this.state.access.candidates.some(
            (u) => u.id === this.state.access.pickUserId
        );
        if (!stillPickable) {
            this.state.access.pickUserId = this.state.access.candidates[0]?.id || 0;
        }
    }

    async loadAccessData() {
        this.state.access.loading = true;
        try {
            const data = await this.orm.call(
                "project.project",
                "get_lug_project_access_data",
                []
            );
            this._applyAccessData(data);
        } catch (error) {
            console.error(error);
            this.notification.add(
                error?.data?.message || error?.message || "Không tải được phân quyền.",
                { type: "danger" }
            );
            this._applyAccessData({
                can_edit: false,
                note: "",
                roles: [],
                candidates: [],
            });
        } finally {
            this.state.access.loading = false;
        }
    }

    onAccessPickUser(ev) {
        this.state.access.pickUserId = Number(ev.target.value) || 0;
    }

    onAccessPickRole(ev) {
        this.state.access.pickRole = ev.target.value || "user";
    }

    async addAccessUser() {
        const userId = this.state.access.pickUserId;
        const role = this.state.access.pickRole;
        if (!userId) {
            this.notification.add("Chọn người dùng cần thêm.", { type: "warning" });
            return;
        }
        await this.setAccessRole(userId, role);
    }

    async setAccessRole(userId, role) {
        if (!this.state.access.can_edit || this.state.access.saving) {
            return;
        }
        this.state.access.saving = true;
        try {
            const data = await this.orm.call(
                "project.project",
                "lug_set_project_access_role",
                [userId, role]
            );
            this._applyAccessData(data);
            this.notification.add("Đã cập nhật phân quyền dự án.", { type: "success" });
        } catch (error) {
            console.error(error);
            this.notification.add(
                error?.data?.message || error?.message || "Không cập nhật được phân quyền.",
                { type: "danger" }
            );
        } finally {
            this.state.access.saving = false;
        }
    }

    async afterIntakeSave() {
        await this.setActive("list");
        this.loadShellData();
    }

    onSearch(ev) {
        this.state.query = ev.target.value;
    }

    onKpiClick(key) {
        if (key === "overdue") {
            this.setActive("overdue");
        } else if (key === "ongoing") {
            this.setActive("list");
        } else if (key === "done" || key === "total") {
            this.setActive("list");
        }
    }

    pieColor(index) {
        const status = this.state.dashboard.status || [];
        return status[index]?.color || STATUS_PIE_COLORS[index % STATUS_PIE_COLORS.length];
    }

    deltaClass(delta) {
        if (delta > 0) {
            return "is-up";
        }
        if (delta < 0) {
            return "is-down";
        }
        return "is-flat";
    }

    deltaText(delta) {
        const n = Number(delta) || 0;
        const sign = n > 0 ? "+" : "";
        return `${sign}${n}% vs tháng trước`;
    }

    copyDashboardTitle() {
        const title = this.state.dashboard.featured_title || "Báo cáo KPI dự án";
        if (navigator.clipboard?.writeText) {
            navigator.clipboard.writeText(title);
        }
    }

    formatPct(value) {
        const n = Number(value) || 0;
        return `${n.toFixed(2)}%`;
    }

    async viewGanttForProject(projectId) {
        this.state.filterProjectId = projectId || false;
        this.state.active = "gantt";
        await this.loadShellData();
    }

    async openProject(projectId) {
        if (!projectId) {
            return;
        }
        await this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "project.project",
            res_id: projectId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    async openTask(taskId, model = "project.task") {
        if (!taskId) {
            return;
        }
        if (model === "project.stage.task") {
            try {
                const act = await this.orm.call("project.stage.task", "action_open_popup", [[taskId]]);
                if (act) {
                    await this.action.doAction(act, {
                        onClose: async () => {
                            await this.loadShellData();
                        },
                    });
                    return;
                }
            } catch (e) {
                // fallback to form view if popup fails
            }
        }
        await this.action.doAction({
            type: "ir.actions.act_window",
            res_model: model || "project.task",
            res_id: taskId,
            views: [[false, "form"]],
            target: model === "project.stage.task" ? "new" : "current",
        });
    }

    async goHome() {
        window.location.href = "/odoo/app-center";
    }

    async openApp(app) {
        try {
            const menu = this.menu.getMenu(app.id) || app;
            if (menu?.actionID || app.actionID) {
                await this.menu.selectMenu(menu.actionID ? menu : app.id);
                return;
            }
        } catch (error) {
            console.error(error);
        }
    }

    async openContacts() {
        try {
            await this.action.doAction("contacts.action_contacts");
        } catch (_e) {
            await this.action.doAction("base.action_partner_form");
        }
    }

    toggleRail() {
        this.state.railCollapsed = !this.state.railCollapsed;
        try {
            window.localStorage.setItem(
                RAIL_COLLAPSED_KEY,
                this.state.railCollapsed ? "1" : "0"
            );
        } catch (_e) {
            /* ignore */
        }
    }

    stopPointer(ev) {
        ev.stopPropagation();
    }

    closeMobileMenu() {
        if (this.state.mobileMenuOpen) {
            this.state.mobileMenuOpen = false;
        }
    }

    toggleSidebar() {
        if (this.state.isMobile) {
            this.state.mobileMenuOpen = !this.state.mobileMenuOpen;
            return;
        }
        this.state.sidebarCollapsed = !this.state.sidebarCollapsed;
        try {
            window.localStorage.setItem(
                SIDEBAR_COLLAPSED_KEY,
                this.state.sidebarCollapsed ? "1" : "0"
            );
        } catch (_e) {
            /* ignore */
        }
    }

    persistRailWidth(width) {
        const next = Math.min(RAIL_WIDTH_MAX, Math.max(RAIL_WIDTH_MIN, Math.round(width)));
        this.state.railWidth = next;
        try {
            window.localStorage.setItem(RAIL_WIDTH_KEY, String(next));
        } catch (_e) {
            /* ignore */
        }
        return next;
    }

    resetRailWidth() {
        this.persistRailWidth(RAIL_WIDTH_DEFAULT);
    }

    onRailResizeStart(ev) {
        if (ev.button !== 0) {
            return;
        }
        if (this.state.railCollapsed) {
            this.toggleRail();
            return;
        }
        ev.preventDefault();
        this._stopSidebarResize();
        const startX = ev.clientX;
        const startWidth = this.state.railWidth;
        this.state.railResizing = true;
        document.body.classList.add("o_lps_sidebar_resizing");
        try {
            ev.currentTarget.setPointerCapture(ev.pointerId);
        } catch (_e) {
            /* ignore */
        }
        const onMove = (e) => {
            this.state.railWidth = Math.min(
                RAIL_WIDTH_MAX,
                Math.max(RAIL_WIDTH_MIN, Math.round(startWidth + (e.clientX - startX)))
            );
        };
        const onUp = () => {
            this.persistRailWidth(this.state.railWidth);
            this._stopSidebarResize();
        };
        this._sidebarResize = { onMove, onUp };
        window.addEventListener("pointermove", onMove);
        window.addEventListener("pointerup", onUp);
        window.addEventListener("pointercancel", onUp);
    }

    persistSidebarWidth(width) {
        const next = Math.min(SIDEBAR_WIDTH_MAX, Math.max(SIDEBAR_WIDTH_MIN, Math.round(width)));
        this.state.sidebarWidth = next;
        try {
            window.localStorage.setItem(SIDEBAR_WIDTH_KEY, String(next));
        } catch (_e) {
            /* ignore */
        }
        return next;
    }

    resetSidebarWidth() {
        if (this.state.sidebarCollapsed) {
            return;
        }
        this.persistSidebarWidth(SIDEBAR_WIDTH_DEFAULT);
    }

    onSidebarResizeStart(ev) {
        if (ev.button !== 0) {
            return;
        }
        if (this.state.sidebarCollapsed) {
            this.toggleSidebar();
            return;
        }
        ev.preventDefault();
        this._stopSidebarResize();
        const startX = ev.clientX;
        const startWidth = this.state.sidebarWidth;
        this.state.sidebarResizing = true;
        document.body.classList.add("o_lps_sidebar_resizing");
        try {
            ev.currentTarget.setPointerCapture(ev.pointerId);
        } catch (_e) {
            /* ignore */
        }
        const onMove = (e) => {
            const next = startWidth + (e.clientX - startX);
            this.state.sidebarWidth = Math.min(
                SIDEBAR_WIDTH_MAX,
                Math.max(SIDEBAR_WIDTH_MIN, Math.round(next))
            );
        };
        const onUp = () => {
            this.persistSidebarWidth(this.state.sidebarWidth);
            this._stopSidebarResize();
        };
        this._sidebarResize = { onMove, onUp };
        window.addEventListener("pointermove", onMove);
        window.addEventListener("pointerup", onUp);
        window.addEventListener("pointercancel", onUp);
    }

    _stopSidebarResize() {
        if (this._sidebarResize) {
            window.removeEventListener("pointermove", this._sidebarResize.onMove);
            window.removeEventListener("pointerup", this._sidebarResize.onUp);
            window.removeEventListener("pointercancel", this._sidebarResize.onUp);
            this._sidebarResize = null;
        }
        this.state.sidebarResizing = false;
        this.state.railResizing = false;
        document.body.classList.remove("o_lps_sidebar_resizing");
    }
}

registry.category("actions").add("lug_project_shell", LugProjectShell, { force: true });
