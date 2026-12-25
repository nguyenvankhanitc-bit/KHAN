/** @odoo-module **/

import { LugProjectList } from "../list/lug_project_list";

/**
 * "Dự án hoàn thành" (LugProjectTrack, trước là "Theo dõi dự án"):
 * Uses the same data authority (get_lug_project_list_data, get_lug_project_list_meta,
 * get_lug_project_list_detail) and row decoration (decorateRow) as "Danh sách dự án"
 * while rendering every project as an always-open 3-column Horizontal Dashboard Card.
 * Clicking a project card opens a centered interactive modal containing all tasks
 * of that project grouped by stage.
 */
export class LugProjectTrack extends LugProjectList {
    static template = "lug_project.LugProjectTrack";

    setup() {
        super.setup();
        // Mục "Dự án hoàn thành": chỉ lấy dự án ở trạng thái Hoàn thành.
        this.state.status = "done";
        // Nhóm theo Loại dự án, mặc định thu gọn (true = đang mở).
        this.state.typeOpen = {};
    }

    /** Gom dự án theo Loại dự án (theo thứ tự danh sách Loại dự án), nhóm "Chưa phân loại" cuối. */
    get typeGroups() {
        const order = new Map((this.state.types || []).map((type, index) => [type.name, index]));
        const groups = new Map();
        for (const row of this.state.rows) {
            const label = row.type_label && row.type_label !== "—" ? row.type_label : "Chưa phân loại";
            if (!groups.has(label)) {
                groups.set(label, { key: label, label, tone: row.type_tone || "none", rows: [] });
            }
            groups.get(label).rows.push(row);
        }
        return [...groups.values()]
            .sort((a, b) => (order.has(a.key) ? order.get(a.key) : 999) - (order.has(b.key) ? order.get(b.key) : 999))
            .map((group) => ({ ...group, open: Boolean(this.state.typeOpen[group.key]) }));
    }

    toggleTypeGroup(key) {
        this.state.typeOpen[key] = !this.state.typeOpen[key];
    }

    get permKwargs() {
        return { context: { lug_perm_group: this.props.perm?.group || "track" } };
    }

    get activeModalRow() {
        if (!this.state.expandedId) {
            return null;
        }
        return this.state.rows.find((row) => row.id === this.state.expandedId) || null;
    }

    get activeModalDetail() {
        if (!this.state.expandedId) {
            return null;
        }
        return this.state.details[this.state.expandedId] || null;
    }

    async openProjectModal(projectId) {
        if (!projectId) {
            return;
        }
        this.state.expandedId = projectId;
        await this.loadDetail(projectId);
    }

    closeProjectModal() {
        this.state.expandedId = false;
    }

    viewGanttFromModal(projectId) {
        this.closeProjectModal();
        this.viewGantt(projectId);
    }
}
