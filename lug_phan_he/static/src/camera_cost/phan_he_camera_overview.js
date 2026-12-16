/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

function formatMoneyVnd(value) {
    const n = Math.round(Number(value || 0));
    return `${new Intl.NumberFormat("vi-VN").format(n)} đ`;
}

function niceAxisMax(val, minStep = 10) {
    const n = Number(val || 0);
    if (n <= 0) {
        return minStep * 5;
    }
    const rawStep = n / 4;
    const pow = Math.pow(10, Math.floor(Math.log10(rawStep || 1)));
    const norm = rawStep / pow;
    let step;
    if (norm <= 1) step = 1 * pow;
    else if (norm <= 2) step = 2 * pow;
    else if (norm <= 5) step = 5 * pow;
    else step = 10 * pow;
    step = Math.max(step, minStep);
    return Math.ceil(n / step) * step;
}

export class PhanHeCameraOverview extends Component {
    static template = "lug_phan_he.PhanHeCameraOverview";
    static props = {
        "*": true,
    };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
            loading: true,
            region: "all",
            period: "all",
            costScope: "all",
            rows: [],
            totalStores: 0,
            totalCameras: 0,
            totalCost: 0,
            maxStores: 0,
            maxCost: 0,
            regions: [],
        });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        try {
            const data = await this.orm.call("phan.he.camera.cost", "get_camera_overview", [
                this.state.region === "all" ? false : this.state.region,
                this.state.period || "all",
                this.state.costScope || "all",
            ]);
            this.state.rows = data?.rows || [];
            this.state.totalStores = Number(data?.total_stores || 0);
            this.state.totalCameras = Number(data?.total_cameras || 0);
            this.state.totalCost = Number(data?.total_cost || 0);
            this.state.maxStores = Number(data?.max_stores || 0);
            this.state.maxCost = Number(data?.max_cost || 0);
            this.state.regions = data?.regions || [];
        } catch (err) {
            console.error(err);
            this.notification.add(
                err?.data?.message || err?.message || "Không tải được thống kê tổng quan Camera.",
                { type: "danger" }
            );
        } finally {
            this.state.loading = false;
        }
    }

    onRegionChange(ev) {
        this.state.region = ev.target.value || "all";
        this.load();
    }

    onPeriodChange(ev) {
        this.state.period = ev.target.value || "all";
        this.load();
    }

    onCostScopeChange(ev) {
        this.state.costScope = ev.target.value || "all";
        this.load();
    }

    formatMoney(val) {
        return formatMoneyVnd(val);
    }

    formatPct(val) {
        const n = Math.round(Number(val || 0) * 10) / 10;
        return `${String(n).replace(".", ",")}%`;
    }

    get storeAxisMax() {
        const m = this.state.maxStores || 0;
        if (m <= 5) return 5;
        if (m <= 10) return 10;
        return niceAxisMax(m, 5);
    }

    get storeTicks() {
        const max = this.storeAxisMax;
        const steps = 5;
        return Array.from({ length: steps + 1 }, (_, i) => Math.round((max / steps) * i));
    }

    storeBarWidth(row) {
        const max = this.storeAxisMax || 1;
        const val = Number(row?.store_count || 0);
        if (!val) return "0%";
        return `${Math.max(10, Math.min(100, (val / max) * 100))}%`;
    }

    get costAxisMax() {
        const m = this.state.maxCost || 0;
        if (m <= 0) return 10000000;
        return niceAxisMax(m, 1000000);
    }

    get costTicks() {
        const max = this.costAxisMax;
        const steps = 5;
        return Array.from({ length: steps + 1 }, (_, i) => {
            const v = (max / steps) * i;
            if (v === 0) return "0";
            if (v >= 1e6) {
                const tr = v / 1e6;
                return `${Number(tr.toFixed(1)).toString().replace(".", ",")}tr`;
            }
            return `${Math.round(v / 1e3)}k`;
        });
    }

    costBarWidth(row) {
        const max = this.costAxisMax || 1;
        const val = Number(row?.total_amount || 0);
        if (!val) return "0%";
        return `${Math.max(16, Math.min(100, (val / max) * 100))}%`;
    }

    get costCardTitle() {
        return this.state.costScope === "repair_only"
            ? "CHI PHÍ SỬA CHỮA & BẢO TRÌ CAMERA THEO KHU VỰC"
            : "CHI PHÍ CAMERA THEO KHU VỰC";
    }

    get costDonutSlices() {
        const rows = (this.state.rows || []).filter((r) => Number(r.total_amount || 0) > 0);
        const total = rows.reduce((s, r) => s + Number(r.total_amount || 0), 0);
        if (!total) {
            return [];
        }
        const cx = 64;
        const cy = 64;
        const rOut = 54;
        const rIn = 28;
        let angle = -Math.PI / 2;
        const polar = (radius, a) => ({
            x: cx + radius * Math.cos(a),
            y: cy + radius * Math.sin(a),
        });
        const slices = [];
        for (const row of rows) {
            const portion = Number(row.total_amount || 0) / total;
            const sweep = Math.min(portion * 2 * Math.PI, 2 * Math.PI - 0.0002);
            const end = angle + sweep;
            const mid = angle + sweep / 2;
            const large = sweep > Math.PI ? 1 : 0;
            const p0 = polar(rOut, angle);
            const p1 = polar(rOut, end);
            const p2 = polar(rIn, end);
            const p3 = polar(rIn, angle);
            const lp = polar((rOut + rIn) / 2, mid);
            const d = [
                `M ${p0.x.toFixed(2)} ${p0.y.toFixed(2)}`,
                `A ${rOut} ${rOut} 0 ${large} 1 ${p1.x.toFixed(2)} ${p1.y.toFixed(2)}`,
                `L ${p2.x.toFixed(2)} ${p2.y.toFixed(2)}`,
                `A ${rIn} ${rIn} 0 ${large} 0 ${p3.x.toFixed(2)} ${p3.y.toFixed(2)}`,
                "Z",
            ].join(" ");
            slices.push({
                code: row.code,
                label: row.label,
                color: row.cost_color || "#15803d",
                pct: row.cost_pct,
                d,
                lx: lp.x.toFixed(1),
                ly: lp.y.toFixed(1),
                showLabel: portion >= 0.12,
            });
            angle = end;
        }
        return slices;
    }
}
