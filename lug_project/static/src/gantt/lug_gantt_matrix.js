/** @odoo-module **/

import { Component, onWillStart, onWillUpdateProps, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { openLugTaskRow } from "../list/lug_project_list";

const WEEKDAYS = ["CN", "T2", "T3", "T4", "T5", "T6", "T7"];

/** Màu chữ "x" theo 4 trạng thái thực tế của công việc. */
export const GANTT_LEGEND = [
    { key: "done", label: "Hoàn thành" },
    { key: "in_progress", label: "Đang làm" },
    { key: "draft", label: "Chưa làm" },
    { key: "late", label: "Trễ hạn" },
];

function isoToUtc(iso) {
    const [y, m, d] = iso.split("-").map(Number);
    return Date.UTC(y, m - 1, d);
}

function utcToIso(ms) {
    return new Date(ms).toISOString().slice(0, 10);
}

/**
 * Gantt dạng bảng ma trận: Hạng mục (giai đoạn) / Công việc / Ngày.
 * Mỗi ngày trong khoảng [ngày bắt đầu, deadline] của công việc là 1 chữ "x" màu theo trạng thái.
 */
export class LugGanttMatrix extends Component {
    static template = "lug_project.LugGanttMatrix";
    static props = { projectId: { type: Number, optional: true } };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.legend = GANTT_LEGEND;
        this.state = useState({ loading: true, error: "", data: null, collapsed: {}, exporting: false });
        onWillStart(() => this.load(this.props.projectId || 0));
        onWillUpdateProps((next) => {
            if ((next.projectId || 0) !== (this.props.projectId || 0)) {
                return this.load(next.projectId || 0);
            }
        });
    }

    async load(projectId) {
        this.state.loading = true;
        try {
            this.state.data = await this.orm.call("project.project", "get_lug_gantt_matrix", [projectId]);
            this.state.error = "";
        } catch (error) {
            console.error(error);
            this.state.error = error?.data?.message || "Không tải được Gantt Chart.";
        } finally {
            this.state.loading = false;
        }
    }

    /** Danh sách ngày của khung lịch (kèm cờ cuối tuần / hôm nay). */
    get days() {
        const data = this.state.data;
        if (!data) {
            return [];
        }
        const out = [];
        const end = isoToUtc(data.end);
        for (let ms = isoToUtc(data.start); ms <= end; ms += 86400000) {
            const dt = new Date(ms);
            const dow = dt.getUTCDay();
            const iso = utcToIso(ms);
            const dd = String(dt.getUTCDate()).padStart(2, "0");
            const mm = String(dt.getUTCMonth() + 1).padStart(2, "0");
            out.push({
                iso,
                day: dt.getUTCDate(),
                wd: WEEKDAYS[dow],
                weekend: dow === 0 || dow === 6,
                sunday: dow === 0,
                today: iso === data.today,
                label: `${dd}/${mm}/${dt.getUTCFullYear()}`,
                month: `Tháng ${mm}/${dt.getUTCFullYear()}`,
            });
        }
        return out;
    }

    /** Nhóm ngày theo tháng cho dòng tiêu đề trên cùng. */
    get months() {
        const out = [];
        for (const day of this.days) {
            const last = out[out.length - 1];
            if (last && last.label === day.month) {
                last.span += 1;
            } else {
                out.push({ label: day.month, span: 1, key: day.iso });
            }
        }
        return out;
    }

    get multi() {
        return (this.state.data?.projects || []).length > 1;
    }

    /** Dòng hiển thị (đã áp dụng đóng/mở): project (nếu nhiều dự án) → giai đoạn → công việc. */
    get rows() {
        const rows = [];
        const collapsed = this.state.collapsed;
        for (const project of this.state.data?.projects || []) {
            const pkey = `p${project.id}`;
            if (this.multi) {
                const total = project.stages.reduce((n, s) => n + s.total, 0);
                const done = project.stages.reduce((n, s) => n + s.done, 0);
                rows.push({ type: "project", key: pkey, project, done, total });
                if (collapsed[pkey]) {
                    continue;
                }
            }
            for (const stage of project.stages) {
                const skey = `s${stage.id}`;
                rows.push({ type: "stage", key: skey, stage });
                if (collapsed[skey]) {
                    continue;
                }
                for (const task of stage.tasks) {
                    rows.push({ type: "task", key: `t${task.id}`, task, marks: this._marks(task) });
                }
            }
        }
        return rows;
    }

    _marks(task) {
        const marks = {};
        if (task.start && task.end) {
            const end = isoToUtc(task.end);
            for (let ms = isoToUtc(task.start); ms <= end; ms += 86400000) {
                marks[utcToIso(ms)] = true;
            }
        }
        return marks;
    }

    get groupKeys() {
        const keys = [];
        for (const project of this.state.data?.projects || []) {
            if (this.multi) {
                keys.push(`p${project.id}`);
            }
            for (const stage of project.stages) {
                keys.push(`s${stage.id}`);
            }
        }
        return keys;
    }

    get allCollapsed() {
        const keys = this.groupKeys;
        return keys.length > 0 && keys.every((key) => this.state.collapsed[key]);
    }

    toggle(key) {
        this.state.collapsed[key] = !this.state.collapsed[key];
    }

    expandAll() {
        this.state.collapsed = {};
    }

    collapseAll() {
        const collapsed = {};
        for (const key of this.groupKeys) {
            collapsed[key] = true;
        }
        this.state.collapsed = collapsed;
    }

    stageStatus(stage) {
        if (!stage.total) {
            return "—";
        }
        return stage.done === stage.total ? "Xong" : `${stage.pct}%`;
    }

    tip(task, day) {
        return [
            `${task.stt ? task.stt + " " : ""}${task.name}`,
            `Ngày: ${day.label}`,
            `Từ ${task.start_label} đến ${task.end_label}`,
            `Người phụ trách: ${task.users}`,
            `Trạng thái: ${task.status_label}`,
        ].join("\n");
    }

    /** Xuất Excel đúng dự án đang chọn (0 = tất cả dự án). */
    async exportExcel() {
        this.state.exporting = true;
        try {
            const result = await this.orm.call("project.project", "export_lug_gantt_matrix_xlsx", [
                this.props.projectId || 0,
            ]);
            if (!result?.file_base64) {
                this.notification.add("Không có dữ liệu để xuất.", { type: "warning" });
                return;
            }
            const link = document.createElement("a");
            link.href = `data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,${result.file_base64}`;
            link.download = result.filename || "gantt.xlsx";
            document.body.appendChild(link);
            link.click();
            link.remove();
            this.notification.add("Đã xuất file Excel Gantt Chart.", { type: "success" });
        } catch (error) {
            this.notification.add(error?.data?.message || "Xuất Excel thất bại.", { type: "danger" });
        } finally {
            this.state.exporting = false;
        }
    }

    /** Popup «Công việc chi tiết» giống 1 dòng bảng Công việc cá nhân. */
    openTask(taskId) {
        openLugTaskRow(this, taskId, () => this.load(this.props.projectId || 0));
    }
}
