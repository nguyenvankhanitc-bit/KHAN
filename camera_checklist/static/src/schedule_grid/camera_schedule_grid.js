/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { STORE_COLORS } from "../sheet/camera_sheet";

const TYPE_LABELS = { no_sale: "No sale", detail: "Chi tiết" };
const TASK_LABELS = {
    not_started: "Chưa bắt đầu",
    in_progress: "Đang xử lý",
    done: "Đã hoàn thành",
    overdue: "Trễ hạn",
};
const STATE_LABELS = {
    todo: "Chờ check",
    submitted: "Chờ duyệt",
    returned: "Bị trả lại",
    approved: "Đã duyệt",
};

/** Bảng lịch check tháng: dòng = ngày, cột = cửa hàng (lọc theo miền). */
export class CameraScheduleGrid extends Component {
    static template = "camera_checklist.ScheduleGrid";
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        const today = new Date();
        this.typeLabels = TYPE_LABELS;
        this.stateLabels = STATE_LABELS;
        this.state = useState({
            year: today.getFullYear(),
            month: today.getMonth() + 1,
            // Bắt buộc chọn miền — không mặc định "Tất cả" để tránh trộn Nam/ĐTT/Bắc
            region: "south",
            storeId: 0,
            loading: true,
            savingKey: "",
            editMode: false, // Administrator: mặc định khóa, bấm "Chỉnh sửa" mới sửa được
            data: {
                stores: [],
                days: [],
                cells: {},
                regions: [],
                default_region: "south",
                is_manager: false,
                can_edit: false,
            },
        });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        try {
            const data = await this.orm.call("camera.check.schedule", "get_month_grid", [
                this.state.year,
                this.state.month,
                this.state.region || false,
            ]);
            this.state.data = data;
            const regionValues = (data.regions || []).map((region) => region.value);
            if (this.state.region && !regionValues.includes(this.state.region)) {
                this.state.region = data.default_region || regionValues[0] || "";
                if (this.state.region) {
                    await this.load();
                    return;
                }
            }
            if (
                this.state.storeId &&
                !(data.stores || []).some((store) => store.id === this.state.storeId)
            ) {
                this.state.storeId = 0;
            }
        } catch (error) {
            this.notifyError(error);
        } finally {
            this.state.loading = false;
        }
    }

    get monthLabel() {
        return `Tháng ${this.state.month}/${this.state.year}`;
    }

    /** Cột cửa hàng đang hiện: 1 CH trên dropdown, hoặc mọi CH thuộc miền đang chọn. */
    get visibleStores() {
        const stores = this.state.data.stores || [];
        if (!this.state.storeId) {
            return stores;
        }
        return stores.filter((store) => store.id === this.state.storeId);
    }

    /** Nhóm cửa hàng theo miền (dùng cho dropdown + dòng tiêu đề miền). */
    get storeGroups() {
        return this._groupStores(this.state.data.stores || []);
    }

    get visibleStoreGroups() {
        return this._groupStores(this.visibleStores);
    }

    get showRegionBands() {
        return !this.state.region && this.visibleStoreGroups.length > 1;
    }

    get headerRowspan() {
        return this.showRegionBands ? 3 : 2;
    }

    _groupStores(stores) {
        if (this.state.region) {
            return [{ value: this.state.region, label: "", stores }];
        }
        const groups = [];
        const map = new Map();
        for (const store of stores) {
            const key = store.region || "_";
            if (!map.has(key)) {
                const group = {
                    value: key,
                    label: store.region_label || "Chưa gán miền",
                    stores: [],
                };
                map.set(key, group);
                groups.push(group);
            }
            map.get(key).stores.push(store);
        }
        return groups;
    }

    get summary() {
        const storeIds = new Set(this.visibleStores.map((store) => store.id));
        const cells = Object.entries(this.state.data.cells)
            .filter(([key]) => storeIds.has(Number(key.split("|")[1])))
            .map(([, cell]) => cell);
        const count = (fn) => cells.filter(fn).length;
        return {
            noSale: count((c) => c.type === "no_sale"),
            detail: count((c) => c.type === "detail"),
            pending: count((c) => c.state === "submitted"),
            approved: count((c) => c.state === "approved"),
        };
    }

    get monthOptions() {
        return Array.from({ length: 12 }, (_, i) => i + 1);
    }

    get yearOptions() {
        const y = new Date().getFullYear();
        const years = [];
        for (let i = y - 3; i <= y + 2; i++) {
            years.push(i);
        }
        return years;
    }

    onMonthSelect(ev) {
        this.state.month = Number(ev.target.value);
        this.load();
    }

    onYearSelect(ev) {
        this.state.year = Number(ev.target.value);
        this.load();
    }

    shiftMonth(delta) {
        let month = this.state.month + delta;
        let year = this.state.year;
        if (month < 1) {
            month = 12;
            year -= 1;
        } else if (month > 12) {
            month = 1;
            year += 1;
        }
        this.state.month = month;
        this.state.year = year;
        this.load();
    }

    setRegion(value) {
        this.state.region = value;
        this.state.storeId = 0;
        this.load();
    }

    onStoreFilter(ev) {
        this.state.storeId = Number(ev.target.value) || 0;
    }

    cellKey(day, store) {
        return `${day.date}|${store.id}`;
    }

    cell(day, store) {
        return this.state.data.cells[this.cellKey(day, store)];
    }

    storeHeaderStyle(store) {
        const pair = STORE_COLORS[store.color] || ["#5b7c99", "#f4f7fb"];
        return `background:${pair[0]};color:#fff;`;
    }

    cellClass(day, store) {
        const cell = this.cell(day, store);
        const classes = [];
        // Không gắn class is-sunday cho ô: module Công việc có luật td.is-sunday tô hồng !important lên cả ô
        if (!cell) {
            classes.push("is-empty");
        } else {
            classes.push(`is-${cell.type}`, `state-${cell.state}`);
            if (cell.task_status) {
                classes.push(`task-${cell.task_status}`);
            }
        }
        if (this.state.savingKey === this.cellKey(day, store)) {
            classes.push("is-saving");
        }
        return classes.join(" ");
    }

    cellTitle(day, store) {
        const cell = this.cell(day, store);
        if (!cell) {
            return `${store.code} · ${day.label}: chưa phân`;
        }
        const task = cell.task_status ? ` · Công việc: ${TASK_LABELS[cell.task_status]}` : "";
        return `${store.code} · ${day.label}: ${TYPE_LABELS[cell.type]} – ${STATE_LABELS[cell.state]}${task}`;
    }

    toggleEditMode() {
        this.state.editMode = !this.state.editMode;
    }

    isLocked(day, store) {
        const cell = this.cell(day, store);
        if (this.state.data.is_admin) {
            // Administrator: phân lịch bình thường. Ô có công việc đã Hoàn thành bị khóa, bấm "Chỉnh sửa" mới mở;
            // ô đã có báo cáo thì vẫn không đổi được
            if (cell && cell.state !== "todo") {
                return true;
            }
            return Boolean(cell && cell.locked_done && !this.state.editMode);
        }
        // Sau 20:00 chỉ khóa các ô ĐÃ phân (chỉ Administrator sửa); ô trống vẫn phân được.
        // Công việc đã Hoàn thành hoặc đã có báo cáo thì khóa ô
        return Boolean(cell && (this.state.data.time_locked || cell.state !== "todo" || cell.locked));
    }

    async onCellChange(day, store, ev) {
        const value = ev.target.value || false;
        const key = this.cellKey(day, store);
        this.state.savingKey = key;
        try {
            const result = await this.orm.call("camera.check.schedule", "set_month_cell", [
                day.date,
                store.id,
                value,
            ]);
            if (result) {
                this.state.data.cells[key] = result;
            } else {
                delete this.state.data.cells[key];
            }
        } catch (error) {
            const cell = this.cell(day, store);
            ev.target.value = cell ? cell.type : "";
            this.notifyError(error);
        } finally {
            this.state.savingKey = "";
        }
    }

    async openCell(day, store) {
        const cell = this.cell(day, store);
        if (!cell) {
            return;
        }
        await this.action.doAction(
            {
                type: "ir.actions.act_window",
                res_model: "camera.check.schedule",
                res_id: cell.id,
                views: [[false, "form"]],
                target: "new",
            },
            { onClose: () => this.load() }
        );
    }

    async openImport() {
        await this.action.doAction("camera_checklist.action_camera_schedule_import_wizard", {
            onClose: () => this.load(),
        });
    }

    notifyError(error) {
        const message = error?.data?.message || error?.message || "Có lỗi khi lưu lịch.";
        this.notification.add(message, { type: "danger" });
    }
}
