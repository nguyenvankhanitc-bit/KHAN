/** @odoo-module **/
// Danh sách lịch check: tab Miền Nam / Miền ĐTT / Miền Bắc phía trên bảng (lọc theo miền)

import { useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { download } from "@web/core/network/download";
import { user } from "@web/core/user";
import { listView } from "@web/views/list/list_view";
import { ListController } from "@web/views/list/list_controller";

const EXPORT_FIELDS = [
    ["date", "Ngày phân"],
    ["region", "Miền"],
    ["store_id", "Cửa hàng"],
    ["check_type", "Loại check"],
    ["inspector_id", "Nhân viên phụ trách"],
    ["customer_count", "Lượt khách"],
    ["bill_count", "Số bill"],
    ["total_sold", "Tổng SP bán"],
    ["vali_count", "Vali"],
    ["balo_count", "Balo"],
    ["accessory_count", "Phụ kiện"],
    ["bag_count", "Túi"],
    ["shoes_count", "Giày, dép"],
    ["review_status", "Trạng thái K.Tra"],
    ["reviewer_id", "Người kiểm tra"],
];

const REGION_TABS = [
    { name: "filter_south", label: "Miền Nam", region: "south" },
    { name: "filter_dtt", label: "Miền ĐTT", region: "dtt" },
    { name: "filter_north", label: "Miền Bắc", region: "north" },
];

// Các bộ lọc / nhóm do tab điều khiển: vẫn áp dụng nhưng không hiện thành ô trong khung tìm kiếm
const HIDDEN_FILTERS = ["filter_south", "filter_dtt", "filter_north", "filter_central", "filter_not_returned", "filter_approved"];

export class CameraScheduleListController extends ListController {
    static template = "camera_checklist.ScheduleListView";

    setup() {
        super.setup();
        this.camState = useState({ allowed: null, canExport: false });
        useService("orm")
            .call("camera.perm.rule", "get_my_rights", [])
            .then((rights) => {
                this.camState.canExport = rights === null || Boolean(rights?.schedule_review?.export);
            });
        useService("orm")
            .call("camera.perm.rule", "get_my_regions", [])
            .then((regions) => {
                this.camState.allowed = regions;
            });
        const model = this.env.searchModel;
        const proto = Object.getPrototypeOf(model);
        const baseFacets = Object.getOwnPropertyDescriptor(proto, "facets")?.get;
        if (baseFacets && !Object.getOwnPropertyDescriptor(model, "facets")) {
            Object.defineProperty(model, "facets", {
                configurable: true,
                get() {
                    const hiddenGroups = new Set(
                        this.getSearchItems((f) => f.type === "filter" && HIDDEN_FILTERS.includes(f.name)).map(
                            (f) => f.groupId
                        )
                    );
                    const dateGroups = new Set(
                        this.getSearchItems((f) => f.type === "dateFilter" && f.name === "filter_date").map(
                            (f) => f.groupId
                        )
                    );
                    return baseFacets
                        .call(this)
                        .filter(
                            (facet) =>
                                facet.type !== "groupBy" &&
                                !hiddenGroups.has(facet.groupId) &&
                                !dateGroups.has(facet.groupId)
                        );
                },
            });
        }
    }

    async openRecord(record, params) {
        // Danh sách chỉ xem: bấm dòng không mở form chỉnh sửa (dùng nút "Xem chi tiết")
        if (this.isReadonlyList && !user.isAdmin) {
            return;
        }
        return super.openRecord(record, params);
    }

    get isReadonlyList() {
        return (this.archInfo?.className || "").includes("o_camera_readonly_list");
    }

    async onExportExcel() {
        const root = this.model.root;
        const payload = {
            import_compat: false,
            context: { ...user.context, ...this.props.context },
            domain: root.domain,
            fields: EXPORT_FIELDS.map(([name, label]) => ({ name, label })),
            groupby: [],
            ids: false,
            model: "camera.check.schedule",
        };
        await download({ data: { data: JSON.stringify(payload) }, url: "/web/export/xlsx" });
    }

    get listTitle() {
        return this.props.context?.camera_list_title || "DANH SÁCH KIỂM TRA CHECK LIST CAMERA";
    }

    // ----- Chọn Tháng / Năm (điều khiển bộ lọc ngày) -----
    get dateItem() {
        return this.env.searchModel.getSearchItems((f) => f.type === "dateFilter" && f.name === "filter_date")[0];
    }

    get period() {
        const now = new Date();
        let month = now.getMonth() + 1;
        let year = now.getFullYear();
        const item = this.dateItem;
        for (const q of this.env.searchModel.query) {
            if (q.searchItemId !== item?.id || !q.generatorId) {
                continue;
            }
            const m = /^(month|year)([+-]\d+)?$/.exec(q.generatorId);
            if (!m) {
                continue;
            }
            const offset = Number(m[2] || 0);
            if (m[1] === "month") {
                month = ((((now.getMonth() + offset) % 12) + 12) % 12) + 1;
            } else {
                year = now.getFullYear() + offset;
            }
        }
        return { month, year };
    }

    get monthOptions() {
        return Array.from({ length: 12 }, (_, i) => i + 1);
    }

    get yearOptions() {
        const y = new Date().getFullYear();
        return [y - 3, y - 2, y - 1, y];
    }

    setPeriod(month, year) {
        const model = this.env.searchModel;
        const item = this.dateItem;
        if (!item) {
            return;
        }
        const now = new Date();
        const gid = (unit, offset) => (offset ? `${unit}${offset > 0 ? "+" : "-"}${Math.abs(offset)}` : unit);
        model.query = model.query.filter((q) => q.searchItemId !== item.id);
        // Odoo chỉ cho lùi tháng (offset -11..0): tháng sau tháng hiện tại tính là tháng đó của "năm" đã chọn
        const diff = month - (now.getMonth() + 1);
        model.query.push({ searchItemId: item.id, generatorId: gid("month", diff > 0 ? diff - 12 : diff) });
        model.query.push({ searchItemId: item.id, generatorId: gid("year", year - now.getFullYear()) });
        model._notify();
    }

    onMonthChange(ev) {
        this.setPeriod(Number(ev.target.value), this.period.year);
    }

    onYearChange(ev) {
        this.setPeriod(this.period.month, Number(ev.target.value));
    }

    get regionTabs() {
        const model = this.env.searchModel;
        const allowed = this.camState.allowed;
        return REGION_TABS.filter((tab) => !allowed || allowed.includes(tab.region)).map((tab) => {
            const item = model.getSearchItems((f) => f.type === "filter" && f.name === tab.name)[0];
            return { ...tab, id: item?.id, active: Boolean(item?.isActive) };
        }).filter((tab) => tab.id);
    }

    selectRegion(tab) {
        const model = this.env.searchModel;
        if (tab.active) {
            return;
        }
        // Chỉ một tab: tắt các miền khác rồi bật miền được chọn
        const all = model.getSearchItems(
            (f) => f.type === "filter" && [...REGION_TABS.map((t) => t.name), "filter_central"].includes(f.name)
        );
        for (const item of all) {
            if (item.isActive) {
                model.toggleSearchItem(item.id);
            }
        }
        model.toggleSearchItem(tab.id);
    }
}

registry.category("views").add("camera_schedule_list", {
    ...listView,
    Controller: CameraScheduleListController,
    props(genericProps, view) {
        const props = listView.props(genericProps, view);
        // DS đã kiểm tra: chỉ xem, chỉ Administrator được chỉnh sửa
        if ((props.archInfo?.className || "").includes("o_camera_readonly_list") && !user.isAdmin) {
            props.readonly = true;
        }
        return props;
    },
});
