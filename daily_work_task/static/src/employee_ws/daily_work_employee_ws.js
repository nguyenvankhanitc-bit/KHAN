/** @odoo-module **/
/* cache-bust 19.0.1.39.22 */

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Component, onMounted, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { _t } from "@web/core/l10n/translation";
import { DailyWorkAppShell } from "@daily_work_task/shell/daily_work_app_shell";

const SIDEBAR_STORAGE_KEY = "daily_work_task.employee_ws.sidebarWidth";
const SIDEBAR_MIN = 240;
const SIDEBAR_MAX = 520;
const SIDEBAR_DEFAULT = 300;

function currentYearMonth() {
    const now = new Date();
    return { year: now.getFullYear(), month: now.getMonth() + 1 };
}

/** ISO yyyy-mm-dd → dd/mm/yy */
function isoToDmy(iso) {
    if (!iso) {
        return "";
    }
    const m = String(iso).trim().match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!m) {
        return String(iso).trim();
    }
    return `${m[3]}/${m[2]}/${m[1].slice(-2)}`;
}

/** ISO yyyy-mm-dd → dd/mm/yyyy (hiển thị form) */
function isoToDmyFull(iso) {
    if (!iso) {
        return "";
    }
    const m = String(iso).trim().match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!m) {
        return String(iso).trim();
    }
    return `${m[3]}/${m[2]}/${m[1]}`;
}

/** Chuẩn hóa mọi kiểu nhập về ISO yyyy-mm-dd */
function toIsoDate(text) {
    const s = String(text || "").trim();
    if (!s) {
        return "";
    }
    if (/^\d{4}-\d{2}-\d{2}$/.test(s)) {
        return s;
    }
    return dmyToIso(s) || "";
}

/** dd/mm/yy | dd/mm/yyyy | yyyy-mm-dd → ISO, hoặc null nếu sai */
function dmyToIso(text) {
    const s = String(text || "").trim();
    if (!s) {
        return "";
    }
    if (/^\d{4}-\d{2}-\d{2}$/.test(s)) {
        return s;
    }
    const m = s.match(/^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})$/);
    if (!m) {
        return null;
    }
    const d = parseInt(m[1], 10);
    const mo = parseInt(m[2], 10);
    let y = parseInt(m[3], 10);
    if (String(m[3]).length === 2) {
        y += y <= 69 ? 2000 : 1900;
    }
    if (mo < 1 || mo > 12 || d < 1 || d > 31) {
        return null;
    }
    const dt = new Date(y, mo - 1, d);
    if (dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d) {
        return null;
    }
    return `${y}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

export class DailyWorkEmployeeWs extends Component {
    static template = "daily_work_task.DailyWorkEmployeeWs";
    static components = { DailyWorkAppShell };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.action = useService("action");
        this.layoutRef = useRef("layout");
        this.chatBodyRef = useRef("chatBody");
        this.rootRef = useRef("root");
        this.pinRef = useRef("pin");
        this._onPointerMove = this._onPointerMove.bind(this);
        this._onPointerUp = this._onPointerUp.bind(this);
        this._syncPinHeight = this._syncPinHeight.bind(this);
        const focusBoard = Boolean(
            this.props.action?.context?.daily_work_focus_board
            || this.props.action?.context?.daily_work_focus_today
            || this.props.action?.tag === "daily_work_today"
        );
        this._focusBoardOnOpen = focusBoard;
        const ym = currentYearMonth();
        const initialForm = this.emptyForm();
        this.state = useState({
            loading: true,
            saving: false,
            exporting: false,
            employee: false,
            tasks: [],
            states: [],
            priorities: [],
            message: false,
            dateFrom: "",
            dateTo: "",
            form: initialForm,
            formDateText: {
                assign_date: isoToDmyFull(initialForm.assign_date),
                deadline: isoToDmyFull(initialForm.deadline),
            },
            editingTaskId: false,
            sidebarWidth: this._loadSidebarWidth(),
            resizing: false,
            monthYear: ym.year,
            monthMonth: ym.month,
            monthLoading: false,
            monthKpi: {
                total: 0,
                done: 0,
                in_progress: 0,
                not_started: 0,
                overdue: 0,
                duration_minutes: 0,
                duration_hours: 0,
            },
            monthRows: [],
            monthMessage: false,
            workGroups: [],
            // Ô chọn Tên công việc hạng mục (cha / con, có ô tích)
            wgPicker: { open: false, query: "", cat: "", expanded: {} },
            totalDurationMinutes: 0,
            totalDurationHours: 0,
            completionPercentAvg: 0,
            showMyList: true,
            showTaskForm: false,
            // Bộ lọc bảng Danh sách việc của tôi (giống mẫu Quản lý công việc)
            listFilter: { q: "", cat: "", state: "", time: "" },
            isPhone: false,
            phoneMenuOpen: false,
            detailTask: false,
            listChip: "all",
            boardChip: "all",
            boardGroups: {
                today: true,
                overdue: true,
                doing: true,
                done: true,
            },
            doneTasks: [],
            doneCount: 0,
            activeTab: focusBoard ? "board" : "tasks",
            calendarLoading: false,
            calendarTasks: [],
            calendarGridFrom: "",
            calendarGridTo: "",
            calendarRangeFrom: "",
            calendarRangeTo: "",
            calendarMonthLabel: "",
            calendarMessage: false,
            chat: {
                open: false,
                loading: false,
                sending: false,
                taskId: 0,
                taskName: "",
                assigneeName: "",
                messages: [],
                draft: "",
            },
            recurringItems: [],
            recurringForm: this.emptyRecurringForm(),
            editingRecurringId: false,
            recurringSaving: false,
            recurrenceTypes: [
                { value: "daily", label: "Hằng ngày" },
                { value: "weekly", label: "Theo tuần" },
                { value: "monthly", label: "Theo tháng" },
                { value: "yearly", label: "Cố định ngày" },
            ],
            recurringFilters: {
                query: "",
                work_group_id: "",
                priority: "",
                active: "",
            },
            recurringPage: 1,
            recurringPageSize: 10,
            recurringSectionOpen: true,
            recurringListOpen: true,
            recurringFormOpen: true,
            workGroupFilterMenuOpen: false,
            workGroupFormMenuOpen: false,
            monthSectionOpen: true,
            monthTableOpen: true,
            monthCollapsedGroups: {},
            weekdays: [
                { value: 0, label: "Thứ 2" },
                { value: 1, label: "Thứ 3" },
                { value: 2, label: "Thứ 4" },
                { value: 3, label: "Thứ 5" },
                { value: 4, label: "Thứ 6" },
                { value: 5, label: "Thứ 7" },
                { value: 6, label: "Chủ nhật" },
            ],
            years: this._buildYears(ym.year),
            months: [
                { value: 1, label: "Tháng 1" },
                { value: 2, label: "Tháng 2" },
                { value: 3, label: "Tháng 3" },
                { value: 4, label: "Tháng 4" },
                { value: 5, label: "Tháng 5" },
                { value: 6, label: "Tháng 6" },
                { value: 7, label: "Tháng 7" },
                { value: 8, label: "Tháng 8" },
                { value: 9, label: "Tháng 9" },
                { value: 10, label: "Tháng 10" },
                { value: 11, label: "Tháng 11" },
                { value: 12, label: "Tháng 12" },
            ],
            datePicker: {
                open: false,
                field: null,
                year: ym.year,
                month: ym.month,
                top: 0,
                left: 0,
            },
        });
        // Quyền các tab mở trang khác (giống menu bên trái): Giao việc / Xem CV NV / Checklist CV team
        this.navAccess = { canAssign: false, canViewOthers: false, canViewChecklist: false, todayCount: 0 };
        // Thảo luận realtime qua bus (không qua email)
        this.busService = useService("bus_service");
        this._discussionBusCb = (payload) => this._onDiscussionBus(payload);
        this.busService.subscribe("daily_task/discussion", this._discussionBusCb);
        onWillUnmount(() => this.busService.unsubscribe("daily_task/discussion", this._discussionBusCb));
        onWillStart(async () => {
            await this.load();
            await this.loadRecurring();
            await this.loadMonthlySummary();
            try {
                const ctx = await this.orm.call("daily.task.dashboard", "get_nav_shell_context", []);
                const opts = ctx?.options || {};
                this.navAccess = {
                    canAssign: Boolean(opts.can_assign),
                    canViewOthers: Boolean(opts.can_view_others),
                    canViewChecklist: Boolean(opts.can_view_checklist),
                    // Số việc hôm nay (badge đỏ, giống menu cũ)
                    todayCount: Number(ctx?.kpi?.today || 0),
                };
            } catch {
                /* không có quyền → ẩn tab */
            }
        });
        this._syncPhoneMode = this._syncPhoneMode.bind(this);
        this._onDatePickerOutside = this._onDatePickerOutside.bind(this);
        onMounted(() => {
            window.addEventListener("pointermove", this._onPointerMove);
            window.addEventListener("pointerup", this._onPointerUp);
            window.addEventListener("resize", this._syncPhoneMode);
            window.visualViewport?.addEventListener("resize", this._syncPhoneMode);
            this._syncPhoneMode();
            if (this.pinRef.el && typeof ResizeObserver !== "undefined") {
                this._pinRo = new ResizeObserver(this._syncPinHeight);
                this._pinRo.observe(this.pinRef.el);
            }
            if (this._focusBoardOnOpen) {
                this.state.activeTab = "board";
                requestAnimationFrame(() => {
                    const el = this.el?.querySelector?.(".o_ews_status_today")
                        || document.querySelector(".o_ews_status_today");
                    el?.scrollIntoView?.({
                        behavior: "smooth",
                        block: "nearest",
                        inline: "start",
                    });
                });
            }
        });
        onWillUnmount(() => {
            this.closeDatePicker();
            window.removeEventListener("pointermove", this._onPointerMove);
            window.removeEventListener("pointerup", this._onPointerUp);
            window.removeEventListener("resize", this._syncPhoneMode);
            window.visualViewport?.removeEventListener("resize", this._syncPhoneMode);
            this._pinRo?.disconnect();
            document.body.classList.remove("o_ews_resizing");
        });
    }

    _syncPhoneMode() {
        const w = typeof window === "undefined"
            ? 1200
            : (window.visualViewport?.width || window.innerWidth || 1200);
        this.state.isPhone = w <= 1024;
        this._syncPinHeight();
    }

    onFormPanelClick(ev) {
        if (this.state.isPhone && this.state.showTaskForm && ev.target === ev.currentTarget) {
            this.closeMobileForm();
        }
    }

    _syncPinHeight() {
        const root = this.rootRef.el;
        const pin = this.pinRef.el;
        if (!root || !pin) {
            return;
        }
        root.style.setProperty("--ews-pin-h", `${pin.offsetHeight}px`);
    }

    get layoutStyle() {
        return "";
    }

    toggleMyList() {
        this.state.showMyList = !this.state.showMyList;
    }

    /** Khung Thêm / Sửa công việc (máy tính): phủ kín vùng nội dung bên phải thanh menu, dưới thanh tiêu đề. */
    _placeForm() {
        requestAnimationFrame(() => {
            const root = this.el || document.querySelector(".o_daily_work_employee_ws");
            if (!root || this.state.isPhone) {
                return;
            }
            const side = document.querySelector(".o_dwd_sidebar");
            const nav = document.querySelector(".o_main_navbar");
            const left = side && side.offsetParent ? Math.round(side.getBoundingClientRect().right) : 0;
            const top = nav ? Math.round(nav.getBoundingClientRect().bottom) : 0;
            root.style.setProperty("--ews-form-left", `${left + 8}px`);
            root.style.setProperty("--ews-form-top", `${top + 8}px`);
        });
    }

    openMobileForm() {
        this.state.activeTab = "tasks";
        this.state.showTaskForm = true;
        this._placeForm();
        this.state.detailTask = false;
        if (!this.state.editingTaskId) {
            this._setForm(this.emptyForm());
        }
    }

    /** Tab mở trang khác trong Quản lý công việc: Công việc hôm nay / Giao việc / Xem CV NV / Checklist CV team. */
    async openWorkPage(key) {
        if (key === "projects" || key === "project_tasks") {
            await this.action.doAction("lug_project.action_daily_task_my_projects");
            return;
        }
        if (key === "projects_supervisor") {
            await this.action.doAction("lug_project.action_daily_task_my_supervisor_projects");
            return;
        }
        if (key === "today") {
            await this.action.doAction("daily_work_task.action_daily_work_today", { clearBreadcrumbs: true });
            return;
        }
        if (key === "kanban") {
            await this.action.doAction("daily_work_task.action_daily_task_kanban");
            return;
        }
        const tag = { assign: "daily_work_assign", viewer: "daily_work_viewer", team_checklist: "daily_work_team_checklist" }[key];
        if (tag) {
            await this.action.doAction({ type: "ir.actions.client", tag, target: "current" }, { clearBreadcrumbs: true });
        }
    }

    openMyTasksTab() {
        this.state.activeTab = "tasks";
        if (this.state.isPhone) {
            this.openMobileForm();
        }
    }

    /** Nút "+ Tạo công việc": mở khung Thêm công việc (form giữ nguyên các trường). */
    openCreateForm() {
        this.state.editingTaskId = false;
        this.openMobileForm();
    }

    // ---- Bảng Danh sách việc của tôi: thống kê + bộ lọc ----
    get listMonthLabel() {
        const d = new Date();
        return `Tháng ${String(d.getMonth() + 1).padStart(2, "0")}/${d.getFullYear()}`;
    }

    get listKpiTotal() {
        return (
            this.statusBoardDone.length +
            this.statusBoardInProgress.length +
            this.statusBoardNotStarted.length +
            this.statusBoardOverdue.length
        );
    }

    _taskCategory(task) {
        return (task.work_group_label || task.category_name || "").trim();
    }

    get listCategories() {
        const set = new Set();
        for (const t of this.state.tasks || []) {
            const c = this._taskCategory(t);
            if (c) {
                set.add(c);
            }
        }
        return [...set].sort((a, b) => a.localeCompare(b, "vi"));
    }

    get listFilterActive() {
        const f = this.state.listFilter;
        return Boolean(f.q || f.cat || f.state || f.time);
    }

    onListFilter(field, ev) {
        this.state.listFilter = { ...this.state.listFilter, [field]: ev.target.value || "" };
    }

    clearListFilter() {
        this.state.listFilter = { q: "", cat: "", state: "", time: "" };
    }

    _inTimeRange(task, range) {
        if (!range) {
            return true;
        }
        const iso = task.deadline || task.assign_date;
        if (!iso) {
            return false;
        }
        const now = new Date();
        const today = this._formatIsoDate(now);
        if (range === "today") {
            return iso === today;
        }
        if (range === "week") {
            const day = (now.getDay() + 6) % 7;
            const mon = new Date(now.getFullYear(), now.getMonth(), now.getDate() - day);
            const sun = new Date(mon.getFullYear(), mon.getMonth(), mon.getDate() + 6);
            return iso >= this._formatIsoDate(mon) && iso <= this._formatIsoDate(sun);
        }
        if (range === "month") {
            return iso.slice(0, 7) === today.slice(0, 7);
        }
        return true;
    }

    /** Danh sách đã lọc (tìm tên / hạng mục / trạng thái / thời gian) — cột & dữ liệu giữ nguyên. */
    get filteredTasks() {
        const f = this.state.listFilter;
        const q = (f.q || "").trim().toLowerCase();
        return (this.state.tasks || []).filter((t) => {
            if (q && !(t.name || "").toLowerCase().includes(q)) {
                return false;
            }
            if (f.cat && this._taskCategory(t) !== f.cat) {
                return false;
            }
            if (f.state) {
                const late = this.stateLateDays(t) > 0;
                if (f.state === "overdue" ? !late : late || t.state !== f.state) {
                    return false;
                }
            }
            return this._inTimeRange(t, f.time);
        });
    }

    closeMobileForm() {
        this.state.showTaskForm = false;
        this.state.editingTaskId = false;
        this._setForm(this.emptyForm());
    }

    async setBoardChip(chip) {
        this.state.boardChip = chip;
    }

    toggleBoardGroup(key) {
        this.state.boardGroups[key] = !this.state.boardGroups[key];
    }

    get boardChipCounts() {
        const rows = this.statusBoardRows || [];
        return {
            all: rows.length,
            todo: rows.filter((t) => t.state === "not_started").length,
            doing: rows.filter((t) => t.state === "in_progress").length,
            done: rows.filter((t) => t.state === "done").length,
        };
    }

    get boardFilteredRows() {
        const rows = this.statusBoardRows || [];
        const chip = this.state.boardChip;
        if (chip === "todo") {
            return rows.filter((t) => t.state === "not_started");
        }
        if (chip === "doing") {
            return rows.filter((t) => t.state === "in_progress");
        }
        if (chip === "done") {
            return rows.filter((t) => t.state === "done");
        }
        return rows;
    }

    _isMobileBoardToday(task) {
        if (!task || task.state === "done") {
            return false;
        }
        return Boolean(task.deadline && task.deadline === this._formatIsoDate(new Date()));
    }

    get mobileBoardToday() {
        return this.boardFilteredRows.filter((t) => this._isMobileBoardToday(t));
    }

    get mobileBoardOverdue() {
        return this.boardFilteredRows.filter(
            (t) => this._isBoardOverdue(t) && !this._isMobileBoardToday(t)
        );
    }

    get mobileBoardDoing() {
        return this.boardFilteredRows.filter(
            (t) => t.state === "in_progress" && !this._isMobileBoardToday(t) && !this._isBoardOverdue(t)
        );
    }

    get mobileBoardDone() {
        return this.boardFilteredRows.filter((t) => t.state === "done");
    }

    get mobileBoardSections() {
        return [
            {
                key: "today",
                title: "Công việc hôm nay",
                icon: "fa fa-clock-o",
                tone: "today",
                tasks: this.mobileBoardToday,
            },
            {
                key: "overdue",
                title: "Quá hạn",
                icon: "fa fa-exclamation-circle",
                tone: "overdue",
                tasks: this.mobileBoardOverdue,
            },
            {
                key: "doing",
                title: "Đang thực hiện",
                icon: "fa fa-play-circle",
                tone: "doing",
                tasks: this.mobileBoardDoing,
            },
            {
                key: "done",
                title: "Đã hoàn thành",
                icon: "fa fa-check-circle",
                tone: "done",
                tasks: this.mobileBoardDone,
            },
        ];
    }

    todayCardClass(task) {
        if (task.state === "done") {
            return "o_ews_tcard is-done";
        }
        if (this._isBoardOverdue(task) || task.state === "not_started") {
            return "o_ews_tcard is-overdue";
        }
        if (task.state === "in_progress") {
            return "o_ews_tcard is-doing";
        }
        return "o_ews_tcard is-todo";
    }

    async setListChip(chip) {
        this.state.listChip = chip;
        if (chip === "done" && !this.state.doneTasks.length) {
            await this.loadDoneTasks();
        }
    }

    get todayBarLabel() {
        const d = new Date();
        const dd = String(d.getDate()).padStart(2, "0");
        const mm = String(d.getMonth() + 1).padStart(2, "0");
        const yyyy = d.getFullYear();
        return `Hôm nay — ${dd}/${mm}/${yyyy}`;
    }

    get mobileChipCounts() {
        const today = this._formatIsoDate(new Date());
        const open = this.state.tasks || [];
        return {
            all: open.length,
            today: open.filter((t) => t.deadline === today && t.state !== "done").length,
            overdue: open.filter((t) => t.is_active_overdue).length,
            done: this.state.doneCount || 0,
        };
    }

    get mobileTasks() {
        const today = this._formatIsoDate(new Date());
        if (this.state.listChip === "done") {
            return this.state.doneTasks || [];
        }
        const open = this.state.tasks || [];
        if (this.state.listChip === "today") {
            return open.filter((t) => t.deadline === today && t.state !== "done");
        }
        if (this.state.listChip === "overdue") {
            return open.filter((t) => t.is_active_overdue);
        }
        return open;
    }

    mobileStateClass(task) {
        if (task.state === "done") {
            return "o_ews_mcard_st is-done";
        }
        if (task.state === "in_progress") {
            return "o_ews_mcard_st is-doing";
        }
        return "o_ews_mcard_st is-todo";
    }

    mobileStateLabel(task) {
        if (task.state === "not_started") {
            return "Chưa hoàn thành";
        }
        return task.state_label || "";
    }

    mobileOverdueText(task) {
        if (task.overdue_label) {
            return task.overdue_label;
        }
        if (task.is_active_overdue) {
            const days = Number(task.overdue_days) || 0;
            return days ? `Trễ hạn ${days} ngày` : "Quá hạn";
        }
        return "Không";
    }

    async openMobileDetail(task) {
        if (!task?.id) {
            return;
        }
        await this.action.doAction({
            type: "ir.actions.act_window",
            name: task.name || "Công việc",
            res_model: "daily.task",
            res_id: task.id,
            views: [[false, "form"]],
            view_mode: "form",
            target: "current",
            context: { daily_work_return_today: true },
        });
    }

    closeMobileDetail() {
        this.state.detailTask = false;
    }

    setActiveTab(tab) {
        this.state.activeTab = tab;
        if (tab === "recurring") {
            this.state.recurringSectionOpen = true;
        }
        if (tab === "month") {
            this.state.monthSectionOpen = true;
        }
        if (tab === "calendar") {
            this.loadCalendar();
        }
    }

    isActiveTab(tab) {
        return this.state.activeTab === tab;
    }

    _parseIsoDate(iso) {
        if (!iso) {
            return null;
        }
        const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})/);
        if (!m) {
            return null;
        }
        return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    }

    _formatIsoDate(date) {
        if (!date || Number.isNaN(date.getTime())) {
            return "";
        }
        const y = date.getFullYear();
        const m = String(date.getMonth() + 1).padStart(2, "0");
        const d = String(date.getDate()).padStart(2, "0");
        return `${y}-${m}-${d}`;
    }

    _formatDisplayDate(iso) {
        const d = this._parseIsoDate(iso);
        if (!d) {
            return "";
        }
        const dd = String(d.getDate()).padStart(2, "0");
        const mm = String(d.getMonth() + 1).padStart(2, "0");
        const yyyy = d.getFullYear();
        return `${dd}/${mm}/${yyyy}`;
    }

    calendarStatusMeta(task) {
        if (this._isBoardOverdue(task)) {
            return { key: "overdue", icon: "fa-exclamation-triangle", label: "Quá hạn" };
        }
        if (task?.state === "done") {
            return { key: "done", icon: "fa-check-circle", label: "Hoàn thành" };
        }
        if (task?.state === "in_progress") {
            return { key: "progress", icon: "fa-refresh", label: "Đang xử lý" };
        }
        return { key: "todo", icon: "fa-circle", label: "Chưa bắt đầu" };
    }

    taskCode(task) {
        if (task?.code) {
            return task.code;
        }
        const id = Number(task?.id) || 0;
        return `CV${String(id % 1000).padStart(3, "0")}`;
    }

    /** Các tuần (mỗi tuần 7 ngày T2→CN) phủ cả tháng. */
    get calendarWeeks() {
        const gridFrom = this._parseIsoDate(this.state.calendarGridFrom);
        const gridTo = this._parseIsoDate(this.state.calendarGridTo);
        const rangeFrom = this._parseIsoDate(this.state.calendarRangeFrom) || gridFrom;
        const rangeTo = this._parseIsoDate(this.state.calendarRangeTo) || gridTo;
        if (!gridFrom || !gridTo) {
            return [];
        }
        const rangeFromIso = this._formatIsoDate(rangeFrom);
        const rangeToIso = this._formatIsoDate(rangeTo);
        const tasks = this.state.calendarTasks || [];
        const weeks = [];
        const cursor = new Date(gridFrom.getFullYear(), gridFrom.getMonth(), gridFrom.getDate());
        const end = new Date(gridTo.getFullYear(), gridTo.getMonth(), gridTo.getDate());
        while (cursor <= end) {
            const days = [];
            for (let i = 0; i < 7; i++) {
                const iso = this._formatIsoDate(cursor);
                const inMonth = iso >= rangeFromIso && iso <= rangeToIso;
                const dayTasks = inMonth
                    ? tasks.filter((t) => {
                          const startIso = t.assign_date || t.deadline;
                          const endIso = t.deadline || t.assign_date;
                          if (!startIso || !endIso) {
                              return false;
                          }
                          return startIso <= iso && iso <= endIso;
                      })
                    : [];
                days.push({
                    iso,
                    label: this._formatDisplayDate(iso),
                    dayNum: String(cursor.getDate()).padStart(2, "0"),
                    inMonth,
                    isToday: iso === this._formatIsoDate(new Date()),
                    tasks: dayTasks,
                });
                cursor.setDate(cursor.getDate() + 1);
            }
            weeks.push({ key: days[0]?.iso || weeks.length, days });
        }
        return weeks;
    }

    get calendarRangeLabel() {
        if (this.state.calendarMonthLabel) {
            return this.state.calendarMonthLabel;
        }
        const a = this._formatDisplayDate(this.state.calendarRangeFrom || this.state.calendarGridFrom);
        const b = this._formatDisplayDate(this.state.calendarRangeTo || this.state.calendarGridTo);
        if (!a || !b) {
            return "";
        }
        return `${a} → ${b}`;
    }

    async loadCalendar() {
        this.state.calendarLoading = true;
        try {
            let dateFrom = false;
            let dateTo = false;
            if (this.state.dateFrom) {
                dateFrom = dmyToIso(this.state.dateFrom);
                if (!dateFrom) {
                    this.notification.add(_t("Từ ngày không hợp lệ. Nhập theo dạng dd/mm/yy."), {
                        type: "warning",
                    });
                    return;
                }
                this.state.dateFrom = isoToDmy(dateFrom);
            }
            if (this.state.dateTo) {
                dateTo = dmyToIso(this.state.dateTo);
                if (!dateTo) {
                    this.notification.add(_t("Đến ngày không hợp lệ. Nhập theo dạng dd/mm/yy."), {
                        type: "warning",
                    });
                    return;
                }
                this.state.dateTo = isoToDmy(dateTo);
            }
            const data = await this.orm.call("daily.task", "get_employee_calendar", [], {
                filters: {
                    date_from: dateFrom || false,
                    date_to: dateTo || false,
                },
            });
            this.state.calendarTasks = data.tasks || [];
            this.state.calendarGridFrom = data.grid_from || "";
            this.state.calendarGridTo = data.grid_to || "";
            this.state.calendarRangeFrom = data.range_from || "";
            this.state.calendarRangeTo = data.range_to || "";
            this.state.calendarMonthLabel = data.month_label || "";
            this.state.calendarMessage = data.message || false;
            // Đồng bộ filter theo đúng tháng đang xem
            if (data.range_from) {
                this.state.dateFrom = isoToDmy(data.range_from);
            }
            if (data.range_to) {
                this.state.dateTo = isoToDmy(data.range_to);
            }
            if (data.employee && !this.state.employee) {
                this.state.employee = data.employee;
            }
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không tải được lịch công việc."), {
                type: "danger",
            });
        } finally {
            this.state.calendarLoading = false;
        }
    }

    async onCalendarFilter() {
        await this.loadCalendar();
    }

    shiftCalendarMonth(deltaMonths) {
        const base =
            this._parseIsoDate(this.state.calendarRangeFrom) ||
            this._parseIsoDate(this.state.calendarGridFrom) ||
            new Date();
        const anchor = new Date(base.getFullYear(), base.getMonth() + deltaMonths, 1);
        const last = new Date(anchor.getFullYear(), anchor.getMonth() + 1, 0);
        this.state.dateFrom = isoToDmy(this._formatIsoDate(anchor));
        this.state.dateTo = isoToDmy(this._formatIsoDate(last));
        this.loadCalendar();
    }

    /** @deprecated alias — giữ tương thích nếu còn chỗ gọi cũ */
    shiftCalendarWeek(deltaWeeks) {
        this.shiftCalendarMonth(deltaWeeks);
    }

    onCalendarTaskClick(task) {
        if (!task?.id) {
            return;
        }
        if (task.can_edit_details !== false) {
            this.setActiveTab("tasks");
            this.onEditTask(task);
            return;
        }
        this.openDiscussion(task);
    }

    /** Nguồn dữ liệu bảng trạng thái: ưu tiên dữ liệu tháng (có cả việc hoàn thành). */
    get statusBoardRows() {
        if ((this.state.monthRows || []).length) {
            return this.state.monthRows;
        }
        return this.state.tasks || [];
    }

    get statusBoardDone() {
        return this.statusBoardRows.filter((t) => t.state === "done");
    }

    get statusBoardInProgress() {
        return this.statusBoardRows.filter(
            (t) => t.state === "in_progress" && !this._isBoardOverdue(t)
        );
    }

    get statusBoardNotStarted() {
        return this.statusBoardRows.filter(
            (t) => t.state === "not_started" && !this._isBoardOverdue(t)
        );
    }

    get statusBoardOverdue() {
        return this.statusBoardRows.filter((t) => this._isBoardOverdue(t));
    }

    /**
     * Việc hôm nay: hạn hoàn thành đúng ngày hôm nay, chưa hoàn thành.
     */
    get statusBoardToday() {
        const today = this._formatIsoDate(new Date());
        return this.statusBoardRows.filter((t) => {
            if (!t || t.state === "done") {
                return false;
            }
            return Boolean(t.deadline && t.deadline === today);
        });
    }

    _isBoardToday(task, todayIso = null) {
        if (!task) {
            return false;
        }
        const today = todayIso || this._formatIsoDate(new Date());
        const start = task.assign_date || task.deadline;
        const end = task.deadline || task.assign_date;
        if (!start || !end) {
            return false;
        }
        return start <= today && today <= end;
    }

    _isBoardOverdue(task) {
        if (!task || task.state === "done") {
            return false;
        }
        return Boolean(task.is_active_overdue || task.is_overdue);
    }

    /** Dòng bảng — tô đỏ nhạt khi quá hạn (chưa hoàn thành). */
    isTaskOverdue(task) {
        return this._isBoardOverdue(task);
    }

    /** Hạn hoàn thành trùng ngày hôm nay → tô cam ô. */
    isDeadlineToday(task) {
        if (!task?.deadline) {
            return false;
        }
        return task.deadline === this._formatIsoDate(new Date());
    }

    // Đã đến Ngày bắt đầu (Ngày bắt đầu <= hôm nay <= Deadline) hoặc Deadline = hôm nay:
    // tô cột Ngày bắt đầu cùng màu cột Deadline
    isStartDateHighlight(task) {
        if (!task) {
            return false;
        }
        if (this.isDeadlineToday(task)) {
            return true;
        }
        const today = this._formatIsoDate(new Date());
        if (!task.assign_date || task.assign_date > today) {
            return false;
        }
        return !task.deadline || today <= task.deadline;
    }

    get monthTitle() {
        return `Tổng công việc tháng ${String(this.state.monthMonth).padStart(2, "0")}/${this.state.monthYear}`;
    }

    get monthNavLabel() {
        return `Tháng ${String(this.state.monthMonth).padStart(2, "0")}/${this.state.monthYear}`;
    }

    async shiftReportMonth(delta) {
        let year = Number(this.state.monthYear);
        let month = Number(this.state.monthMonth) + Number(delta);
        while (month < 1) {
            month += 12;
            year -= 1;
        }
        while (month > 12) {
            month -= 12;
            year += 1;
        }
        this.state.monthYear = year;
        this.state.monthMonth = month;
        await this.loadMonthlySummary();
    }

    toggleMonthSection() {
        this.state.monthSectionOpen = !this.state.monthSectionOpen;
    }

    toggleMonthTable() {
        this.state.monthTableOpen = !this.state.monthTableOpen;
    }

    isMonthGroupOpen(groupKey) {
        return !this.state.monthCollapsedGroups[groupKey];
    }

    toggleMonthGroup(groupKey) {
        const key = String(groupKey);
        this.state.monthCollapsedGroups = {
            ...this.state.monthCollapsedGroups,
            [key]: !this.state.monthCollapsedGroups[key],
        };
    }

    get satacoLogoUrl() {
        // Cache-bust nhẹ để tránh browser giữ ảnh cũ / thiếu file
        return "/daily_work_task/static/description/sataco_logo.png?v=4";
    }

    /** Nhóm bảng tháng theo Nhóm công việc (Camera, Máy vi tính, …). */
    get monthGroups() {
        const groups = [];
        const indexByKey = new Map();
        for (const row of this.state.monthRows || []) {
            const key = row.work_group_id || 0;
            const label = (row.work_group_label || "").trim() || "Không có hạng mục";
            if (!indexByKey.has(key)) {
                indexByKey.set(key, groups.length);
                groups.push({
                    key,
                    label,
                    rows: [],
                    count: 0,
                    duration_minutes: 0,
                    duration_hours_display: "0",
                    completion_percent_avg: 0,
                });
            }
            const g = groups[indexByKey.get(key)];
            g.rows.push({ ...row, stt: g.rows.length + 1 });
            g.count += 1;
            g.duration_minutes += Number(row.duration_minutes) || 0;
        }
        for (const g of groups) {
            g.duration_hours_display = this.formatHours(g.duration_minutes);
            const sumPct = g.rows.reduce((s, row) => {
                let pct = Number(row.completion_percent) || 0;
                if (row.state === "done") {
                    pct = Math.max(pct, 100);
                }
                return s + pct;
            }, 0);
            g.completion_percent_avg = g.count
                ? Math.round((sumPct / g.count) * 10) / 10
                : 0;
        }
        // Nhóm có tên trước, «Không có nhóm» cuối
        groups.sort((a, b) => {
            if (a.key === 0 && b.key !== 0) {
                return 1;
            }
            if (b.key === 0 && a.key !== 0) {
                return -1;
            }
            return String(a.label).localeCompare(String(b.label), "vi");
        });
        return groups;
    }

    /** Tổng % HT tháng = AVERAGE(% TB của các nhóm). */
    get monthAvgCompletionFromGroups() {
        const groups = this.monthGroups;
        if (!groups.length) {
            return 0;
        }
        const sum = groups.reduce((s, g) => s + (Number(g.completion_percent_avg) || 0), 0);
        return Math.round((sum / groups.length) * 10) / 10;
    }

    formatGroupAvgCompletion(group) {
        const v = Number(group?.completion_percent_avg) || 0;
        return Number.isInteger(v) ? String(v) : v.toFixed(1);
    }

    formatMonthAvgCompletion() {
        const fromKpi = Number(this.state.monthKpi?.completion_percent_avg);
        const v = Number.isFinite(fromKpi) ? fromKpi : this.monthAvgCompletionFromGroups;
        return Number.isInteger(v) ? String(v) : Number(v).toFixed(1);
    }

    _buildYears(centerYear) {
        const years = [];
        for (let y = centerYear - 2; y <= centerYear + 1; y++) {
            years.push(y);
        }
        return years;
    }

    _loadSidebarWidth() {
        const saved = Number(localStorage.getItem(SIDEBAR_STORAGE_KEY));
        if (Number.isFinite(saved) && saved >= SIDEBAR_MIN && saved <= SIDEBAR_MAX) {
            return saved;
        }
        return SIDEBAR_DEFAULT;
    }

    _saveSidebarWidth(width) {
        localStorage.setItem(SIDEBAR_STORAGE_KEY, String(width));
    }

    onSplitterPointerDown(ev) {
        ev.preventDefault();
        this.state.resizing = true;
        document.body.classList.add("o_ews_resizing");
        if (ev.currentTarget?.setPointerCapture) {
            ev.currentTarget.setPointerCapture(ev.pointerId);
        }
    }

    _onPointerMove(ev) {
        if (!this.state.resizing || !this.layoutRef.el) {
            return;
        }
        const rect = this.layoutRef.el.getBoundingClientRect();
        let width = ev.clientX - rect.left;
        width = Math.max(SIDEBAR_MIN, Math.min(SIDEBAR_MAX, width));
        this.state.sidebarWidth = Math.round(width);
    }

    _onPointerUp() {
        if (!this.state.resizing) {
            return;
        }
        this.state.resizing = false;
        document.body.classList.remove("o_ews_resizing");
        this._saveSidebarWidth(this.state.sidebarWidth);
    }

    onSplitterDblClick() {
        this.state.sidebarWidth = SIDEBAR_DEFAULT;
        this._saveSidebarWidth(SIDEBAR_DEFAULT);
    }

    emptyForm() {
        const today = new Date();
        const yyyy = today.getFullYear();
        const mm = String(today.getMonth() + 1).padStart(2, "0");
        const dd = String(today.getDate()).padStart(2, "0");
        const iso = `${yyyy}-${mm}-${dd}`;
        return {
            name: "",
            deadline: iso,
            assign_date: iso,
            priority: "medium",
            state: "not_started",
            note: "",
            work_group_id: "",
            category_label: "",
            duration_minutes: "",
            completion_percent: 0,
        };
    }

    _syncFormDateText(form = this.state.form) {
        this.state.formDateText = {
            assign_date: isoToDmyFull(form?.assign_date || ""),
            deadline: isoToDmyFull(form?.deadline || ""),
        };
    }

    _setForm(form) {
        this.state.form = form;
        this.state.wgPicker = { open: false, query: "", cat: "", expanded: {} };
        this._syncFormDateText(form);
    }

    openFormDatePicker(field, ev) {
        ev?.preventDefault?.();
        ev?.stopPropagation?.();
        if (this.state.datePicker.open && this.state.datePicker.field === field) {
            this.closeDatePicker();
            return;
        }
        const iso = this.state.form[field] || "";
        let year = this.state.datePicker.year;
        let month = this.state.datePicker.month;
        const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})$/);
        if (m) {
            year = Number(m[1]);
            month = Number(m[2]);
        } else {
            const now = new Date();
            year = now.getFullYear();
            month = now.getMonth() + 1;
        }
        const btn = ev?.currentTarget;
        const rect = btn?.getBoundingClientRect?.();
        const width = 292;
        let left = 16;
        let top = 80;
        if (rect) {
            left = Math.min(
                Math.max(8, rect.right - width),
                (window.innerWidth || 400) - width - 8
            );
            top = rect.bottom + 6;
            if (top + 320 > (window.innerHeight || 800)) {
                top = Math.max(8, rect.top - 326);
            }
        }
        this.state.datePicker = {
            open: true,
            field,
            year,
            month,
            top,
            left,
        };
        window.setTimeout(() => {
            document.addEventListener("pointerdown", this._onDatePickerOutside, true);
        }, 0);
    }

    closeDatePicker() {
        if (this.state.datePicker) {
            this.state.datePicker.open = false;
            this.state.datePicker.field = null;
        }
        document.removeEventListener("pointerdown", this._onDatePickerOutside, true);
    }

    _onDatePickerOutside(ev) {
        const t = ev?.target;
        if (t?.closest?.(".o_ews_vcal") || t?.closest?.(".o_ews_datepicker_btn")) {
            return;
        }
        this.closeDatePicker();
    }

    get datePickerTitle() {
        const y = this.state.datePicker.year;
        const m = this.state.datePicker.month;
        return `Tháng ${m} năm ${y}`;
    }

    get datePickerWeekdays() {
        return ["T2", "T3", "T4", "T5", "T6", "T7", "CN"];
    }

    get datePickerStyle() {
        const dp = this.state.datePicker;
        return `top:${dp.top}px;left:${dp.left}px;`;
    }

    get datePickerCells() {
        const y = this.state.datePicker.year;
        const m = this.state.datePicker.month;
        const selected = this.state.form[this.state.datePicker.field] || "";
        const todayIso = this._formatIsoDate(new Date());
        const first = new Date(y, m - 1, 1);
        // Monday-first: JS getDay() Sun=0 → shift so Mon=0
        let startPad = (first.getDay() + 6) % 7;
        const daysInMonth = new Date(y, m, 0).getDate();
        const cells = [];
        const prevDays = new Date(y, m - 1, 0).getDate();
        for (let i = startPad - 1; i >= 0; i--) {
            const day = prevDays - i;
            const dt = new Date(y, m - 2, day);
            cells.push(this._datePickerCell(dt, false, selected, todayIso));
        }
        for (let day = 1; day <= daysInMonth; day++) {
            const dt = new Date(y, m - 1, day);
            cells.push(this._datePickerCell(dt, true, selected, todayIso));
        }
        let nextDay = 1;
        while (cells.length % 7 !== 0 || cells.length < 42) {
            const dt = new Date(y, m, nextDay++);
            cells.push(this._datePickerCell(dt, false, selected, todayIso));
            if (cells.length >= 42) {
                break;
            }
        }
        return cells;
    }

    _datePickerCell(dt, inMonth, selectedIso, todayIso) {
        const iso = this._formatIsoDate(dt);
        return {
            day: dt.getDate(),
            iso,
            inMonth,
            selected: iso === selectedIso,
            today: iso === todayIso,
        };
    }

    datePickerPrevMonth() {
        let { year, month } = this.state.datePicker;
        month -= 1;
        if (month < 1) {
            month = 12;
            year -= 1;
        }
        this.state.datePicker.year = year;
        this.state.datePicker.month = month;
    }

    datePickerNextMonth() {
        let { year, month } = this.state.datePicker;
        month += 1;
        if (month > 12) {
            month = 1;
            year += 1;
        }
        this.state.datePicker.year = year;
        this.state.datePicker.month = month;
    }

    selectDatePickerDay(iso) {
        const field = this.state.datePicker.field;
        if (!field || !iso) {
            return;
        }
        this.state.form[field] = iso;
        this.state.formDateText[field] = isoToDmyFull(iso);
        this.closeDatePicker();
    }

    clearDatePicker() {
        const field = this.state.datePicker.field;
        if (!field) {
            return;
        }
        this.state.form[field] = "";
        this.state.formDateText[field] = "";
        this.closeDatePicker();
    }

    goDatePickerToday() {
        const iso = this._formatIsoDate(new Date());
        this.selectDatePickerDay(iso);
    }

    onFormDateTextInput(field, ev) {
        this.state.formDateText[field] = ev.target.value;
    }

    onFormDateTextBlur(field) {
        const iso = toIsoDate(this.state.formDateText[field]);
        if (!iso) {
            if (!String(this.state.formDateText[field] || "").trim()) {
                this.state.form[field] = "";
                this.state.formDateText[field] = "";
            }
            return;
        }
        this.state.form[field] = iso;
        this.state.formDateText[field] = isoToDmyFull(iso);
    }

    onFormDateNativeChange(field, ev) {
        const iso = ev.target.value || "";
        this.state.form[field] = iso;
        this.state.formDateText[field] = isoToDmyFull(iso);
    }

    /** Chuẩn hóa ô lọc (text dd/mm/yy) khi blur. */
    onDateBlur(ev, target) {
        if (target === "assign_date" || target === "deadline") {
            return;
        }
        const raw = ev?.target?.value;
        const iso = dmyToIso(raw);
        if (!iso) {
            return;
        }
        const display = isoToDmy(iso);
        if (target === "dateFrom") {
            this.state.dateFrom = display;
        } else if (target === "dateTo") {
            this.state.dateTo = display;
        }
    }

    emptyRecurringForm() {
        return {
            name: "",
            work_group_id: "",
            duration_minutes: "",
            priority: "medium",
            recurrence_type: "daily",
            recurrence_weekdays: [0, 1, 2, 3, 4],
            recurrence_day: 1,
            recurrence_month: 1,
            active: true,
            note: "",
            skip_saturday: false,
            skip_sunday: false,
            deadline_offset_days: 0,
        };
    }

    get filteredRecurringItems() {
        const filters = this.state.recurringFilters;
        const query = (filters.query || "").trim().toLocaleLowerCase("vi");
        return (this.state.recurringItems || []).filter((item) => {
            const matchesQuery =
                !query ||
                (item.name || "").toLocaleLowerCase("vi").includes(query) ||
                (item.note || "").toLocaleLowerCase("vi").includes(query);
            const matchesGroup =
                !filters.work_group_id ||
                Number(item.work_group_id) === Number(filters.work_group_id);
            const matchesPriority = !filters.priority || item.priority === filters.priority;
            const matchesActive =
                filters.active === "" || String(Boolean(item.active)) === filters.active;
            return matchesQuery && matchesGroup && matchesPriority && matchesActive;
        });
    }

    get recurringPageCount() {
        return Math.max(
            1,
            Math.ceil(this.filteredRecurringItems.length / this.state.recurringPageSize)
        );
    }

    get pagedRecurringItems() {
        const page = Math.min(this.state.recurringPage, this.recurringPageCount);
        const start = (page - 1) * this.state.recurringPageSize;
        return this.filteredRecurringItems.slice(start, start + this.state.recurringPageSize);
    }

    get recurringPageNumbers() {
        return Array.from({ length: this.recurringPageCount }, (_, index) => index + 1);
    }

    onRecurringFilter() {
        this.state.recurringPage = 1;
    }

    onResetRecurringFilters() {
        this.state.recurringFilters = {
            query: "",
            work_group_id: "",
            priority: "",
            active: "",
        };
        this.state.recurringPage = 1;
        this.state.workGroupFilterMenuOpen = false;
    }

    toggleRecurringSection() {
        this.state.recurringSectionOpen = !this.state.recurringSectionOpen;
    }

    toggleRecurringList() {
        this.state.recurringListOpen = !this.state.recurringListOpen;
    }

    toggleRecurringFormPanel() {
        this.state.recurringFormOpen = !this.state.recurringFormOpen;
    }

    get selectedWorkGroupFilterLabel() {
        const id = this.state.recurringFilters.work_group_id;
        if (!id) {
            return "— Tất cả hạng mục —";
        }
        const group = (this.state.workGroups || []).find((g) => String(g.id) === String(id));
        return group?.name || "— Tất cả hạng mục —";
    }

    get selectedWorkGroupFormLabel() {
        const id = this.state.recurringForm.work_group_id;
        if (!id) {
            return "-- Chọn hạng mục --";
        }
        const group = (this.state.workGroups || []).find((g) => String(g.id) === String(id));
        return group?.name || "-- Chọn hạng mục --";
    }

    toggleWorkGroupFilterMenu(ev) {
        ev?.stopPropagation?.();
        this.state.workGroupFilterMenuOpen = !this.state.workGroupFilterMenuOpen;
        this.state.workGroupFormMenuOpen = false;
    }

    toggleWorkGroupFormMenu(ev) {
        ev?.stopPropagation?.();
        this.state.workGroupFormMenuOpen = !this.state.workGroupFormMenuOpen;
        this.state.workGroupFilterMenuOpen = false;
    }

    selectWorkGroupFilter(id) {
        this.state.recurringFilters.work_group_id = id ? String(id) : "";
        this.state.workGroupFilterMenuOpen = false;
        this.onRecurringFilter();
    }

    selectWorkGroupForm(id) {
        this.state.recurringForm.work_group_id = id ? String(id) : "";
        this.state.workGroupFormMenuOpen = false;
    }

    isSelectedWorkGroupFilter(id) {
        return String(this.state.recurringFilters.work_group_id || "") === String(id || "");
    }

    isSelectedWorkGroupForm(id) {
        return String(this.state.recurringForm.work_group_id || "") === String(id || "");
    }

    onRecurringPage(page) {
        this.state.recurringPage = Math.max(1, Math.min(Number(page), this.recurringPageCount));
    }

    onToggleRecurringWeekday(day) {
        const current = new Set(this.state.recurringForm.recurrence_weekdays || []);
        if (current.has(day)) {
            current.delete(day);
        } else {
            current.add(day);
        }
        this.state.recurringForm.recurrence_weekdays = [...current].sort((a, b) => a - b);
    }

    isRecurringWeekdaySelected(day) {
        return (this.state.recurringForm.recurrence_weekdays || []).includes(day);
    }

    onEditRecurring(item) {
        this.state.recurringSectionOpen = true;
        this.state.recurringFormOpen = true;
        this.state.recurringListOpen = true;
        this.state.editingRecurringId = item.id;
        this.state.recurringForm = {
            name: item.name || "",
            work_group_id: item.work_group_id ? String(item.work_group_id) : "",
            duration_minutes:
                item.duration_minutes === 0 || item.duration_minutes
                    ? String(item.duration_minutes)
                    : "",
            priority: item.priority || "medium",
            recurrence_type: item.recurrence_type || "daily",
            recurrence_weekdays: [...(item.recurrence_weekdays || [])],
            recurrence_day: Number(item.recurrence_day) || 1,
            recurrence_month: Number(item.recurrence_month) || 1,
            active: !!item.active,
            note: item.note || "",
            skip_saturday: !!item.skip_saturday,
            skip_sunday: !!item.skip_sunday,
            deadline_offset_days: Number(item.deadline_offset_days) || 0,
        };
        const panel = this.layoutRef.el?.closest(".o_ews_scroll")?.querySelector(".o_ews_recurring");
        if (panel) {
            panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
    }

    onCancelRecurringEdit() {
        this.state.editingRecurringId = false;
        this.state.recurringForm = this.emptyRecurringForm();
    }

    async loadRecurring() {
        try {
            const data = await this.orm.call("daily.task.recurring", "get_my_recurring", []);
            this.state.recurringItems = data.items || [];
            if (data.work_groups?.length && !this.state.workGroups.length) {
                this.state.workGroups = data.work_groups;
            }
            if (data.priorities?.length && !this.state.priorities.length) {
                this.state.priorities = data.priorities;
            }
            if (data.recurrence_types?.length) {
                this.state.recurrenceTypes = data.recurrence_types;
            }
        } catch (e) {
            this.state.recurringItems = [];
        }
    }

    async onSubmitRecurring(ev) {
        ev.preventDefault();
        const f = this.state.recurringForm;
        if (!f.name?.trim()) {
            this.notification.add(_t("Vui lòng nhập tên công việc lặp."), { type: "warning" });
            return;
        }
        let durationMinutes = 0;
        if (f.duration_minutes !== "" && f.duration_minutes !== null && f.duration_minutes !== undefined) {
            durationMinutes = parseInt(f.duration_minutes, 10);
            if (!Number.isFinite(durationMinutes) || durationMinutes < 0) {
                this.notification.add(_t("Thời gian thực hiện phải là số phút nguyên (≥ 0)."), {
                    type: "warning",
                });
                return;
            }
        }
        const offset = parseInt(f.deadline_offset_days, 10);
        if (!Number.isFinite(offset) || offset < 0) {
            this.notification.add(_t("Số ngày cộng hạn phải ≥ 0."), { type: "warning" });
            return;
        }
        this.state.recurringSaving = true;
        try {
            const payload = {
                name: f.name.trim(),
                work_group_id: f.work_group_id ? Number(f.work_group_id) : false,
                duration_minutes: durationMinutes,
                priority: f.priority || "medium",
                recurrence_type: f.recurrence_type || "daily",
                recurrence_weekdays: [...(f.recurrence_weekdays || [])],
                recurrence_day: Number(f.recurrence_day) || 1,
                recurrence_month: Number(f.recurrence_month) || 1,
                note: f.note || "",
                skip_saturday: !!f.skip_saturday,
                skip_sunday: !!f.skip_sunday,
                deadline_offset_days: offset,
                active: !!f.active,
            };
            if (this.state.editingRecurringId) {
                await this.orm.call("daily.task.recurring", "update_from_employee", [
                    [this.state.editingRecurringId],
                    payload,
                ]);
                this.notification.add(_t("Đã cập nhật mẫu công việc lặp."), { type: "success" });
            } else {
                const created = await this.orm.call(
                    "daily.task.recurring",
                    "create_from_employee",
                    [payload]
                );
                if (created?.generate_error) {
                    this.notification.add(
                        _t("Đã lưu mẫu, nhưng không tạo được việc hôm nay: ") +
                            created.generate_error,
                        { type: "warning" }
                    );
                } else if (created?.generated_today) {
                    this.notification.add(
                        _t("Đã lưu mẫu lặp và tạo việc hôm nay. Mỗi sáng ~5:00 (giờ VN) sẽ tự tạo tiếp."),
                        { type: "success" }
                    );
                } else {
                    this.notification.add(
                        _t("Đã lưu mẫu lặp. Hôm nay chưa tạo việc (có thể đã có hoặc ngoài chu kỳ). Mỗi sáng ~5:00 (giờ VN) sẽ tự tạo tiếp."),
                        { type: "info" }
                    );
                }
            }
            this.state.editingRecurringId = false;
            this.state.recurringForm = this.emptyRecurringForm();
            await this.loadRecurring();
            await this.load();
            await this.loadMonthlySummary();
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không thể lưu mẫu lặp."), {
                type: "danger",
            });
        } finally {
            this.state.recurringSaving = false;
        }
    }

    async onToggleRecurring(item) {
        try {
            await this.orm.call("daily.task.recurring", "toggle_active_from_employee", [
                [item.id],
            ]);
            await this.loadRecurring();
            await this.load();
            this.notification.add(
                item.active ? _t("Đã tạm dừng lặp.") : _t("Đã bật lặp lại."),
                { type: "success" }
            );
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không thể bật/tắt mẫu."), {
                type: "danger",
            });
        }
    }

    async onGenerateRecurringToday(item) {
        try {
            const result = await this.orm.call(
                "daily.task.recurring",
                "generate_today_from_employee",
                [[item.id]]
            );
            await this.loadRecurring();
            await this.load();
            await this.loadMonthlySummary();
            if (result?.created) {
                this.notification.add(_t("Đã tạo công việc hôm nay từ mẫu."), {
                    type: "success",
                });
            } else {
                this.notification.add(_t("Hôm nay đã có việc từ mẫu này rồi."), {
                    type: "info",
                });
            }
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không thể tạo việc hôm nay."), {
                type: "danger",
            });
        }
    }

    async onDeleteRecurring(item) {
        if (!window.confirm(_t("Xóa mẫu công việc lặp này? Việc đã tạo trước đó vẫn giữ."))) {
            return;
        }
        try {
            await this.orm.call("daily.task.recurring", "unlink_from_employee", [[item.id]]);
            if (this.state.editingRecurringId === item.id) {
                this.onCancelRecurringEdit();
            }
            await this.loadRecurring();
            this.notification.add(_t("Đã xóa mẫu lặp."), { type: "success" });
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không thể xóa mẫu."), {
                type: "danger",
            });
        }
    }

    onEditTask(task) {
        if (task.can_edit_details === false) {
            this.notification.add(
                _t("Việc được giao — chỉ cập nhật trạng thái hoặc % hoàn thành trên bảng."),
                { type: "warning" }
            );
            return;
        }
        this.state.showMyList = true;
        this.state.showTaskForm = true;
        this._placeForm();
        this.state.detailTask = false;
        this.state.editingTaskId = task.id;
        this._setForm({
            name: task.name || "",
            deadline: task.deadline || "",
            assign_date: task.assign_date || "",
            priority: task.priority || "medium",
            state: task.state || "not_started",
            note: task.note || "",
            work_group_id: task.work_group_id ? String(task.work_group_id) : "",
            category_label: task.work_group_label || task.category_name || "",
            duration_minutes:
                task.duration_minutes === 0 || task.duration_minutes
                    ? String(task.duration_minutes)
                    : "",
            completion_percent: Number(task.completion_percent) || 0,
        });
        // Cuộn form chỉnh sửa vào tầm nhìn
        const panel = this.layoutRef.el?.querySelector(".o_ews_form_panel");
        if (panel) {
            panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
        this.notification.add(_t("Đang chỉnh sửa — sửa trong khung rồi bấm Lưu thay đổi."), {
            type: "info",
        });
    }

    onCancelEdit() {
        this.state.editingTaskId = false;
        this.state.showTaskForm = false;
        this._setForm(this.emptyForm());
    }

    onQuickCreate() {
        this.state.activeTab = "tasks";
        this.state.editingTaskId = false;
        this._setForm(this.emptyForm());
        this.state.showMyList = true;
        this.state.showTaskForm = true;
        this._placeForm();
        requestAnimationFrame(() => {
            const input = this.el?.querySelector?.(".o_ews_task_form input[type='text']");
            if (input) {
                input.focus();
                input.scrollIntoView({ behavior: "smooth", block: "center" });
            } else {
                const form = document.querySelector(".o_ews_form_panel");
                form?.scrollIntoView({ behavior: "smooth", block: "start" });
                document.querySelector(".o_ews_task_form input[type='text']")?.focus();
            }
        });
    }

    async onDeleteTask(task) {
        if (!task?.id) {
            return;
        }
        if (task.can_delete === false) {
            this.notification.add(_t("Bạn không được xóa công việc này."), {
                type: "warning",
            });
            return;
        }
        const label = task.name || "công việc này";
        if (!window.confirm(`Xóa «${label}»? Thao tác không hoàn tác.`)) {
            return;
        }
        try {
            await this.orm.call("daily.task", "delete_from_employee", [[task.id]]);
            if (this.state.editingTaskId === task.id) {
                this.onCancelEdit();
            }
            await this.load();
            await this.loadMonthlySummary();
            this.notification.add(_t("Đã xóa công việc."), { type: "success" });
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không thể xóa công việc."), {
                type: "danger",
            });
        }
    }

    formHoursPreview() {
        const minutes = Number(this.state.form.duration_minutes) || 0;
        if (minutes <= 0) {
            return "0 giờ";
        }
        const hours = minutes / 60;
        const text = hours.toFixed(2).replace(/\.?0+$/, "");
        return `${text} giờ`;
    }

    formatHours(minutes) {
        const m = Number(minutes) || 0;
        if (m <= 0) {
            return "0";
        }
        return (m / 60).toFixed(2).replace(/\.?0+$/, "");
    }

    async load() {
        this.state.loading = true;
        try {
            let dateFrom = false;
            let dateTo = false;
            if (this.state.dateFrom) {
                dateFrom = dmyToIso(this.state.dateFrom);
                if (!dateFrom) {
                    this.notification.add(_t("Từ ngày không hợp lệ. Nhập theo dạng dd/mm/yy."), {
                        type: "warning",
                    });
                    this.state.loading = false;
                    return;
                }
                this.state.dateFrom = isoToDmy(dateFrom);
            }
            if (this.state.dateTo) {
                dateTo = dmyToIso(this.state.dateTo);
                if (!dateTo) {
                    this.notification.add(_t("Đến ngày không hợp lệ. Nhập theo dạng dd/mm/yy."), {
                        type: "warning",
                    });
                    this.state.loading = false;
                    return;
                }
                this.state.dateTo = isoToDmy(dateTo);
            }
            const data = await this.orm.call("daily.task", "get_employee_workspace", [], {
                filters: {
                    date_from: dateFrom || false,
                    date_to: dateTo || false,
                },
            });
            this.state.employee = data.employee || false;
            this.state.tasks = (data.tasks || []).map((t, i) => ({
                ...t,
                stt: i + 1,
            }));
            this.state.states = data.states || [];
            this.state.priorities = data.priorities || [];
            this.state.workGroups = data.work_groups || [];
            this.state.totalDurationMinutes = data.total_duration_minutes || 0;
            this.state.totalDurationHours = data.total_duration_hours || 0;
            this.state.completionPercentAvg = data.completion_percent_avg || 0;
            this.state.doneCount = data.done_count || 0;
            this.state.message = data.message || false;
        } finally {
            this.state.loading = false;
        }
    }

    async loadDoneTasks() {
        try {
            const data = await this.orm.call("daily.task", "get_employee_workspace", [], {
                filters: { only_done: true },
            });
            this.state.doneTasks = data.tasks || [];
            this.state.doneCount = (data.tasks || []).length;
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không tải được việc đã hoàn thành."), {
                type: "danger",
            });
        }
    }

    async loadMonthlySummary() {
        this.state.monthLoading = true;
        try {
            const data = await this.orm.call("daily.task", "get_employee_monthly_summary", [], {
                year: Number(this.state.monthYear),
                month: Number(this.state.monthMonth),
            });
            this.state.monthKpi = data.kpi || {
                total: 0,
                done: 0,
                in_progress: 0,
                not_started: 0,
                overdue: 0,
                duration_minutes: 0,
                duration_hours: 0,
            };
            this.state.monthRows = data.rows || [];
            this.state.monthMessage = data.message || false;
            if (data.year) {
                this.state.monthYear = data.year;
            }
            if (data.month) {
                this.state.monthMonth = data.month;
            }
        } catch (e) {
            this.state.monthRows = [];
            this.state.monthMessage = e?.data?.message || _t("Không tải được tổng hợp tháng.");
        } finally {
            this.state.monthLoading = false;
        }
    }

    async onFilter() {
        await this.load();
    }

    async onMonthFilter() {
        await this.loadMonthlySummary();
    }

    async onExportExcel() {
        this.state.exporting = true;
        try {
            const result = await this.orm.call("daily.task", "export_employee_monthly_excel", [], {
                year: Number(this.state.monthYear),
                month: Number(this.state.monthMonth),
            });
            if (!result?.file_base64) {
                throw new Error("Empty export");
            }
            this._downloadBase64Excel(result.file_base64, result.filename || "tong_cong_viec.xlsx");
            this.notification.add(_t("Đã xuất file Excel."), { type: "success" });
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không thể xuất Excel."), {
                type: "danger",
            });
        } finally {
            this.state.exporting = false;
        }
    }

    _downloadBase64Excel(b64, filename) {
        const binary = atob(b64);
        const len = binary.length;
        const bytes = new Uint8Array(len);
        for (let i = 0; i < len; i++) {
            bytes[i] = binary.charCodeAt(i);
        }
        const blob = new Blob([bytes], {
            type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
    }

    /** Hạng mục cha → công việc con, đúng thứ tự Bảng hạng mục; lọc theo ô tìm. */
    get wgTree() {
        const q = (this.state.wgPicker.query || "").trim().toLowerCase();
        const cats = [];
        const byKey = {};
        for (const g of this.state.workGroups || []) {
            const key = String(g.cat_key || g.category || "");
            if (!byKey[key]) {
                byKey[key] = {
                    key,
                    code: g.cat_code || "",
                    name: g.cat_name || g.category || "Khác",
                    items: [],
                };
                cats.push(byKey[key]);
            }
            byKey[key].items.push(g);
        }
        if (!q) {
            return cats;
        }
        return cats
            .map((c) => {
                const catHit = `${c.code} ${c.name}`.toLowerCase().includes(q);
                const items = catHit
                    ? c.items
                    : c.items.filter((g) => `${g.stt || ""} ${g.name || ""}`.toLowerCase().includes(q));
                return { ...c, items };
            })
            .filter((c) => c.items.length);
    }

    get wgLabel() {
        const p = this.state.wgPicker;
        if (p.cat) {
            const cat = this.wgTree.find((c) => c.key === p.cat) ||
                { code: "", name: p.cat };
            return `${cat.code ? cat.code + ". " : ""}${cat.name} (cả hạng mục)`;
        }
        const g = (this.state.workGroups || []).find(
            (x) => String(x.id) === String(this.state.form.work_group_id)
        );
        return g ? `${g.stt ? g.stt + " " : ""}${g.name}` : "";
    }

    toggleWgPicker() {
        this.state.wgPicker.open = !this.state.wgPicker.open;
        if (this.state.wgPicker.open) {
            this.state.wgPicker.expanded = {}; // mở ô chọn: các hạng mục mặc định thu lại
        }
    }

    /** Hạng mục đang mở (xem các công việc con); đang tìm thì mở hết để thấy kết quả. */
    isWgOpen(cat) {
        return Boolean((this.state.wgPicker.query || "").trim()) || Boolean(this.state.wgPicker.expanded[cat.key]);
    }

    toggleWgExpand(cat) {
        const ex = this.state.wgPicker.expanded;
        ex[cat.key] = !ex[cat.key];
    }

    closeWgPicker() {
        this.state.wgPicker.open = false;
        this.state.wgPicker.query = "";
    }

    onWgQuery(ev) {
        this.state.wgPicker.query = ev.target.value || "";
    }

    isWgCat(cat) {
        return this.state.wgPicker.cat === cat.key;
    }

    isWgItem(g) {
        return !this.state.wgPicker.cat && String(this.state.form.work_group_id) === String(g.id);
    }

    /** Tích hạng mục cha → chọn cả hạng mục (gắn dòng đầu của hạng mục). Bỏ tích → bỏ chọn. */
    toggleWgCat(cat) {
        if (this.isWgCat(cat)) {
            this.state.wgPicker.cat = "";
            this.state.form.work_group_id = "";
        } else {
            this.state.wgPicker.cat = cat.key;
            this.state.form.work_group_id = String(cat.items[0]?.id || "");
        }
        this.onFormWorkGroupChange();
    }

    /** Tích công việc con → chọn đúng 1 công việc (chỉ 1 ô được tích). */
    toggleWgItem(g) {
        this.state.wgPicker.cat = "";
        this.state.form.work_group_id = this.isWgItem(g) ? "" : String(g.id);
        this.onFormWorkGroupChange();
    }

    clearWg() {
        this.state.wgPicker.cat = "";
        this.state.form.work_group_id = "";
        this.onFormWorkGroupChange();
    }

    onFormWorkGroupChange() {
        /** Chọn Tên công việc hạng mục → chỉ điền Hạng mục; Tên công việc do người dùng tự nhập (độc lập). */
        const wgId = this.state.form.work_group_id;
        const g = (this.state.workGroups || []).find((x) => String(x.id) === String(wgId));
        this.state.form.category_label = g ? (g.category || "").trim() : "";
    }

    async onSubmit(ev) {
        ev.preventDefault();
        const f = this.state.form;
        if (!f.name?.trim()) {
            this.notification.add(_t("Vui lòng nhập tên công việc."), { type: "warning" });
            return;
        }
        // Ưu tiên text đang hiện (dd/mm/yyyy), fallback ISO trong form
        const assignIso =
            toIsoDate(this.state.formDateText.assign_date) || toIsoDate(f.assign_date);
        const deadlineIso =
            toIsoDate(this.state.formDateText.deadline) || toIsoDate(f.deadline);
        if (!assignIso) {
            this.notification.add(_t("Vui lòng chọn ngày bắt đầu (dd/mm/yyyy)."), {
                type: "warning",
            });
            return;
        }
        if (!deadlineIso) {
            this.notification.add(_t("Vui lòng chọn deadline (dd/mm/yyyy)."), {
                type: "warning",
            });
            return;
        }
        f.assign_date = assignIso;
        f.deadline = deadlineIso;
        this.state.formDateText.assign_date = isoToDmyFull(assignIso);
        this.state.formDateText.deadline = isoToDmyFull(deadlineIso);
        let durationMinutes = 0;
        if (f.duration_minutes !== "" && f.duration_minutes !== null && f.duration_minutes !== undefined) {
            durationMinutes = parseInt(f.duration_minutes, 10);
            if (!Number.isFinite(durationMinutes) || durationMinutes < 0) {
                this.notification.add(_t("Thời gian thực hiện phải là số phút nguyên (≥ 0)."), {
                    type: "warning",
                });
                return;
            }
        }
        this.state.saving = true;
        try {
            const payload = {
                name: f.name.trim(),
                deadline: deadlineIso,
                assign_date: assignIso || false,
                priority: f.priority,
                state: f.state,
                note: f.note,
                work_group_id: f.work_group_id ? Number(f.work_group_id) : false,
                duration_minutes: durationMinutes,
            };
            if (this.state.editingTaskId) {
                const pctRaw = f.completion_percent;
                const pct =
                    pctRaw === "" || pctRaw === null || pctRaw === undefined
                        ? 0
                        : parseInt(pctRaw, 10);
                if (!Number.isFinite(pct) || pct < 0 || pct > 100) {
                    this.notification.add(_t("% hoàn thành phải từ 0 đến 100."), {
                        type: "warning",
                    });
                    this.state.saving = false;
                    return;
                }
                payload.completion_percent = pct;
                await this.orm.call("daily.task", "update_from_manager", [
                    [this.state.editingTaskId],
                    payload,
                ]);
                this.state.editingTaskId = false;
                this.state.showTaskForm = false;
                this._setForm(this.emptyForm());
                await this.load();
                await this.loadMonthlySummary();
                this.notification.add(_t("Đã cập nhật công việc."), { type: "success" });
            } else {
                await this.orm.call("daily.task", "create_from_employee", [payload]);
                this._setForm(this.emptyForm());
                this.state.showTaskForm = false;
                await this.load();
                await this.loadMonthlySummary();
                this.notification.add(_t("Đã thêm công việc của bạn."), { type: "success" });
            }
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không thể lưu công việc."), {
                type: "danger",
            });
        } finally {
            this.state.saving = false;
        }
    }

    async onExportTasksExcel() {
        const ids = this.filteredTasks.map((t) => t.id);
        if (!ids.length) {
            this.notification.add(_t("Không có công việc để xuất."), { type: "warning" });
            return;
        }
        try {
            const res = await this.orm.call("daily.task", "export_my_tasks_xlsx", [
                ids,
                "DANH SÁCH CÔNG VIỆC - " + (this.listMonthLabel || ""),
            ]);
            const bytes = Uint8Array.from(atob(res.data), (c) => c.charCodeAt(0));
            const blob = new Blob([bytes], {
                type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            });
            const url = URL.createObjectURL(blob);
            const link = document.createElement("a");
            link.href = url;
            link.download = res.filename || "Danh_sach_cong_viec.xlsx";
            document.body.appendChild(link);
            link.click();
            link.remove();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không thể xuất Excel."), { type: "danger" });
        }
    }

    async onDurationChange(task, ev) {
        const raw = ev.target.value;
        const minutes = raw === "" ? 0 : parseInt(raw, 10);
        if (!Number.isFinite(minutes) || minutes < 0) {
            this.notification.add(_t("Thời gian phải là số phút nguyên (≥ 0)."), { type: "warning" });
            await this.load();
            return;
        }
        try {
            const updated = await this.orm.call("daily.task", "update_from_manager", [
                [task.id],
                { duration_minutes: minutes },
            ]);
            const idx = this.state.tasks.findIndex((t) => t.id === task.id);
            if (idx >= 0) {
                this.state.tasks[idx] = {
                    ...updated,
                    stt: this.state.tasks[idx].stt || idx + 1,
                };
            }
            this.state.totalDurationMinutes = this.state.tasks.reduce(
                (sum, t) => sum + (Number(t.duration_minutes) || 0),
                0
            );
            this.state.totalDurationHours = Number(
                (this.state.totalDurationMinutes / 60).toFixed(2)
            );
            this._refreshCompletionAvg();
            await this.loadMonthlySummary();
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không thể cập nhật thời gian."), {
                type: "danger",
            });
            await this.load();
        }
    }

    async onNameChange(task, ev) {
        const name = String(ev.target.value || "").trim();
        if (!name) {
            this.notification.add(_t("Tên công việc không được để trống."), { type: "warning" });
            ev.target.value = task.name || "";
            return;
        }
        if (name === (task.name || "").trim()) {
            return;
        }
        try {
            const updated = await this.orm.call("daily.task", "update_from_manager", [
                [task.id],
                { name },
            ]);
            const idx = this.state.tasks.findIndex((t) => t.id === task.id);
            if (idx >= 0) {
                this.state.tasks[idx] = {
                    ...updated,
                    stt: this.state.tasks[idx].stt || idx + 1,
                };
            }
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không thể cập nhật tên công việc."), {
                type: "danger",
            });
            await this.load();
        }
    }

    async onNoteChange(task, ev) {
        if (task?.can_edit_note === false) {
            this.notification.add(_t("Bạn không có quyền sửa ghi chú công việc này."), {
                type: "warning",
            });
            await this.load();
            return;
        }
        const note = String(ev.target.value || "");
        try {
            const updated = await this.orm.call("daily.task", "update_from_manager", [
                [task.id],
                { note },
            ]);
            const idx = this.state.tasks.findIndex((t) => t.id === task.id);
            if (idx >= 0) {
                this.state.tasks[idx] = {
                    ...updated,
                    stt: this.state.tasks[idx].stt || idx + 1,
                };
            }
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không thể cập nhật ghi chú."), {
                type: "danger",
            });
            await this.load();
        }
    }

    _refreshCompletionAvg() {
        const tasks = this.state.tasks || [];
        if (!tasks.length) {
            this.state.completionPercentAvg = 0;
            return;
        }
        const sum = tasks.reduce((s, t) => s + (Number(t.completion_percent) || 0), 0);
        this.state.completionPercentAvg = Math.round((sum / tasks.length) * 10) / 10;
    }

    formatAvgCompletion() {
        const v = Number(this.state.completionPercentAvg) || 0;
        return Number.isInteger(v) ? String(v) : v.toFixed(1);
    }

    async onCompletionChange(task, ev) {
        const raw = ev.target.value;
        const pct = raw === "" ? 0 : parseInt(raw, 10);
        if (!Number.isFinite(pct) || pct < 0 || pct > 100) {
            this.notification.add(_t("% hoàn thành phải từ 0 đến 100."), { type: "warning" });
            await this.load();
            return;
        }
        try {
            const updated = await this.orm.call("daily.task", "update_from_manager", [
                [task.id],
                { completion_percent: pct },
            ]);
            if (updated.state === "done") {
                // Hoàn thành → ẩn khỏi Danh sách công việc ngay (xem ở bảng tổng tháng / việc đã hoàn thành)
                this._removeDoneRow(task, updated);
                this._refreshCompletionAvg();
                await this.loadMonthlySummary();
                this.notification.add(
                    _t("Đạt 100% — đã hoàn thành ngày %s.", updated.date_done_display || ""),
                    { type: "success" }
                );
                return;
            }
            const idx = this.state.tasks.findIndex((t) => t.id === task.id);
            if (idx >= 0) {
                this.state.tasks[idx] = {
                    ...updated,
                    stt: this.state.tasks[idx].stt || idx + 1,
                };
            }
            this._refreshCompletionAvg();
            await this.loadMonthlySummary();
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không thể cập nhật % hoàn thành."), {
                type: "danger",
            });
            await this.load();
        }
    }

    async onWorkGroupChange(task, ev) {
        const wgId = ev.target.value ? Number(ev.target.value) : false;
        try {
            const updated = await this.orm.call("daily.task", "update_from_manager", [
                [task.id],
                { work_group_id: wgId },
            ]);
            const idx = this.state.tasks.findIndex((t) => t.id === task.id);
            if (idx >= 0) {
                this.state.tasks[idx] = {
                    ...updated,
                    stt: this.state.tasks[idx].stt || idx + 1,
                };
            }
            // Đồng bộ cột Nhóm công việc ở bảng tổng tháng
            const mIdx = this.state.monthRows.findIndex((r) => r.id === task.id);
            if (mIdx >= 0) {
                this.state.monthRows[mIdx] = {
                    ...this.state.monthRows[mIdx],
                    work_group_id: updated.work_group_id,
                    work_group_label: updated.work_group_label || "",
                };
            }
            await this.loadMonthlySummary();
        } catch (e) {
            this.notification.add(e?.data?.message || _t("Không thể cập nhật nhóm công việc."), {
                type: "danger",
            });
            await this.load();
            await this.loadMonthlySummary();
        }
    }

    _replaceTaskRow(task, updated) {
        const idx = this.state.tasks.findIndex((t) => t.id === task.id);
        if (idx >= 0) {
            this.state.tasks[idx] = {
                ...updated,
                stt: this.state.tasks[idx].stt || idx + 1,
            };
        }
    }

    /** Cột Hạng mục: tên hạng mục (bỏ số thứ tự «1.» / «III.») + tên chi tiết hạng mục. */
    taskCategory(task) {
        const raw = (task.work_group_label || task.category_name || "").trim();
        return raw.replace(new RegExp("^(?:(?:\\d+|[IVXLCDM]+)[.)]\\s+)+"), "").toUpperCase();
    }

    taskDetail(task) {
        // Phân công theo hạng mục (không chọn chi tiết): chỉ hiện hạng mục
        if (task.team_work_no_detail) {
            return "";
        }
        const d = (task.work_group_task_name || "").trim();
        return d && d.toLowerCase() !== (task.name || "").trim().toLowerCase() ? d : "";
    }

    /** Việc vừa hoàn thành: bỏ khỏi Danh sách công việc, đánh lại STT, cập nhật số việc đã hoàn thành. */
    _removeDoneRow(task, updated) {
        this.state.tasks = this.state.tasks
            .filter((t) => t.id !== task.id)
            .map((t, i) => ({ ...t, stt: i + 1 }));
        this.state.doneCount = (this.state.doneCount || 0) + 1;
        if (Array.isArray(this.state.doneTasks) && updated) {
            this.state.doneTasks = [updated, ...this.state.doneTasks.filter((t) => t.id !== updated.id)];
        }
    }

    async onStateChange(task, ev) {
        const stateVal = ev.target.value;
        if (stateVal === "__late") {
            // "Trễ hạn" chỉ hiển thị tự động, không phải trạng thái lưu
            return;
        }
        try {
            const updated = await this.orm.call("daily.task", "update_from_manager", [
                [task.id],
                { state: stateVal },
            ]);
            if (stateVal === "done") {
                // Hoàn thành → ẩn khỏi Danh sách công việc ngay (xem ở bảng tổng tháng / việc đã hoàn thành)
                this._removeDoneRow(task, updated);
                this._refreshCompletionAvg();
                await this.loadMonthlySummary();
                this.notification.add(
                    _t("Đã hoàn thành ngày %s.", updated.date_done_display || ""),
                    { type: "success" }
                );
            } else {
                const idx = this.state.tasks.findIndex((t) => t.id === task.id);
                if (idx >= 0) {
                    this.state.tasks[idx] = {
                        ...updated,
                        stt: this.state.tasks[idx].stt || idx + 1,
                    };
                }
                await this.loadMonthlySummary();
                this.notification.add(_t("Đã cập nhật trạng thái."), { type: "success" });
            }
        } catch (e) {
            this.notification.add(_t("Không thể cập nhật trạng thái."), { type: "danger" });
            await this.load();
        }
    }

    /** Số ngày trễ: chưa hoàn thành và hôm nay > Deadline (tự tính theo ngày hiện tại). */
    stateLateDays(task) {
        if (!task?.deadline || task.state === "done") {
            return 0;
        }
        const today = this._formatIsoDate(new Date());
        if (task.deadline >= today) {
            return 0;
        }
        const diff = (Date.parse(today) - Date.parse(task.deadline)) / 86400000;
        return Math.max(1, Math.round(diff));
    }

    stateSelectClass(state) {
        return (
            {
                done: "o_ews_state_done",
                in_progress: "o_ews_state_progress",
                not_started: "o_ews_state_todo",
            }[state] || "o_ews_state_todo"
        );
    }

    stateBadgeClass(state) {
        return (
            {
                done: "o_ews_state_badge_done",
                in_progress: "o_ews_state_badge_progress",
                not_started: "o_ews_state_badge_todo",
            }[state] || "o_ews_state_badge_todo"
        );
    }

    priorityClass(priority) {
        return (
            {
                high: "o_ews_badge_high",
                medium: "o_ews_badge_medium",
                low: "o_ews_badge_low",
            }[priority] || "o_ews_badge_medium"
        );
    }

    discussionBadge(task) {
        return Number(task.discussion_unread || 0) || Number(task.discussion_count || 0) || 0;
    }

    async openDiscussion(task) {
        if (!task?.id) {
            return;
        }
        this.state.chat.open = true;
        this.state.chat.loading = true;
        this.state.chat.taskId = task.id;
        this.state.chat.taskName = task.name || "";
        this.state.chat.assigneeName = task.assigned_by_name
            ? `Người giao: ${task.assigned_by_name}`
            : "";
        this.state.chat.draft = "";
        this.state.chat.messages = [];
        try {
            const data = await this.orm.call("daily.task", "get_task_discussion", [
                task.id,
            ]);
            this.state.chat.taskName = data.task_name || task.name || "";
            this.state.chat.messages = data.messages || [];
            for (const row of [...this.state.tasks, ...(this.state.monthRows || [])].filter((t) => t.id === task.id)) {
                row.discussion_count = data.discussion_count || 0;
                row.discussion_unread = 0;
            }
            this._scrollChatToEnd();
        } catch (e) {
            this.notification.add(
                e?.data?.message || _t("Không mở được thảo luận."),
                { type: "danger" }
            );
            this.state.chat.open = false;
        } finally {
            this.state.chat.loading = false;
        }
    }

    /** Realtime: có tin thảo luận mới (bus) → tải lại khung chat đang mở hoặc tăng số tin chưa đọc. */
    async _onDiscussionBus(payload) {
        const taskId = Number(payload?.task_id) || 0;
        if (!taskId) {
            return;
        }
        if (this.state.chat.open && this.state.chat.taskId === taskId) {
            try {
                const data = await this.orm.call("daily.task", "get_task_discussion", [taskId]);
                this.state.chat.messages = data.messages || [];
                for (const row of [...this.state.tasks, ...(this.state.monthRows || [])].filter((t) => t.id === taskId)) {
                    row.discussion_count = data.discussion_count || 0;
                    row.discussion_unread = 0;
                }
                this._scrollChatToEnd();
            } catch {
                /* bỏ qua */
            }
            return;
        }
        for (const row of [...this.state.tasks, ...(this.state.monthRows || [])].filter((t) => t.id === taskId)) {
            row.discussion_count = (Number(row.discussion_count) || 0) + 1;
            row.discussion_unread = (Number(row.discussion_unread) || 0) + 1;
        }
    }

    closeDiscussion() {
        this.state.chat.open = false;
        this.state.chat.draft = "";
        this.state.chat.messages = [];
        this.state.chat.taskId = 0;
    }

    _scrollChatToEnd() {
        requestAnimationFrame(() => {
            const el = this.chatBodyRef.el;
            if (el) {
                el.scrollTop = el.scrollHeight;
            }
        });
    }

    onChatKeydown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            this.sendDiscussion();
        }
    }

    async sendDiscussion() {
        const text = (this.state.chat.draft || "").trim();
        if (!text || !this.state.chat.taskId || this.state.chat.sending) {
            return;
        }
        this.state.chat.sending = true;
        try {
            const data = await this.orm.call("daily.task", "post_task_discussion", [
                this.state.chat.taskId,
                text,
            ]);
            this.state.chat.draft = "";
            this.state.chat.messages = data.messages || [];
            const row = this.state.tasks.find((t) => t.id === this.state.chat.taskId);
            if (row) {
                row.discussion_count = data.discussion_count || 0;
                row.discussion_unread = 0;
            }
            this._scrollChatToEnd();
        } catch (e) {
            this.notification.add(
                e?.data?.message || _t("Không gửi được tin nhắn."),
                { type: "danger" }
            );
        } finally {
            this.state.chat.sending = false;
        }
    }

    monthRowClass(row) {
        // Đã hoàn thành vẫn có thể hiện số ngày trễ — ưu tiên nền xanh
        if (row.state === "done") {
            return "o_ews_excel_row_done";
        }
        if (row.is_overdue) {
            return "o_ews_excel_row_overdue";
        }
        return "";
    }
}

registry.category("actions").add("daily_work_employee_ws", DailyWorkEmployeeWs);
registry.category("actions").add("daily_work_today", DailyWorkEmployeeWs);
