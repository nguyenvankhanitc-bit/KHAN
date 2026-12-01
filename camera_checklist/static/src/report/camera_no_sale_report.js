/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

/** Báo cáo No Sale: STT - Miền - Cửa hàng - Tổng No Sale - Tổng lượng khách (theo tháng). */
export class CameraNoSaleReport extends Component {
    static template = "camera_checklist.NoSaleReport";
    static props = {};

    setup() {
        this.orm = useService("orm");
        const today = new Date();
        this.state = useState({
            year: today.getFullYear(),
            month: today.getMonth() + 1,
            region: "",
            loading: true,
            data: { rows: [], total_no_sale: 0, total_customers: 0, regions: [] },
        });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        try {
            this.state.data = await this.orm.call("camera.check.schedule", "get_no_sale_report", [
                this.state.year,
                this.state.month,
                this.state.region || false,
            ]);
        } finally {
            this.state.loading = false;
        }
    }

    get monthOptions() {
        return Array.from({ length: 12 }, (_, i) => i + 1);
    }

    get yearOptions() {
        const y = new Date().getFullYear();
        return [y - 3, y - 2, y - 1, y];
    }

    onMonth(ev) {
        this.state.month = Number(ev.target.value);
        this.load();
    }

    onYear(ev) {
        this.state.year = Number(ev.target.value);
        this.load();
    }

    exportExcel() {
        const params = new URLSearchParams({ year: this.state.year, month: this.state.month });
        if (this.state.region) {
            params.set("region", this.state.region);
        }
        window.location.href = `/camera_checklist/no_sale_report/xlsx?${params.toString()}`;
    }

    setRegion(value) {
        this.state.region = value;
        this.load();
    }
}
