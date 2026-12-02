/** @odoo-module **/
// Cài đặt cửa hàng: tab Miền Nam / Miền ĐTT / Miền Bắc phía trên bảng (lọc theo miền)

import { useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { listView } from "@web/views/list/list_view";
import { ListController } from "@web/views/list/list_controller";

const REGION_TABS = [
    { name: "filter_south", label: "Miền Nam", region: "south" },
    { name: "filter_dtt", label: "Miền ĐTT", region: "dtt" },
    { name: "filter_north", label: "Miền Bắc", region: "north" },
];
const TAB_FILTERS = [...REGION_TABS.map((t) => t.name), "filter_central"];

export class CameraStoreListController extends ListController {
    static template = "camera_checklist.StoreListView";

    setup() {
        super.setup();
        this.camState = useState({ allowed: null });
        useService("orm")
            .call("camera.perm.rule", "get_my_regions", [])
            .then((regions) => {
                this.camState.allowed = regions;
            });
        // Các bộ lọc miền / nhóm do tab điều khiển: vẫn áp dụng nhưng không hiện thành ô trong khung tìm kiếm
        const model = this.env.searchModel;
        const proto = Object.getPrototypeOf(model);
        const baseFacets = Object.getOwnPropertyDescriptor(proto, "facets")?.get;
        if (baseFacets && !Object.getOwnPropertyDescriptor(model, "facets")) {
            Object.defineProperty(model, "facets", {
                configurable: true,
                get() {
                    const hiddenGroups = new Set(
                        this.getSearchItems((f) => f.type === "filter" && TAB_FILTERS.includes(f.name)).map(
                            (f) => f.groupId
                        )
                    );
                    return baseFacets
                        .call(this)
                        .filter((facet) => facet.type !== "groupBy" && !hiddenGroups.has(facet.groupId));
                },
            });
        }
    }

    get regionTabs() {
        const model = this.env.searchModel;
        const allowed = this.camState.allowed;
        return REGION_TABS.filter((tab) => !allowed || allowed.includes(tab.region))
            .map((tab) => {
                const item = model.getSearchItems((f) => f.type === "filter" && f.name === tab.name)[0];
                return { ...tab, id: item?.id, active: Boolean(item?.isActive) };
            })
            .filter((tab) => tab.id);
    }

    selectRegion(tab) {
        const model = this.env.searchModel;
        if (tab.active) {
            return;
        }
        // Chỉ một tab: tắt các miền khác rồi bật miền được chọn
        const all = model.getSearchItems((f) => f.type === "filter" && TAB_FILTERS.includes(f.name));
        for (const item of all) {
            if (item.isActive) {
                model.toggleSearchItem(item.id);
            }
        }
        model.toggleSearchItem(tab.id);
    }
}

registry.category("views").add("camera_store_list", {
    ...listView,
    Controller: CameraStoreListController,
});
