/** @odoo-module **/

import { Component, onWillStart, onWillUpdateProps, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

function formatShortVnd(value) {
    const n = Math.round(Number(value || 0));
    if (!n) {
        return "0 đ";
    }
    return `${new Intl.NumberFormat("vi-VN").format(n)} đ`;
}

function formatFullVnd(value) {
    const n = Number(value || 0);
    return `${new Intl.NumberFormat("vi-VN").format(Math.round(n))} đ`;
}

function formatAmountDots(value) {
    const digits = String(value ?? "").replace(/\D+/g, "");
    if (!digits) {
        return "";
    }
    const num = Number(digits);
    if (!Number.isFinite(num) || num === 0) {
        return "";
    }
    return new Intl.NumberFormat("vi-VN").format(num);
}

function parseAmountDots(value) {
    const digits = String(value ?? "").replace(/\D+/g, "");
    return digits ? Number(digits) : 0;
}

function todayIso() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
}

export class PhanHeCameraCostBoard extends Component {
    static template = "lug_phan_he.PhanHeCameraCostBoard";
    static props = {
        mode: { type: String, optional: true }, // 'summary' | 'repair'
        reloadToken: { type: Number, optional: true },
        menus: { type: Object, optional: true }, // quyền menu Camera (camera_menus)
    };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
            loading: true,
            exporting: false,
            region: "all",
            storeId: "all",
            costType: "all",
            search: "",
            summaryRows: [],
            costRows: [],
            totals: { invest: 0, repair: 0, maintenance: 0, total: 0 },
            regions: [],
            stores: [],
            selectedServiceId: null,
            expandedRegions: {},
            // Popup thêm / sửa chi phí
            modalOpen: false,
            modalSaving: false,
            editingId: false,
            form: {
                service_id: "",
                date: todayIso(),
                cost_type: "repair",
                name: "",
                amount: "",
                note: "",
            },
        });
        onWillStart(() => this.load());
        onWillUpdateProps((next) => {
            if (next.mode !== this.props.mode || next.reloadToken !== this.props.reloadToken) {
                this.load();
            }
        });
    }

    get isRepairMode() {
        return (this.props.mode || "summary") === "repair";
    }

    // Thêm / Sửa / Xóa chi phí: theo quyền menu «Chi phí sửa chữa» (cost_estimate)
    costCan(op) {
        const row = (this.props.menus || {}).cost_estimate || {};
        return Boolean(row.admin || row[op]);
    }

    get canCreateCost() {
        return this.costCan("create");
    }

    get canWriteCost() {
        return this.costCan("write");
    }

    get canUnlinkCost() {
        return this.costCan("unlink");
    }

    get pageTitle() {
        return this.isRepairMode ? "Chi phí sửa chữa" : "Danh sách chi phí";
    }

    get pageSubtitle() {
        return this.isRepairMode
            ? "Quản lý chi tiết các khoản sửa chữa, bảo trì và lịch sử chi phí theo từng cửa hàng"
            : "Tổng hợp chi phí đầu tư, sửa chữa, bảo trì Camera theo từng cửa hàng";
    }

    get filteredStoreOptions() {
        const stores = this.state.stores || [];
        if (!this.state.region || this.state.region === "all") {
            return stores;
        }
        return stores.filter((s) => s.region === this.state.region);
    }

    get selectedStoreSummary() {
        const rows = this.state.summaryRows || [];
        if (!rows.length) {
            return null;
        }
        if (this.state.selectedServiceId) {
            const hit = rows.find((r) => r.service_id === this.state.selectedServiceId);
            if (hit) {
                return hit;
            }
        }
        return rows[0];
    }

    get repairTotalAmount() {
        return (this.state.costRows || []).reduce((sum, r) => sum + Number(r.amount || 0), 0);
    }

    get groupedSummaryRows() {
        const groups = [];
        const byKey = new Map();
        for (const row of this.state.summaryRows || []) {
            const key = row.region || "_other";
            let grp = byKey.get(key);
            if (!grp) {
                grp = {
                    key,
                    label: row.region_label || "Khác",
                    invest: 0,
                    repair: 0,
                    maintenance: 0,
                    total: 0,
                    rows: [],
                };
                byKey.set(key, grp);
                groups.push(grp);
            }
            grp.invest += Number(row.invest || 0);
            grp.repair += Number(row.repair || 0);
            grp.maintenance += Number(row.maintenance || 0);
            grp.total += Number(row.total || 0);
            grp.rows.push({
                ...row,
                groupStt: grp.rows.length + 1,
            });
        }
        return groups;
    }

    isRegionExpanded(key) {
        return Boolean(this.state.expandedRegions[key]);
    }

    toggleRegionGroup(key) {
        this.state.expandedRegions[key] = !this.state.expandedRegions[key];
    }

    formatShort(v) {
        return formatShortVnd(v);
    }

    formatFull(v) {
        return formatFullVnd(v);
    }

    async load() {
        this.state.loading = true;
        try {
            const data = await this.orm.call("phan.he.camera.cost", "get_camera_cost_board", [
                this.state.region === "all" ? false : this.state.region,
                this.state.storeId === "all" ? false : Number(this.state.storeId),
                this.state.costType === "all" ? false : this.state.costType,
                this.state.search || "",
            ]);
            this.state.summaryRows = data?.summary_rows || [];
            this.state.costRows = data?.cost_rows || [];
            this.state.totals = data?.totals || { invest: 0, repair: 0, maintenance: 0, total: 0 };
            this.state.regions = data?.regions || [];
            this.state.stores = data?.stores || [];
            if (
                this.state.summaryRows.length
                && !this.state.summaryRows.some((r) => r.service_id === this.state.selectedServiceId)
            ) {
                this.state.selectedServiceId = this.state.summaryRows[0].service_id;
            }
        } catch (err) {
            console.error(err);
            this.notification.add(
                err?.data?.message || err?.message || "Không tải được danh sách chi phí Camera.",
                { type: "danger" }
            );
        } finally {
            this.state.loading = false;
        }
    }

    onRegionChange(ev) {
        this.state.region = ev.target.value || "all";
        this.state.storeId = "all";
        this.load();
    }

    onStoreChange(ev) {
        this.state.storeId = ev.target.value || "all";
        this.load();
    }

    onCostTypeChange(ev) {
        this.state.costType = ev.target.value || "all";
        this.load();
    }

    onSearchInput(ev) {
        this.state.search = ev.target.value || "";
        clearTimeout(this._searchTimer);
        this._searchTimer = setTimeout(() => this.load(), 250);
    }

    selectSummaryRow(row) {
        this.state.selectedServiceId = row.service_id;
    }

    openCreateModal(defaultServiceId = "") {
        const svcId = defaultServiceId || this.selectedStoreSummary?.service_id || this.state.stores?.[0]?.service_id || "";
        this.state.editingId = false;
        this.state.form = {
            service_id: svcId ? String(svcId) : "",
            date: todayIso(),
            cost_type: "repair",
            name: "",
            amount: "",
            note: "",
        };
        this.state.modalOpen = true;
    }

    openEditModal(row) {
        if (!row || row.is_initial) {
            return;
        }
        this.state.editingId = row.id;
        this.state.form = {
            service_id: String(row.service_id || ""),
            date: row.date ? String(row.date).slice(0, 10) : todayIso(),
            cost_type: row.cost_type || "repair",
            name: row.name || "",
            amount: row.amount ? formatAmountDots(Math.round(row.amount)) : "",
            note: row.note || "",
        };
        this.state.modalOpen = true;
    }

    closeModal() {
        if (this.state.modalSaving) {
            return;
        }
        this.state.modalOpen = false;
        this.state.editingId = false;
    }

    onFormField(field, ev) {
        this.state.form[field] = ev.target.value;
    }

    onFormAmountInput(ev) {
        const formatted = formatAmountDots(ev.target.value);
        this.state.form.amount = formatted;
        ev.target.value = formatted;
    }

    async saveModal() {
        if (this.state.modalSaving) {
            return;
        }
        const f = this.state.form;
        if (!f.service_id) {
            this.notification.add("Vui lòng chọn cửa hàng.", { type: "warning" });
            return;
        }
        if (!f.date) {
            this.notification.add("Vui lòng chọn ngày phát sinh.", { type: "warning" });
            return;
        }
        if (!(f.name || "").trim()) {
            this.notification.add("Vui lòng nhập nội dung chi phí.", { type: "warning" });
            return;
        }
        const amount = parseAmountDots(f.amount);
        if (amount <= 0) {
            this.notification.add("Vui lòng nhập thành tiền hợp lệ.", { type: "warning" });
            return;
        }
        const vals = {
            service_id: Number(f.service_id),
            date: f.date,
            cost_type: f.cost_type || "repair",
            name: f.name.trim(),
            amount,
            note: (f.note || "").trim() || false,
        };
        this.state.modalSaving = true;
        try {
            if (this.state.editingId) {
                await this.orm.write("phan.he.camera.cost", [this.state.editingId], vals);
                this.notification.add("Đã cập nhật chi phí.", { type: "success" });
            } else {
                await this.orm.create("phan.he.camera.cost", [vals]);
                this.notification.add("Đã thêm chi phí mới.", { type: "success" });
            }
            this.state.selectedServiceId = Number(f.service_id);
            this.state.modalOpen = false;
            this.state.editingId = false;
            await this.load();
        } catch (err) {
            console.error(err);
            this.notification.add(
                err?.data?.message || err?.message || "Không lưu được chi phí.",
                { type: "danger" }
            );
        } finally {
            this.state.modalSaving = false;
        }
    }

    async deleteCost(row) {
        if (!row?.id || row.is_initial) {
            return;
        }
        if (!window.confirm(`Xóa khoản chi phí «${row.name}» (${formatFullVnd(row.amount)})?`)) {
            return;
        }
        try {
            await this.orm.unlink("phan.he.camera.cost", [row.id]);
            this.notification.add("Đã xóa khoản chi phí.", { type: "success" });
            await this.load();
        } catch (err) {
            console.error(err);
            this.notification.add(
                err?.data?.message || err?.message || "Không xóa được chi phí.",
                { type: "danger" }
            );
        }
    }

    async exportExcel() {
        if (this.state.exporting) {
            return;
        }
        this.state.exporting = true;
        try {
            const result = await this.orm.call("phan.he.camera.cost", "export_camera_cost_excel", [
                this.isRepairMode ? "repair" : "summary",
                this.state.region === "all" ? false : this.state.region,
                this.state.storeId === "all" ? false : Number(this.state.storeId),
                this.state.costType === "all" ? false : this.state.costType,
                this.state.search || "",
            ]);
            if (!result?.file_base64) {
                throw new Error("Không nhận được file Excel.");
            }
            const bin = atob(result.file_base64);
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
            a.download = result.filename || "Chi_phi_Camera.xlsx";
            a.click();
            URL.revokeObjectURL(url);
            this.notification.add("Đã xuất file Excel.", { type: "success" });
        } catch (err) {
            console.error(err);
            this.notification.add(
                err?.data?.message || err?.message || "Không xuất được Excel.",
                { type: "danger" }
            );
        } finally {
            this.state.exporting = false;
        }
    }
}
