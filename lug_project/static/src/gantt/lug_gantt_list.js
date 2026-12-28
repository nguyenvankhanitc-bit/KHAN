/** @odoo-module **/

import { Component, onWillStart, onWillUpdateProps, useExternalListener, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { LugGanttMatrix } from "./lug_gantt_matrix";

/**
 * Gantt Chart: danh sách dự án; bấm 1 dự án → popup biểu đồ Gantt ma trận của dự án đó.
 * projectId (từ bộ lọc / nút "Xem Gantt Chart"): chỉ hiện dự án đó và mở sẵn popup.
 */
export class LugGanttList extends Component {
    static template = "lug_project.LugGanttList";
    static components = { LugGanttMatrix };
    static props = { projectId: { type: Number, optional: true } };

    setup() {
        this.orm = useService("orm");
        this.state = useState({ loading: true, error: "", projects: [], q: "", popupId: false });
        onWillStart(() => this.load(this.props.projectId || 0));
        onWillUpdateProps((next) => {
            if ((next.projectId || 0) !== (this.props.projectId || 0)) {
                return this.load(next.projectId || 0);
            }
        });
        useExternalListener(window, "keydown", (ev) => {
            if (ev.key === "Escape" && this.state.popupId && !document.querySelector(".modal.show, .o_dialog")) {
                this.closePopup();
            }
        });
    }

    async load(projectId) {
        this.state.loading = true;
        try {
            const data = await this.orm.call("project.project", "get_lug_gantt_matrix", [projectId]);
            this.state.projects = (data.projects || []).map((p) => this._summary(p));
            this.state.error = "";
            // Đến từ nút "Xem Gantt Chart" của 1 dự án → mở sẵn biểu đồ.
            this.state.popupId = projectId && this.state.projects.length ? this.state.projects[0].id : false;
        } catch (error) {
            console.error(error);
            this.state.error = error?.data?.message || "Không tải được danh sách Gantt Chart.";
        } finally {
            this.state.loading = false;
        }
    }

    _summary(project) {
        const count = { total: 0, done: 0, late: 0, in_progress: 0, draft: 0 };
        for (const stage of project.stages || []) {
            for (const task of stage.tasks || []) {
                count.total += 1;
                count[task.status] = (count[task.status] || 0) + 1;
            }
        }
        return {
            id: project.id,
            code: project.code,
            name: project.name,
            store: project.store_name || "—",
            start: project.date_start || "—",
            end: project.date_end || "—",
            timeleft: project.timeleft || false,
            stageCount: (project.stages || []).length,
            ...count,
            pct: count.total ? Math.round((count.done * 100) / count.total) : 0,
        };
    }

    get rows() {
        const q = this.state.q.trim().toLowerCase();
        if (!q) {
            return this.state.projects;
        }
        return this.state.projects.filter((p) =>
            [p.code, p.name, p.store].some((v) => (v || "").toLowerCase().includes(q))
        );
    }

    get popupProject() {
        return this.state.projects.find((p) => p.id === this.state.popupId) || null;
    }

    openPopup(projectId) {
        this.state.popupId = projectId;
    }

    closePopup() {
        this.state.popupId = false;
    }
}
