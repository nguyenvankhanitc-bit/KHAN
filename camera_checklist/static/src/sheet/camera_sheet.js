/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { user } from "@web/core/user";
import { Component, onWillStart, useEffect, useState } from "@odoo/owl";

export const STORE_COLORS = {
    1: ["#c0392b", "#fdecea"],
    2: ["#e67e22", "#fff1e0"],
    3: ["#d4a017", "#fff8dc"],
    4: ["#2e86c1", "#e8f4fc"],
    5: ["#6c3483", "#f5eef8"],
    6: ["#c0392b", "#fdecea"],
    7: ["#148f77", "#e8f8f5"],
    8: ["#2c3e50", "#eef2f5"],
    9: ["#c2185b", "#fce4ec"],
    10: ["#1e8449", "#e8f8ef"],
    11: ["#7d3c98", "#f5eef8"],
};

// Ô tiêu chí nhân viên là văn bản: có chữ mô tả lỗi thì tính vi phạm; trống / "Không" / "Đúng" / "OK"... thì không
const NO_VIOLATION_TEXTS = new Set([
    "", "-", "--", "0", "k", "ko", "không", "khong", "đúng", "dung", "đạt", "dat",
    "ok", "xong", "bình thường", "binh thuong", "bt", "correct", "done",
]);
const LEGACY_RESULT_TEXT = { violation: "Vi phạm", khong: "Không", correct: "Đúng", done: "Xong" };

function isViolationText(text) {
    return !NO_VIOLATION_TEXTS.has(String(text || "").trim().toLowerCase());
}

function m2o(value) {
    if (!value) {
        return { id: false, name: "" };
    }
    if (Array.isArray(value)) {
        return { id: value[0], name: value[1] || "" };
    }
    return { id: value.id, name: value.display_name || value.name || "" };
}

function floatToTime(value) {
    if (!value) {
        return "";
    }
    let hours = Math.floor(value);
    let minutes = Math.round((value - hours) * 60);
    if (minutes === 60) {
        hours += 1;
        minutes = 0;
    }
    return `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}`;
}

export class CameraChecklistSheet extends Component {
    static template = "camera_checklist.Sheet";
    static props = {
        record: Object,
        readonly: { type: Boolean, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.STORE_COLORS = STORE_COLORS;
        this.hours24 = Array.from({ length: 24 }, (_, index) => String(index).padStart(2, "0"));
        this.minutes60 = Array.from({ length: 60 }, (_, index) => String(index).padStart(2, "0"));
        this.detailEvalGroups = [
            {
                key: "uniform",
                label: "Đồng phục",
                items: [
                    { key: "ao_lug", label: "Áo LUG" },
                    { key: "ao_lusseti", label: "Áo Lusseti" },
                    { key: "ao_somi_den", label: "Áo sơ mi đen" },
                    { key: "ao_somi_trang", label: "Áo sơ mi trắng" },
                ],
            },
            {
                key: "hygiene",
                label: "Vệ sinh",
                items: [
                    { key: "lau_san", label: "Lau sàn" },
                    { key: "vs_buc", label: "Vệ sinh bục" },
                    { key: "vs_ke", label: "VS kệ trưng bày" },
                ],
            },
            {
                key: "goods",
                label: "Hàng hóa",
                items: [
                    { key: "hang_hoa", label: "Hàng hóa" },
                    { key: "cua_kinh", label: "Cửa kính" },
                ],
            },
        ];
        this.noSaleCols = [
            { key: "customer_count", label: "Số lượt khách", type: "number" },
            { key: "bill_count", label: "Số bill", type: "number" },
            { key: "note", label: "Ghi chú", type: "text" },
            { key: "vali", label: "Vali", type: "number" },
            { key: "balo", label: "Balo", type: "number" },
            { key: "phu_kien", label: "Phụ kiện", type: "number" },
            { key: "tui", label: "Túi", type: "number" },
            { key: "giay", label: "Giày", type: "number" },
            { key: "goi_co", label: "Gối cổ", type: "number" },
        ];
        this.hygieneItems = [
            { key: "lau_san", label: "Lau sàn" },
            { key: "ve_sinh_buc", label: "Vệ sinh bục" },
            { key: "vs_ke_trung_bay", label: "VS kệ trưng bày" },
            { key: "hang_hoa", label: "Hàng hóa" },
            { key: "cua_kinh", label: "Cửa kính" },
        ];
        this.uniformOptions = [
            { value: "", label: "-- Chọn --" },
            { value: "ao_lug", label: "Áo LUG" },
            { value: "ao_lusseti", label: "Áo Lusseti" },
            { value: "ao_somi_den", label: "Áo sơ mi đen" },
            { value: "ao_somi_trang", label: "Áo sơ mi trắng" },
            { value: "khac", label: "Sai / Khác" },
        ];
        this.salesProductCols = [
            { key: "vali", label: "Vali" },
            { key: "balo", label: "Balo" },
            { key: "phu_kien", label: "Phụ kiện" },
            { key: "tui", label: "Túi" },
            { key: "giay", label: "Giày" },
            { key: "goi_co", label: "Gối cổ" },
        ];
        this.handlingOptions = [
            "Đạt chuẩn / Khen thưởng",
            "Nhắc nhở",
            "Lập biên bản",
            "Gửi email cửa hàng",
            "Nhập HRM",
            "Yêu cầu check lại",
            "Không cần xử lý",
        ];
        this.storeSectionDefs = [
            { scope: "goods", roman: "II", title: "HÀNG HÓA", tone: "goods" },
            { scope: "business", roman: "III", title: "KINH DOANH", tone: "business" },
            { scope: "store", roman: "IV", title: "CỬA HÀNG", tone: "store" },
            { scope: "ops", roman: "V", title: "VẬN HÀNH BẢO TRÌ", tone: "ops" },
        ];
        this.state = useState({
            criteria: [],
            results: {},
            criterionDraft: {},
            statusDraft: {},
            noteDraft: {},
            openStores: {},
            openBSections: {
                staff: true,
                goods: true,
                business: true,
                store: true,
                ops: true,
                conclusion: true,
            },
            selectedStore: false,
            selectedBStoreId: false,
            region: "",
            regionTabs: [],
            regionBusy: false,
            conclusionDraft: {},
            storeSheetDraft: {},
            alertMsg: "",
            extra: { schedules: {}, store_results: {} },
            taskStatusOptions: {},
            dirty: false,
            saving: false,
            isManager: false,
        });
        onWillStart(async () => {
            this.state.isManager = await user.hasGroup("camera_checklist.group_camera_manager");
            // Cột Tên nhân viên lấy từ Lịch ca hôm nay theo từng cửa hàng
            if (this.props.record.resId) {
                try {
                    const changed = await this.orm.call("camera.daily.check", "action_sync_schedule_staff", [[this.props.record.resId]]);
                    if (changed) {
                        await this.props.record.load();
                    }
                } catch (error) {
                    console.warn("Không đồng bộ được nhân sự từ Lịch ca", error);
                }
            }
            await Promise.all([
                this.loadCriteria(),
                this.loadExtra(),
                this.loadTaskStatusOptions(),
                this.loadRegionTabs(),
            ]);
        });
        useEffect(() => {
            for (const el of document.querySelectorAll(".o_cam_note_box")) {
                this.fitNote(el);
            }
        });
        // Chuyển sang phiếu khác (pager) thì tải lại lịch và tiêu chí cửa hàng
        let lastResId = this.props.record.resId;
        useEffect(
            (resId) => {
                if (resId !== lastResId) {
                    lastResId = resId;
                    this.state.region = "";
                    this.loadRegionTabs();
                    this.loadCriteria();
                    this.loadExtra();
                    this.loadTaskStatusOptions();
                }
            },
            () => [this.props.record.resId]
        );
    }

    get isManager() {
        return this.state.isManager;
    }

    fitNote(el) {
        if (!el) {
            return;
        }
        el.style.height = "auto";
        el.style.height = `${el.scrollHeight}px`;
    }

    get viewOnly() {
        const rec = this.props.record;
        return Boolean(rec?.context?.camera_sheet_readonly || rec?.model?.config?.context?.camera_sheet_readonly);
    }

    get locked() {
        return this.props.record.data.state === "confirmed" || this.viewOnly;
    }

    get taskList() {
        return this.props.record.data.task_line_ids;
    }

    get staffList() {
        return this.props.record.data.staff_line_ids;
    }

    get currentRegion() {
        const tabs = this.state.regionTabs || [];
        if (this.state.region && tabs.some((t) => t.value === this.state.region)) {
            return this.state.region;
        }
        const own = this.props.record?.data?.region;
        if (own && tabs.some((t) => t.value === own)) {
            return own;
        }
        return tabs[0]?.value || "";
    }

    async loadRegionTabs() {
        const id = this.props.record?.resId;
        if (!id) {
            return;
        }
        try {
            this.state.regionTabs = await this.orm.call("camera.daily.check", "get_region_tabs", [[id]]);
        } catch (_err) {
            this.state.regionTabs = [];
        }
    }

    async selectRegionTab(tab) {
        if (this.state.regionBusy || tab.value === this.currentRegion) {
            return;
        }
        this.state.regionBusy = true;
        try {
            const has = this.allStores.some((s) => s.region === tab.value);
            if (!has) {
                await this.orm.call("camera.daily.check", "action_add_region_stores", [[this.props.record.resId], tab.value]);
                await this.props.record.load();
                await this.loadExtra();
            }
            this.state.region = tab.value;
            this.state.selectedStore = false;
            this.state.selectedBStoreId = false;
        } catch (error) {
            this.notifyError(error);
        } finally {
            this.state.regionBusy = false;
        }
    }

    get stores() {
        const region = this.currentRegion;
        return this.allStores.filter((s) => !region || !s.region || s.region === region);
    }

    get allStores() {
        const map = new Map();
        const lines = [
            ...(this.taskList?.records || []),
            ...(this.staffList?.records || []),
        ];
        for (const line of lines) {
            const store = m2o(line.data.store_id);
            if (!store.id || map.has(store.id)) {
                continue;
            }
            map.set(store.id, {
                id: store.id,
                name: store.name,
                color: line.data.store_color || 0,
                sequence: line.data.store_sequence || 0,
                region: line.data.store_region || "",
            });
        }
        return [...map.values()].sort((a, b) => a.sequence - b.sequence || a.name.localeCompare(b.name));
    }

    get taskRows() {
        const rows = new Map();
        for (const line of this.taskList?.records || []) {
            const task = m2o(line.data.task_template_id);
            const store = m2o(line.data.store_id);
            if (!task.id || !store.id) {
                continue;
            }
            if (!rows.has(task.id)) {
                const kind = line.data.task_kind;
                const fromState = this.state.taskStatusOptions[task.id];
                let statusOptions = Array.isArray(fromState) ? fromState : [];
                if (!statusOptions.length) {
                    try {
                        statusOptions = JSON.parse(line.data.status_options_json || "[]");
                    } catch (_err) {
                        statusOptions = [];
                    }
                }
                rows.set(task.id, {
                    id: task.id,
                    name: task.name,
                    sequence: line.data.sequence || 0,
                    timeFrom: line.data.time_from || 0,
                    timeTo: line.data.time_to || 0,
                    timeLabel: `${floatToTime(line.data.time_from)} - ${floatToTime(line.data.time_to)}`,
                    taskKind: kind && kind !== "normal" ? kind : false,
                    statusOptions,
                    cells: {},
                    note: "",
                });
            }
            const row = rows.get(task.id);
            row.cells[store.id] = line;
            if (!row.note && line.data.note) {
                row.note = line.data.note;
            }
        }
        return [...rows.values()].sort((a, b) => a.sequence - b.sequence);
    }

    get staffRows() {
        const rows = [];
        const lines = [...(this.staffList?.records || [])].sort((a, b) => {
            const seq = (a.data.store_sequence || 0) - (b.data.store_sequence || 0);
            if (seq) {
                return seq;
            }
            return (a.resId || 0) - (b.resId || 0);
        });
        let index = 1;
        for (const line of lines) {
            const store = m2o(line.data.store_id);
            rows.push({
                index,
                line,
                storeId: store.id,
                storeName: store.name,
            });
            index += 1;
        }
        return rows;
    }

    /** Cửa hàng được chọn sẵn khi mở phiếu từ Danh sách lịch check (nút Xem chi tiết). */
    get contextStoreId() {
        const rec = this.props.record;
        return Number(rec?.context?.camera_store_id || rec?.model?.config?.context?.camera_store_id) || 0;
    }

    // ----- Cửa hàng đang chọn (bảng B) -----
    get selectedStoreId() {
        const stores = this.stores;
        if (!this.state.selectedStore) {
            const wanted = this.contextStoreId;
            if (wanted && stores.some((store) => store.id === wanted)) {
                return wanted;
            }
        }
        if (stores.some((store) => store.id === this.state.selectedStore)) {
            return this.state.selectedStore;
        }
        return stores.length ? stores[0].id : false;
    }

    get selectedStore() {
        return this.stores.find((store) => store.id === this.selectedStoreId) || null;
    }

    selectStore(storeId) {
        this.state.selectedStore = storeId;
    }

    moveStore(step) {
        const stores = this.stores;
        if (!stores.length) {
            return;
        }
        const index = stores.findIndex((store) => store.id === this.selectedStoreId);
        this.state.selectedStore = stores[(index + step + stores.length) % stores.length].id;
    }

    storeDotStyle(store) {
        const pair = STORE_COLORS[store.color] || ["#5b7c99", "#f4f7fb"];
        return `background:${pair[0]};`;
    }

    /** Bảng B: nhóm nhân sự theo từng cửa hàng (mở/đóng được). */
    get staffGroups() {
        const groups = [];
        const map = new Map();
        for (const store of this.stores) {
            const group = { store, rows: [] };
            map.set(store.id, group);
            groups.push(group);
        }
        for (const row of this.staffRows) {
            if (!map.has(row.storeId)) {
                const group = {
                    store: { id: row.storeId, name: row.storeName, color: 0 },
                    rows: [],
                };
                map.set(row.storeId, group);
                groups.push(group);
            }
            map.get(row.storeId).rows.push(row);
        }
        return groups;
    }

    isStoreOpen(storeId) {
        return Boolean(this.state.openStores[storeId]);
    }

    toggleStore(storeId) {
        this.state.openStores = {
            ...this.state.openStores,
            [storeId]: !this.state.openStores[storeId],
        };
    }

    // ----- Bảng A: ô trạng thái theo cửa hàng -----
    /** Loại từ Cài đặt (Tên công việc Bảng A); No sale / Chi tiết gắn lịch phân ngày. */
    taskKind(row) {
        if (row?.taskKind) {
            return row.taskKind;
        }
        const name = (row?.name || "").toLowerCase();
        if (name.includes("no sale")) {
            return "no_sale";
        }
        if (name.includes("chi tiết")) {
            return "detail";
        }
        return false;
    }

    /**
     * Cửa hàng được phân lịch đúng loại (No sale / Chi tiết) trong ngày phiếu
     * → hiện badge; không phân → chỉ hiện "–". Đầu việc thường vẫn hiện dropdown trạng thái.
     */
    isTaskAssigned(row, store) {
        if (!row || !store || !row.cells[store.id]) {
            return false;
        }
        const kind = this.taskKind(row);
        if (!kind) {
            return true;
        }
        return Boolean(this.scheduleFor(row, store));
    }

    /** Dòng No sale / Chi tiết chỉ hiện badge lịch (không có tiêu chí select). */
    isScheduleOnlyRow(row) {
        return Boolean(this.taskKind(row));
    }

    /** Tiêu chí từ Cài đặt → Tên công việc Bảng A (theo từng công việc). */
    rowStatusOptions(row) {
        if (!row) {
            return [];
        }
        const fromState = this.state.taskStatusOptions[row.id];
        if (Array.isArray(fromState) && fromState.length) {
            return fromState;
        }
        if (Array.isArray(row.statusOptions) && row.statusOptions.length) {
            return row.statusOptions;
        }
        return [];
    }

    hasStatusSelect(row) {
        return !this.isScheduleOnlyRow(row) && this.rowStatusOptions(row).length > 0;
    }

    selectStatusValue(line, row) {
        const status = this.lineStatus(line);
        const codes = this.rowStatusOptions(row).map((opt) => opt.code);
        if (codes.includes(status)) {
            return status;
        }
        return codes.includes("pending") ? "pending" : codes[0] || "";
    }

    /** Tải tiêu chí từng công việc bảng A (không phụ thuộc field computed trên x2many). */
    async loadTaskStatusOptions() {
        try {
            const templates = await this.orm.searchRead(
                "camera.task.template",
                [["active", "=", true]],
                ["status_option_ids"]
            );
            const optionIds = [...new Set(templates.flatMap((item) => item.status_option_ids || []))];
            const options = optionIds.length
                ? await this.orm.searchRead(
                      "camera.task.cell.option",
                      [["id", "in", optionIds]],
                      ["code", "name", "sequence"]
                  )
                : [];
            const byId = Object.fromEntries(options.map((opt) => [opt.id, opt]));
            const map = {};
            for (const template of templates) {
                map[template.id] = (template.status_option_ids || [])
                    .map((id) => byId[id])
                    .filter(Boolean)
                    .sort((a, b) => (a.sequence || 0) - (b.sequence || 0) || a.id - b.id)
                    .map((opt) => ({ code: opt.code, name: opt.name }));
            }
            this.state.taskStatusOptions = map;
        } catch (error) {
            this.state.taskStatusOptions = {};
            this.notifyError(error);
        }
    }

    /** Lịch No sale / Chi tiết của đúng cửa hàng × đúng dòng công việc. */
    scheduleFor(row, store) {
        const kind = this.taskKind(row);
        if (!kind || !store) {
            return null;
        }
        return this.storeSchedules(store.id).find((item) => item.type === kind) || null;
    }

    scheduleBadge(row, store) {
        const sched = this.scheduleFor(row, store);
        if (!sched) {
            return "";
        }
        return sched.type === "no_sale" ? "No sale" : "Chi tiết";
    }

    /** Các dòng task-line được tính % / tick Tất cả (bỏ cửa hàng không phân lịch + dòng chỉ badge). */
    assignedLines(row) {
        if (!row || this.isScheduleOnlyRow(row)) {
            return [];
        }
        return Object.entries(row.cells)
            .filter(([storeId, line]) => line && this.isTaskAssigned(row, { id: Number(storeId) }))
            .map(([, line]) => line);
    }

    cellClass(row, store) {
        if (!this.isTaskAssigned(row, store)) {
            return "o_cam_cell o_cam_status_na";
        }
        const kind = this.taskKind(row);
        if (kind) {
            return `o_cam_cell o_cam_cell_sched is-${kind}`;
        }
        const status = this.lineStatus(row.cells[store.id]);
        return `o_cam_cell o_cam_status_${status}`;
    }

    // ----- Lịch No sale / Chi tiết trong ngày -----
    async loadExtra() {
        const checkId = this.props.record.resId;
        if (!checkId) {
            this.state.extra = { schedules: {}, store_results: {} };
            return;
        }
        try {
            const data = await this.orm.call("camera.daily.check", "get_sheet_extra", [[checkId]]);
            this.state.extra = {
                schedules: data?.schedules || {},
                store_results: data?.store_results || {},
                schedule_dates: data?.schedule_dates || {},
                inspector_job: data?.inspector_job || "Nhân viên camera",
                inspector_id: data?.inspector_id || false,
                saved_at: data?.saved_at || "",
            };
        } catch (error) {
            this.state.extra = { schedules: {}, store_results: {} };
            this.notifyError(error);
        }
    }

    storeSchedules(storeId) {
        const schedules = this.state.extra?.schedules || {};
        return schedules[String(storeId)] || schedules[storeId] || [];
    }

    scheduleTypeLabel(sched) {
        return sched.type === "no_sale" ? "No sale" : "Chi tiết";
    }

    isScheduleLocked(sched) {
        return this.locked || ["submitted", "approved"].includes(sched.state);
    }

    conversion(sched) {
        const customers = Number(sched.customer_count) || 0;
        const bills = Number(sched.bill_count) || 0;
        return customers ? `${Math.round((bills / customers) * 100)}%` : "–";
    }

    async setSchedule(sched, field, ev) {
        const raw = ev.target.value;
        const value = ["customer_count", "bill_count"].includes(field) ? Math.max(0, parseInt(raw, 10) || 0) : raw;
        try {
            await this.orm.write("camera.check.schedule", [sched.id], { [field]: value });
            sched[field] = value;
        } catch (error) {
            ev.target.value = sched[field];
            this.notifyError(error);
        }
    }

    async submitSchedule(sched) {
        try {
            await this.orm.call("camera.check.schedule", "action_submit", [[sched.id]]);
            await this.loadExtra();
            this.notification.add("Đã gửi báo cáo cho admin duyệt.", { type: "success" });
        } catch (error) {
            this.notifyError(error);
        }
    }

    // ----- Tiêu chí cấp cửa hàng -----
    storeCriterionResult(storeId, criterionId) {
        return this.state.extra.store_results[String(storeId)]?.[String(criterionId)]?.result || "";
    }

    storeCriterionNote(storeId, criterionId) {
        return this.state.extra.store_results[String(storeId)]?.[String(criterionId)]?.note || "";
    }

    async setStoreCriterion(storeId, criterionId, values) {
        const checkId = this.props.record.resId;
        if (!checkId) {
            this.notification.add("Lưu phiếu trước khi chấm tiêu chí cửa hàng.", { type: "warning" });
            return;
        }
        try {
            await this.orm.call("camera.daily.check", "set_store_criterion", [[checkId], storeId, criterionId, values]);
            const results = { ...this.state.extra.store_results };
            const store = { ...(results[String(storeId)] || {}) };
            store[String(criterionId)] = { ...(store[String(criterionId)] || {}), ...values };
            results[String(storeId)] = store;
            this.state.extra = { ...this.state.extra, store_results: results };
        } catch (error) {
            this.notifyError(error);
        }
    }

    notifyError(error) {
        const message = error?.data?.message || error?.message || "Không lưu được.";
        this.notification.add(message, { type: "danger" });
    }

    storeStyle(store, part) {
        // Bảng B: mọi cửa hàng dùng xanh giống LUG KDV; bảng A vẫn giữ màu riêng.
        const staffBlue = STORE_COLORS[4];
        const pair = part.startsWith("staff")
            ? staffBlue
            : (STORE_COLORS[store.color] || ["#5b7c99", "#f4f7fb"]);
        if (part === "header" || part === "staff_header") {
            return `background:${pair[0]};color:#fff;`;
        }
        return `background:${pair[1]};`;
    }

    rate(lines) {
        const list = lines.filter(Boolean);
        if (!list.length) {
            return "0%";
        }
        const done = list.filter((line) =>
            ["correct", "violation", "done"].includes(this.lineStatus(line))
        ).length;
        return `${Math.round((done / list.length) * 100)}%`;
    }

    rowRate(row) {
        return this.rate(this.assignedLines(row));
    }

    /** Tổng thời gian khung giờ của dòng công việc (phút). */
    rowTotalMinutes(row) {
        const from = Number(row?.timeFrom) || 0;
        const to = Number(row?.timeTo) || 0;
        const minutes = Math.round((to - from) * 60);
        return minutes > 0 ? minutes : 0;
    }

    /**
     * Tổng trạng thái trên dòng: đếm cửa hàng có lịch No sale/Chi tiết,
     * hoặc số ô Vi phạm với đầu việc thường.
     */
    rowStatusSummary(row) {
        const kind = this.taskKind(row);
        if (kind) {
            let count = 0;
            for (const store of this.stores) {
                if (this.isTaskAssigned(row, store)) {
                    count += 1;
                }
            }
            if (!count) {
                return "—";
            }
            const label = kind === "no_sale" ? "No sale" : "Chi tiết";
            return `${label}: ${count}`;
        }
        const counts = {};
        let total = 0;
        for (const store of this.stores) {
            const line = row.cells[store.id];
            if (!line || !this.isTaskAssigned(row, store)) {
                continue;
            }
            total += 1;
            const status = this.lineStatus(line);
            counts[status] = (counts[status] || 0) + 1;
        }
        if (!total) {
            return "—";
        }
        if (counts.violation) {
            return `Vi phạm: ${counts.violation}/${total}`;
        }
        if (counts.khong) {
            return `Không: ${counts.khong}/${total}`;
        }
        return `OK: ${total}`;
    }

    lineStatus(line) {
        if (!line) {
            return "pending";
        }
        if (Object.prototype.hasOwnProperty.call(this.state.statusDraft, line.id)) {
            return this.state.statusDraft[line.id];
        }
        return line.data.status || "pending";
    }

    rowDone(row) {
        const lines = this.assignedLines(row);
        return lines.length > 0 && lines.every((line) => this.lineStatus(line) === "done");
    }

    get allDone() {
        const lines = this.taskRows.flatMap((row) => this.assignedLines(row));
        return lines.length > 0 && lines.every((line) => this.lineStatus(line) === "done");
    }

    get needsSave() {
        return this.state.dirty || Boolean(this.props.record.dirty);
    }

    rowNote(row) {
        for (const line of Object.values(row.cells)) {
            if (line && Object.prototype.hasOwnProperty.call(this.state.noteDraft, line.id)) {
                return this.state.noteDraft[line.id];
            }
        }
        return row.note || "";
    }

    toggleRow(row, ev) {
        const status = ev.target.checked ? "done" : "pending";
        const next = { ...this.state.statusDraft };
        for (const line of this.assignedLines(row)) {
            next[line.id] = status;
        }
        this.state.statusDraft = next;
        this.state.dirty = true;
    }

    toggleAll(ev) {
        const status = ev.target.checked ? "done" : "pending";
        const next = { ...this.state.statusDraft };
        for (const row of this.taskRows) {
            for (const line of this.assignedLines(row)) {
                next[line.id] = status;
            }
        }
        this.state.statusDraft = next;
        this.state.dirty = true;
    }

    storeRate(storeId) {
        const store = { id: storeId };
        const lines = [];
        for (const row of this.taskRows) {
            if (this.isScheduleOnlyRow(row) || !this.isTaskAssigned(row, store)) {
                continue;
            }
            const line = row.cells[storeId];
            if (line) {
                lines.push(line);
            }
        }
        return this.rate(lines);
    }

    overallRate() {
        return this.rate(this.taskRows.flatMap((row) => this.assignedLines(row)));
    }

    get criteria() {
        return this.state.criteria;
    }

    get staffCriteria() {
        return this.state.criteria.filter((criterion) => criterion.scope === "staff");
    }

    get storeCriteria() {
        return this.state.criteria.filter((criterion) =>
            ["goods", "business", "store", "ops"].includes(criterion.scope)
        );
    }

    get staffColspan() {
        return 8 + this.staffCriteria.length;
    }

    // Mục B chỉ hiện cửa hàng đã được phân No sale / Chi tiết trong Lịch check camera của đúng ngày phiếu;
    // không phân thì cột Cửa hàng để trống
    get bStores() {
        const schedules = this.state.extra?.schedules || {};
        const keep = this.contextStoreId;
        // Cửa hàng đã check xong (mọi lượt No sale / Chi tiết đã báo cáo hoặc duyệt) thì ẩn khỏi danh sách
        return this.stores.filter((s) => {
            const list = schedules[String(s.id)] || [];
            if (!list.length) {
                return false;
            }
            const finished = list.every((x) => x.state === "submitted" || x.state === "approved");
            return !finished || s.id === keep;
        });
    }

    get allBStoresDone() {
        const schedules = this.state.extra?.schedules || {};
        const withSchedule = this.stores.filter((s) => (schedules[String(s.id)] || []).length > 0);
        return withSchedule.length > 0 && !this.bStores.length;
    }

    get selectedBStoreId() {
        const stores = this.bStores;
        if (!this.state.selectedBStoreId && stores.some((s) => s.id === this.contextStoreId)) {
            return this.contextStoreId;
        }
        if (this.state.selectedBStoreId && stores.some((s) => s.id === this.state.selectedBStoreId)) {
            return this.state.selectedBStoreId;
        }
        return stores[0]?.id || false;
    }

    get selectedBStore() {
        const id = this.selectedBStoreId;
        return this.bStores.find((s) => s.id === id) || null;
    }

    selectBStore(storeId) {
        this.state.selectedBStoreId = storeId;
    }

    isBSectionOpen(key) {
        return this.state.openBSections[key] !== false;
    }

    toggleBSection(key, ev) {
        if (ev?.target?.closest?.("button, select, input, a, label")) {
            return;
        }
        this.state.openBSections = {
            ...this.state.openBSections,
            [key]: !this.isBSectionOpen(key),
        };
    }

    criteriaByScope(scope) {
        return this.state.criteria.filter((criterion) => criterion.scope === scope);
    }

    staffRowsForStore(storeId) {
        return this.staffRows.filter((row) => row.storeId === storeId);
    }

    sectionStaffSummary(store) {
        const rows = this.staffRowsForStore(store.id);
        const fail = rows.filter((row) => this.lineViolationCount(row.line) > 0).length;
        const pass = rows.length - fail;
        return `Tổng: ${rows.length} NV · Đạt: ${pass} · Lỗi: ${fail}`;
    }

    sectionStoreSummary(storeId, scope) {
        const list = this.criteriaByScope(scope);
        let fail = 0;
        let pass = 0;
        for (const criterion of list) {
            const result = this.storeCriterionResult(storeId, criterion.id);
            if (result === "violation") {
                fail += 1;
            } else if (result) {
                pass += 1;
            }
        }
        return `Tổng: ${list.length} tiêu chí · Đạt: ${pass} · Lỗi: ${fail}`;
    }

    staffRowResultLabel(line) {
        return this.lineViolationCount(line) > 0 ? "Lỗi" : "Đạt";
    }

    staffRowResultClass(line) {
        return this.lineViolationCount(line) > 0 ? "is-fail" : "is-pass";
    }

    conclusionValue(field) {
        if (Object.prototype.hasOwnProperty.call(this.state.conclusionDraft, field)) {
            return this.state.conclusionDraft[field];
        }
        const data = this.props.record?.data || {};
        if (field === "conclusion_note" || field === "conclusion_video_url") {
            return data[field] || "";
        }
        return data[field] || (field === "conclusion_action" ? "remind" : "low");
    }

    get detailEvalAllItems() {
        return this.detailEvalGroups.flatMap((g) => g.items);
    }

    get checkDateDisplay() {
        const raw = this.props.record?.data?.date;
        if (!raw) {
            return "";
        }
        if (typeof raw === "object" && typeof raw.toFormat === "function") {
            return raw.toFormat("dd/MM/yyyy");
        }
        const s = String(raw);
        if (s.includes("-")) {
            const [y, m, d] = s.slice(0, 10).split("-");
            return `${d}/${m}/${y}`;
        }
        return s;
    }

    get inspectorName() {
        return m2o(this.props.record?.data?.inspector_id).name || "";
    }

    get inspectorAvatarUrl() {
        const id = this.state.extra?.inspector_id || m2o(this.props.record?.data?.inspector_id).id;
        return id ? `/web/image/hr.employee/${id}/avatar_128` : "";
    }

    get inspectorJob() {
        return this.state.extra?.inspector_job || "Nhân viên camera";
    }

    get savedAtLabel() {
        return this.state.extra?.saved_at || "";
    }

    get checkStateMeta() {
        const st = this.props.record?.data?.state || "draft";
        if (st === "done") {
            return { label: "Đã hoàn thành", cls: "is-done", icon: "fa-check-circle" };
        }
        if (st === "confirmed") {
            return { label: "Quản lý xác nhận", cls: "is-done", icon: "fa-check-circle" };
        }
        if (st === "in_progress") {
            return { label: "Đang check", cls: "is-progress", icon: "fa-clock-o" };
        }
        return { label: "Nháp", cls: "is-draft", icon: "fa-pencil" };
    }

    detailEvalVal(line, key) {
        const obj = line?.data?.detail_eval_json;
        return Boolean(obj && obj[key]);
    }

    setDetailEval(line, key, ev) {
        const current = { ...(line?.data?.detail_eval_json || {}) };
        current[key] = Boolean(ev.target.checked);
        return this.setLine(line, { detail_eval_json: current });
    }

    noSaleVal(line, key, type) {
        const obj = line?.data?.nosale_detail_json || {};
        if (Object.prototype.hasOwnProperty.call(obj, key)) {
            return obj[key];
        }
        return type === "number" ? 0 : "";
    }

    setNoSaleVal(line, key, type, ev) {
        const current = { ...(line?.data?.nosale_detail_json || {}) };
        current[key] = type === "number" ? Math.max(0, parseInt(ev.target.value, 10) || 0) : ev.target.value;
        return this.setLine(line, { nosale_detail_json: current });
    }

    async openStaffReport(line) {
        if (!line.resId) {
            const ok = await this.saveSheet();
            if (!ok) {
                return;
            }
        }
        if (!line.resId) {
            return;
        }
        const act = await this.orm.call("camera.daily.staff.line", "action_open_form", [[line.resId]]);
        if (act) {
            await this.action.doAction(act);
        }
    }

    onSelectStoreChange(ev) {
        const id = Number(ev.target.value);
        if (id) {
            this.selectBStore(id);
        }
    }

    onPrintSheet() {
        window.print();
    }

    onExportExcel() {
        const store = this.selectedBStore;
        if (!store) {
            return;
        }
        const rows = this.staffRowsForStore(store.id);
        const uniformMap = Object.fromEntries(this.uniformOptions.map((o) => [o.value, o.label]));
        const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
        const lines = [];
        lines.push(["PHIẾU CHECKLIST CAMERA CỬA HÀNG", store.name, this.checkDateDisplay, this.inspectorName].map(esc).join(","));
        lines.push("");
        lines.push(["1. THÔNG TIN NHÂN VIÊN & ĐỒNG PHỤC"].map(esc).join(","));
        lines.push(["STT", "Mã NV", "Tên nhân viên", "Chức vụ", "Lịch ca", "Giờ vào", "Giờ ra", "Giờ vào TT", "Đồng phục", "Bàn giao quầy / Ghi chú ca"].map(esc).join(","));
        rows.forEach((r, idx) => {
            lines.push([
                idx + 1,
                r.line.data.employee_code || "",
                this.staffName(r.line),
                r.line.data.job_position || "",
                r.line.data.shift_code || "",
                this.timeText(r.line.data.checkin_time),
                this.timeText(r.line.data.checkout_time),
                this.timeText(r.line.data.actual_checkin_time),
                r.line.data.uniform_type ? (uniformMap[r.line.data.uniform_type] || "") : "",
                r.line.data.counter_handover || "",
            ].map(esc).join(","));
        });
        lines.push("");
        lines.push(["2. KHU VỰC VỆ SINH & HÀNG HÓA"].map(esc).join(","));
        lines.push(["Hạng mục đánh giá", ...this.hygieneItems.map((it) => it.label), "Số tiêu chí đạt", "Xếp loại vệ sinh CH"].map(esc).join(","));
        lines.push([
            "Trạng thái đạt",
            ...this.hygieneItems.map((it) => {
                const v = this.hygieneVal(store.id, it.key);
                return v === "yes" ? "Có" : v === "no" ? "Không" : "";
            }),
            `${this.hygienePassCount(store.id)} / ${this.hygieneItems.length} tiêu chí`,
            this.hygieneRank(store.id),
        ].map(esc).join(","));
        lines.push("");
        lines.push(["3. NO SALE / CHI TIẾT BÁN HÀNG TOÀN CỬA HÀNG"].map(esc).join(","));
        lines.push(["Số lượt khách", "Số bill", "Tỷ lệ CR (%)", "Tổng SP bán", ...this.salesProductCols.map((c) => c.label)].map(esc).join(","));
        lines.push([
            this.storeSalesVal(store.id, "customer_count"),
            this.storeSalesVal(store.id, "bill_count"),
            this.storeSalesCR(store.id),
            this.storeSalesTotalItems(store.id),
            ...this.salesProductCols.map((c) => this.storeSalesVal(store.id, c.key)),
        ].map(esc).join(","));
        lines.push([
            "Thời gian bán hàng:", "", "", "",
            ...this.salesProductCols.map((c) => this.storeSalesVal(store.id, "time_" + c.key) || ""),
        ].map(esc).join(","));
        lines.push(["Ghi chú bán hàng:", this.storeSalesVal(store.id, "note") || ""].map(esc).join(","));
        lines.push("");
        lines.push(["4. NHẬN XÉT CHUNG & BIÊN BẢN"].map(esc).join(","));
        lines.push(["Nhận xét chung:", this.storeRemarkVal(store.id, "general_note"), "Số biên bản:", this.storeRemarkVal(store.id, "report_no")].map(esc).join(","));
        lines.push(["Minh chứng Camera:", this.storeRemarkVal(store.id, "evidence"), "File Video/Ảnh:", this.storeRemarkVal(store.id, "video_file")].map(esc).join(","));
        const blob = new Blob(["\uFEFF" + lines.join("\r\n")], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `phieu_check_camera_${store.name.replace(/\s+/g, "_")}_${this.checkDateDisplay.replace(/\//g, "-")}.csv`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
    }

    onWatchVideo() {
        const url = (this.conclusionValue("conclusion_video_url") || "").trim();
        if (url) {
            window.open(url, "_blank", "noopener");
            return;
        }
        this.onEditVideoUrl();
    }

    onEditVideoUrl() {
        if (this.locked) {
            return;
        }
        const current = this.conclusionValue("conclusion_video_url") || "";
        const next = window.prompt("Nhập link video minh chứng Camera (Google Drive / URL):", current);
        if (next !== null) {
            this.setConclusion("conclusion_video_url", next.trim());
        }
    }

    async onResetForm() {
        this.state.statusDraft = {};
        this.state.noteDraft = {};
        this.state.criterionDraft = {};
        this.state.conclusionDraft = {};
        this.state.storeSheetDraft = {};
        this.state.dirty = false;
        await this.props.record.load();
        await Promise.all([this.loadCriteria(), this.loadExtra(), this.loadTaskStatusOptions()]);
        this.notification.add("Đã đặt lại thay đổi chưa lưu.", { type: "info" });
    }

    async onSaveAndComplete() {
        const ok = await this.saveSheet();
        if (!ok) {
            return;
        }
        const checkId = this.props.record.resId;
        const st = this.props.record.data.state;
        if (checkId && ["draft", "in_progress"].includes(st)) {
            try {
                await this.orm.call("camera.daily.check", "action_done", [[checkId]]);
                await this.props.record.load();
                await this.loadExtra();
                this.notification.add("Đã lưu và hoàn thành phiếu.", { type: "success" });
            } catch (error) {
                this.notifyError(error);
            }
        }
    }

    setConclusion(field, value) {
        this.state.conclusionDraft = {
            ...this.state.conclusionDraft,
            [field]: value,
        };
        this.state.dirty = true;
    }

    async flushConclusion() {
        const draft = { ...this.state.conclusionDraft };
        const checkId = this.props.record.resId;
        if (!checkId) {
            return false;
        }
        if (Object.keys(this.state.storeSheetDraft || {}).length) {
            const base = { ...(this.props.record.data.store_sheet_json || {}) };
            for (const [sid, val] of Object.entries(this.state.storeSheetDraft)) {
                base[sid] = val;
            }
            draft.store_sheet_json = base;
        }
        if (!Object.keys(draft).length) {
            return false;
        }
        await this.orm.write("camera.daily.check", [checkId], draft);
        return true;
    }

    storeSheetData(storeId) {
        const sid = String(storeId || "");
        const saved = (this.props.record?.data?.store_sheet_json || {})[sid] || {};
        const draft = (this.state.storeSheetDraft || {})[sid] || {};
        return {
            hygiene: {
                lau_san: "",
                ve_sinh_buc: "",
                vs_ke_trung_bay: "",
                hang_hoa: "",
                cua_kinh: "",
                ...(saved.hygiene || {}),
                ...(draft.hygiene || {}),
            },
            sales: {
                customer_count: 0,
                bill_count: 0,
                vali: 0,
                balo: 0,
                phu_kien: 0,
                tui: 0,
                giay: 0,
                goi_co: 0,
                duration_minutes: 0,
                time_vali: "",
                time_balo: "",
                time_phu_kien: "",
                time_tui: "",
                time_giay: "",
                time_goi_co: "",
                note: "",
                ...(saved.sales || {}),
                ...(draft.sales || {}),
            },
            remark: {
                general_note: "",
                evidence: "",
                handling_action: "Đạt chuẩn / Khen thưởng",
                report_no: "",
                video_file: "",
                files: [],
                report_files: [],
                ...(saved.remark || {}),
                ...(draft.remark || {}),
            },
        };
    }

    updateStoreSheet(storeId, section, field, value) {
        const sid = String(storeId || "");
        const cur = this.storeSheetData(storeId);
        const next = {
            ...cur,
            [section]: {
                ...cur[section],
                [field]: value,
            },
        };
        this.state.storeSheetDraft = {
            ...this.state.storeSheetDraft,
            [sid]: next,
        };
        this.state.dirty = true;
    }

    hygieneVal(storeId, key) {
        return this.storeSheetData(storeId).hygiene[key] || "";
    }

    setHygieneVal(storeId, key, ev) {
        this.updateStoreSheet(storeId, "hygiene", key, ev.target.value || "");
    }

    hygienePassCount(storeId) {
        const h = this.storeSheetData(storeId).hygiene;
        return this.hygieneItems.filter((it) => h[it.key] === "yes").length;
    }

    hygieneRank(storeId) {
        const h = this.storeSheetData(storeId).hygiene;
        const filled = this.hygieneItems.filter((it) => h[it.key]).length;
        if (!filled) {
            return "—";
        }
        const pass = this.hygienePassCount(storeId);
        if (pass === this.hygieneItems.length) {
            return "Đạt chuẩn";
        }
        if (pass >= 3) {
            return "Cần cải thiện";
        }
        return "Chưa đạt";
    }

    storeDurationMinutes(storeId) {
        return Number(this.storeSheetData(storeId).sales.duration_minutes) || 0;
    }

    storeDurationHours(storeId) {
        const hours = this.storeDurationMinutes(storeId) / 60;
        return String(Math.round(hours * 100) / 100);
    }

    setStoreDuration(storeId, ev) {
        const minutes = Math.max(0, parseInt(ev.target.value, 10) || 0);
        this.updateStoreSheet(storeId, "sales", "duration_minutes", minutes);
    }

    storeSalesVal(storeId, key) {
        return this.storeSheetData(storeId).sales[key];
    }

    setStoreSalesVal(storeId, key, isNumber, ev) {
        const val = isNumber ? Math.max(0, parseInt(ev.target.value, 10) || 0) : ev.target.value;
        this.updateStoreSheet(storeId, "sales", key, val);
    }

    storeSalesCR(storeId) {
        const s = this.storeSheetData(storeId).sales;
        const cust = Number(s.customer_count) || 0;
        const bills = Number(s.bill_count) || 0;
        if (!cust) {
            return "0,0%";
        }
        return `${((bills / cust) * 100).toFixed(1).replace(".", ",")}%`;
    }

    storeSalesTotalItems(storeId) {
        const s = this.storeSheetData(storeId).sales;
        return this.salesProductCols.reduce((sum, c) => sum + (Number(s[c.key]) || 0), 0);
    }

    storeRemarkVal(storeId, key) {
        return this.storeSheetData(storeId).remark[key] || "";
    }

    setStoreRemarkVal(storeId, key, ev) {
        this.updateStoreSheet(storeId, "remark", key, ev.target.value);
    }

    openStoreVideo(storeId) {
        const raw = (this.storeRemarkVal(storeId, "evidence") || this.storeRemarkVal(storeId, "video_file") || "").trim();
        if (raw && /^https?:\/\//i.test(raw)) {
            window.open(raw, "_blank", "noopener");
        }
    }

    storeMediaFiles(storeId, kind = "evidence") {
        const files = this.storeSheetData(storeId).remark?.[kind === "report" ? "report_files" : "files"];
        return Array.isArray(files) ? files : [];
    }

    mediaPreviewUrl(file) {
        return `/web/content/${file.id}`;
    }

    mediaDownloadUrl(file) {
        return `/web/content/${file.id}?download=true`;
    }

    async onUploadStoreMedia(storeId, ev, kind = "evidence") {
        const input = ev.target;
        const selected = Array.from(input.files || []);
        input.value = "";
        if (!selected.length) {
            return;
        }
        let checkId = this.props.record.resId;
        if (!checkId) {
            await this.persist();
            checkId = this.props.record.resId;
        }
        if (!checkId) {
            this.notification.add("Vui lòng lưu phiếu trước khi tải tệp.", { type: "warning" });
            return;
        }
        try {
            const added = [];
            for (const file of selected) {
                const b64 = await new Promise((resolve, reject) => {
                    const reader = new FileReader();
                    reader.onload = () => {
                        const res = String(reader.result || "");
                        resolve(res.includes(",") ? res.split(",")[1] : res);
                    };
                    reader.onerror = reject;
                    reader.readAsDataURL(file);
                });
                const item = await this.orm.call(
                    "camera.daily.check",
                    "action_upload_store_media",
                    [[checkId], storeId, file.name, b64, file.type || "", kind]
                );
                if (item) {
                    added.push(item);
                }
            }
            if (added.length) {
                const cur = this.storeMediaFiles(storeId, kind);
                this.updateStoreSheet(storeId, "remark", kind === "report" ? "report_files" : "files", [...cur, ...added]);
                await this.props.record.load();
                this.notification.add(`Đã tải lên ${added.length} tệp.`, { type: "success" });
            }
        } catch (error) {
            this.notifyError(error);
        }
    }

    async onDeleteStoreMedia(storeId, file, kind = "evidence") {
        const checkId = this.props.record.resId;
        if (!checkId || !file?.id) {
            return;
        }
        try {
            await this.orm.call(
                "camera.daily.check",
                "action_delete_store_media",
                [[checkId], storeId, file.id, kind]
            );
            const next = this.storeMediaFiles(storeId, kind).filter((f) => f.id !== file.id);
            this.updateStoreSheet(storeId, "remark", kind === "report" ? "report_files" : "files", next);
            await this.props.record.load();
            this.notification.add("Đã xóa tệp đính kèm.", { type: "info" });
        } catch (error) {
            this.notifyError(error);
        }
    }

    /** Ngày N-1 theo Lịch ca của cửa hàng (dd/mm/yyyy); chưa có dữ liệu lịch thì tính từ ngày phiếu - 1. */
    staffScheduleDate(storeId) {
        const info = this.state.extra?.schedule_dates?.[String(storeId)];
        if (info?.date) {
            return info.date;
        }
        const raw = this.props.record?.data?.date;
        if (!raw) {
            return "";
        }
        const d = typeof raw === "object" && typeof raw.minus === "function" ? raw.minus({ days: 1 }) : null;
        if (d) {
            return d.toFormat("dd/MM/yyyy");
        }
        const [y, m, day] = String(raw).slice(0, 10).split("-").map(Number);
        const prev = new Date(y, m - 1, day - 1);
        const pad = (n) => String(n).padStart(2, "0");
        return `${pad(prev.getDate())}/${pad(prev.getMonth() + 1)}/${prev.getFullYear()}`;
    }

    storeScheduleBadge(storeId) {
        const info = this.state.extra?.schedule_dates?.[String(storeId)];
        // Chỉ nhắc khi không có lịch đúng ngày N-1 (đang dùng ngày gần nhất)
        return info && !info.exact ? "Lịch ca gần nhất" : "";
    }

    async syncScheduleStaff() {
        const checkId = this.props.record.resId;
        if (!checkId) {
            this.notification.add("Vui lòng lưu phiếu trước khi tải lịch ca.", { type: "warning" });
            return;
        }
        try {
            const changed = await this.orm.call("camera.daily.check", "action_sync_schedule_staff", [[checkId]]);
            await this.props.record.load();
            await this.loadExtra();
            this.notification.add(
                changed ? "Đã đồng bộ nhân sự từ Lịch ca hôm nay." : "Danh sách nhân sự đã khớp với Lịch ca hôm nay.",
                { type: "success" }
            );
        } catch (error) {
            this.notifyError(error);
        }
    }

    async addCriterion(scope = "staff") {
        const labels = {
            staff: "I. Kiểm tra nhân viên",
            goods: "II. Hàng hóa",
            business: "III. Kinh doanh",
            store: "IV. Cửa hàng",
            ops: "V. Vận hành bảo trì",
        };
        const name = window.prompt(`Tên tiêu chí mới (${labels[scope] || scope}):`);
        if (name === null) {
            return;
        }
        const label = name.trim();
        if (!label) {
            this.notification.add("Nhập tên tiêu chí.", { type: "warning" });
            return;
        }
        const content = window.prompt("Nội dung kiểm tra (có thể bỏ trống):") || "";
        const maxSeq = this.criteria.reduce((max, item) => Math.max(max, item.sequence || 0), 0);
        await this.orm.create("camera.criterion", [{
            name: label,
            content: content.trim() || false,
            sequence: maxSeq + 1,
            scope,
            active: true,
        }]);
        await this.loadCriteria();
        this.notification.add(`Đã thêm tiêu chí "${label}".`, { type: "success" });
    }

    async loadCriteria() {
        const criteria = await this.orm.searchRead(
            "camera.criterion",
            [["active", "=", true]],
            ["name", "sequence", "scope", "content"],
            { order: "sequence, id" }
        );
        const results = {};
        const checkId = this.props.record.resId;
        if (checkId) {
            const rows = await this.orm.searchRead(
                "camera.staff.criterion.line",
                [["staff_line_id.check_id", "=", checkId]],
                ["staff_line_id", "criterion_id", "result"]
            );
            for (const row of rows) {
                const staffId = row.staff_line_id?.[0];
                const criterionId = row.criterion_id?.[0];
                if (!staffId || !criterionId) {
                    continue;
                }
                if (!results[staffId]) {
                    results[staffId] = {};
                }
                results[staffId][criterionId] = row.result || "";
                results[staffId][`${criterionId}:id`] = row.id;
            }
        }
        this.state.criteria = criteria;
        this.state.results = results;
    }

    criterionResult(line, criterionId) {
        const draft = line.resId ? this.state.criterionDraft[line.resId] : null;
        if (draft && Object.prototype.hasOwnProperty.call(draft, criterionId)) {
            return draft[criterionId] || "";
        }
        if (!line.resId) {
            const nested = (line.data.criterion_line_ids?.records || []).find(
                (item) => m2o(item.data.criterion_id).id === criterionId
            );
            return nested?.data.result || "";
        }
        return this.state.results[line.resId]?.[criterionId] || "";
    }

    criterionText(line, criterionId) {
        const value = this.criterionResult(line, criterionId);
        return LEGACY_RESULT_TEXT[value] || value;
    }

    criterionClass(line, criterionId) {
        const value = this.criterionResult(line, criterionId);
        return !String(value || "").trim() ? "blank" : isViolationText(value) ? "violation" : "correct";
    }

    lineViolationCount(line) {
        return this.staffCriteria.reduce(
            (sum, criterion) => sum + (isViolationText(this.criterionResult(line, criterion.id)) ? 1 : 0),
            0
        );
    }

    criterionTotal(criterionId) {
        return (this.staffList?.records || []).reduce(
            (sum, line) => sum + (isViolationText(this.criterionResult(line, criterionId)) ? 1 : 0),
            0
        );
    }

    violationTotal() {
        return (this.staffList?.records || []).reduce(
            (sum, line) => sum + this.lineViolationCount(line),
            0
        );
    }

    staffName(line) {
        return line.data.employee_name || m2o(line.data.employee_id).name || "";
    }

    timeText(value) {
        if (!value) {
            return "";
        }
        return `${this.timePart(value, "hour")}:${this.timePart(value, "minute")}`;
    }

    setTimeText(line, field, ev) {
        const raw = String(ev.target.value || "").trim().replace(/[hH.]/g, ":");
        if (!raw) {
            return this.setLine(line, { [field]: 0 });
        }
        let hours = 0;
        let minutes = 0;
        if (raw.includes(":")) {
            const parts = raw.split(":");
            hours = Math.min(23, Math.max(0, parseInt(parts[0], 10) || 0));
            minutes = Math.min(59, Math.max(0, parseInt(parts[1], 10) || 0));
        } else if (/^\d{3,4}$/.test(raw)) {
            const padded = raw.padStart(4, "0");
            hours = Math.min(23, Math.max(0, parseInt(padded.slice(0, 2), 10) || 0));
            minutes = Math.min(59, Math.max(0, parseInt(padded.slice(2, 4), 10) || 0));
        } else {
            hours = Math.min(23, Math.max(0, parseInt(raw, 10) || 0));
        }
        const val = hours + minutes / 60;
        ev.target.value = `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}`;
        return this.setLine(line, { [field]: val });
    }

    timePart(value, part) {
        if (!value) {
            return "";
        }
        let hours = Math.floor(value);
        let minutes = Math.round((value - hours) * 60);
        if (minutes === 60) {
            hours += 1;
            minutes = 0;
        }
        const text = part === "hour" ? hours : minutes;
        return String(text).padStart(2, "0");
    }

    async persist() {
        if (this.props.record.resId && this.props.record.dirty) {
            await this.props.record.save();
        }
    }

    async flushDrafts() {
        const lines = this.taskList?.records || [];
        const byStatus = {};
        const byNote = new Map();
        for (const line of lines) {
            if (!line.resId) {
                continue;
            }
            if (Object.prototype.hasOwnProperty.call(this.state.statusDraft, line.id)) {
                const status = this.state.statusDraft[line.id];
                if (status !== line.data.status) {
                    byStatus[status] = byStatus[status] || [];
                    byStatus[status].push(line.resId);
                }
            }
            if (Object.prototype.hasOwnProperty.call(this.state.noteDraft, line.id)) {
                const note = this.state.noteDraft[line.id] || "";
                if (note !== (line.data.note || "")) {
                    const ids = byNote.get(note) || [];
                    ids.push(line.resId);
                    byNote.set(note, ids);
                }
            }
        }
        let wrote = false;
        for (const [status, ids] of Object.entries(byStatus)) {
            await this.orm.write("camera.daily.task.line", ids, { status });
            wrote = true;
        }
        for (const [note, ids] of byNote) {
            await this.orm.write("camera.daily.task.line", ids, { note });
            wrote = true;
        }
        return wrote;
    }

    async flushCriteria() {
        const creates = [];
        const byResult = {};
        let wrote = false;
        for (const line of this.staffList?.records || []) {
            if (!line.resId) {
                continue;
            }
            const draft = this.state.criterionDraft[line.resId];
            if (!draft) {
                continue;
            }
            const saved = this.state.results[line.resId] || {};
            for (const [key, result] of Object.entries(draft)) {
                const criterionId = Number(key);
                if (!criterionId || String(criterionId) !== key) {
                    continue;
                }
                if ((result || "") === (saved[criterionId] || "")) {
                    continue;
                }
                const lineId = saved[`${criterionId}:id`];
                if (lineId) {
                    const bucket = result || false;
                    const mapKey = bucket || "__empty__";
                    byResult[mapKey] = byResult[mapKey] || [];
                    byResult[mapKey].push(lineId);
                } else if (result) {
                    creates.push({
                        staff_line_id: line.resId,
                        criterion_id: criterionId,
                        result,
                    });
                }
            }
        }
        for (const [key, ids] of Object.entries(byResult)) {
            await this.orm.write("camera.staff.criterion.line", ids, {
                result: key === "__empty__" ? false : key,
            });
            wrote = true;
        }
        if (creates.length) {
            await this.orm.create("camera.staff.criterion.line", creates);
            wrote = true;
        }
        return wrote;
    }

    async onSaveAndGoList() {
        const ok = await this.saveSheet();
        if (!ok) {
            return;
        }
        // Nếu đang ở trong CameraChecklistShell thì chuyển tab Danh sách check list, ngược lại mở action list trực tiếp
        if (this.env?.bus) {
            this.env.bus.trigger("camera_checklist:OPEN_CHECKLIST_LIST");
        }
        if (!document.querySelector(".o_phan_he_shell")) {
            await this.action.doAction("camera_checklist.action_camera_daily_check");
        }
    }

    /** Các trường bắt buộc còn thiếu của cửa hàng đang chọn (tên hiển thị). */
    missingRequiredFields(storeId) {
        const missing = [];
        const hygiene = this.storeSheetData(storeId).hygiene;
        for (const it of this.hygieneItems) {
            if (!hygiene[it.key]) {
                missing.push(it.label);
            }
        }
        if (!(Number(this.storeSalesVal(storeId, "customer_count")) > 0)) {
            missing.push("Số lượt khách");
        }
        if (this.storeDurationMinutes(storeId) <= 0) {
            missing.push("Số phút");
        }
        return missing;
    }

    async saveSheet(force = false) {
        if (this.state.saving) {
            return false;
        }
        if (!this.needsSave && force !== true) {
            return true;
        }
        const store = this.selectedBStore;
        if (store) {
            const missing = this.missingRequiredFields(store.id);
            if (missing.length) {
                this.state.alertMsg = "Bạn thiếu trường: " + missing.join(", ") + ".";
                return false;
            }
        }
        this.state.saving = true;
        try {
            await this.persist();
            const wroteTasks = await this.flushDrafts();
            const wroteCriteria = await this.flushCriteria();
            const wroteConclusion = await this.flushConclusion();
            if (wroteTasks || wroteCriteria || wroteConclusion) {
                await this.props.record.load();
            }
            await Promise.all([
                this.loadCriteria(),
                this.loadExtra(),
                this.loadTaskStatusOptions(),
            ]);
            this.state.statusDraft = {};
            this.state.noteDraft = {};
            this.state.criterionDraft = {};
            this.state.conclusionDraft = {};
            this.state.storeSheetDraft = {};
            this.state.dirty = false;
            this.notification.add("Đã lưu checklist.", { type: "success" });
            return true;
        } catch (error) {
            const message = error?.data?.message || error?.message || "Không lưu được checklist.";
            this.notification.add(message, { type: "danger" });
            return false;
        } finally {
            this.state.saving = false;
        }
    }

    setStatus(line, ev) {
        const value = ev.target.value || "pending";
        this.state.statusDraft = { ...this.state.statusDraft, [line.id]: value };
        this.state.dirty = true;
    }

    setNote(row, ev) {
        const note = ev.target.value;
        const next = { ...this.state.noteDraft };
        for (const line of Object.values(row.cells)) {
            if (line) {
                next[line.id] = note;
            }
        }
        this.state.noteDraft = next;
        this.state.dirty = true;
    }

    lineNote(line) {
        if (!line) {
            return "";
        }
        if (Object.prototype.hasOwnProperty.call(this.state.noteDraft, line.id)) {
            return this.state.noteDraft[line.id];
        }
        return line.data.note || "";
    }

    setLineNote(line, ev) {
        this.state.noteDraft = { ...this.state.noteDraft, [line.id]: ev.target.value };
        this.state.dirty = true;
    }

    async setLine(line, values) {
        this.state.dirty = true;
        await line.update(values);
    }

    async setNestedCriterion(line, criterionId, result) {
        const list = line.data.criterion_line_ids;
        if (!list) {
            return;
        }
        const existing = (list.records || []).find(
            (item) => m2o(item.data.criterion_id).id === criterionId
        );
        const value = result || false;
        if (existing) {
            await existing.update({ result: value });
        } else if (value) {
            const created = await list.addNewRecord({ position: "bottom", mode: "edit" });
            const criterion = this.criteria.find((item) => item.id === criterionId);
            await created.update({
                criterion_id: { id: criterionId, display_name: criterion?.name || "" },
                result: value,
            });
        }
        this.state.dirty = true;
    }

    setCriterion(line, criterionId, ev) {
        const result = (ev.target.value || "").trim();
        if (!line.resId) {
            return this.setNestedCriterion(line, criterionId, result);
        }
        const current = { ...(this.state.criterionDraft[line.resId] || {}) };
        current[criterionId] = result;
        this.state.criterionDraft = {
            ...this.state.criterionDraft,
            [line.resId]: current,
        };
        this.state.dirty = true;
    }

    setProcess(line, field, ev) {
        return this.setLine(line, { [field]: ev.target.value });
    }

    setEmployeeName(line, ev) {
        return this.setLine(line, { employee_name: ev.target.value });
    }

    setTimePart(line, field, ev) {
        const wrap = ev.target.closest(".o_cam_time24");
        const [hourSel, minuteSel] = wrap.querySelectorAll("select");
        if (!hourSel.value && !minuteSel.value) {
            return this.setLine(line, { [field]: 0 });
        }
        const hours = Number(hourSel.value || 0);
        const minutes = Number(minuteSel.value || 0);
        return this.setLine(line, { [field]: hours + minutes / 60 });
    }

    async addStaff(store) {
        const created = await this.staffList.addNewRecord({ position: "bottom", mode: "edit" });
        await created.update({
            store_id: { id: store.id, display_name: store.name },
        });
        this.state.openStores = { ...this.state.openStores, [store.id]: true };
        this.state.dirty = true;
    }

    async removeStaff(line) {
        await this.staffList.delete(line);
        this.state.dirty = true;
    }

    async sendEmail(line) {
        const ok = await this.saveSheet();
        if (!ok || !line.resId) {
            return;
        }
        await this.orm.call("camera.daily.staff.line", "action_send_violation_email", [[line.resId]]);
        await this.props.record.load();
    }

    floatToTime(value) {
        return floatToTime(value);
    }
}

registry.category("view_widgets").add("camera_checklist_sheet", {
    component: CameraChecklistSheet,
});
