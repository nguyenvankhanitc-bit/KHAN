/** @odoo-module **/
/* Phân công nhân sự / Quản lý tải công việc — bảng cây 2 chế độ: Theo Dự án / Theo Nhân sự */

import { Component, onWillStart, useExternalListener, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

/** 4 trạng thái — cùng màu với Gantt Chart và chi tiết dự án. */
export const ASSIGN_STATUSES = [
    { key: "done", label: "Hoàn thành", short: "xong", color: "#16A34A" },
    { key: "in_progress", label: "Đang làm", short: "đang làm", color: "#EAB308" },
    { key: "late", label: "Trễ hạn", short: "trễ hạn", color: "#DC2626" },
    { key: "draft", label: "Chưa bắt đầu", short: "chưa làm", color: "#6B7280" },
];
const STATUS_KEYS = ASSIGN_STATUSES.map((s) => s.key);

function fold(text) {
    return (text || "").toString().toLowerCase();
}

/** Đếm theo trạng thái + % hoàn thành + hạn chót muộn nhất. */
function aggregate(tasks) {
    const res = { total: tasks.length, done: 0, in_progress: 0, late: 0, draft: 0, deadline: "", deadlineLabel: "" };
    for (const task of tasks) {
        res[task.status] += 1;
        if (task.deadline && task.deadline > res.deadline) {
            res.deadline = task.deadline;
            res.deadlineLabel = task.deadline_label;
        }
    }
    res.pct = res.total ? Math.round((res.done * 100) / res.total) : 0;
    res.badges = ASSIGN_STATUSES.filter((s) => res[s.key]).map((s) => ({ ...s, value: res[s.key] }));
    res.summary = res.badges.map((b) => `${b.value} ${b.short}`).join(" • ");
    return res;
}

function taskPct(task) {
    return task.status === "done" ? 100 : task.status === "in_progress" ? 50 : 0;
}

export class LugAssignBoard extends Component {
    static template = "lug_project.LugAssignBoard";
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.statuses = ASSIGN_STATUSES;
        this.state = useState({
            loading: true,
            error: "",
            data: null,
            mode: "project", // "project" | "person"
            projectId: 0,
            userId: 0,
            status: "",
            q: "",
            open: {}, // key → bool (mặc định: cấp 1 mở, cấp 2 đóng)
            statsHidden: false,
            exporting: false,
            // Popup: { kind: "project" | "person", id } — nội dung 1 dự án / công việc của 1 nhân sự
            popup: null,
        });
        onWillStart(() => this.load());
        useExternalListener(window, "keydown", (ev) => {
            if (ev.key === "Escape" && this.state.popup && !document.querySelector(".modal.show, .o_dialog")) {
                this.closePopup();
            }
        });
    }

    async load() {
        this.state.loading = true;
        try {
            this.state.data = await this.orm.call("project.project", "get_lug_assign_board", []);
            this.state.error = "";
        } catch (error) {
            console.error(error);
            this.state.error = error?.data?.message || "Không tải được dữ liệu phân công nhân sự.";
        } finally {
            this.state.loading = false;
        }
    }

    // ------------------------------------------------------------------ bộ lọc
    get projects() {
        return this.state.data?.projects || [];
    }

    get peopleOptions() {
        const map = new Map();
        for (const project of this.projects) {
            for (const task of project.tasks) {
                for (const m of task.members) {
                    map.set(m.id, m.name);
                }
            }
        }
        return [...map.entries()].map(([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name, "vi"));
    }

    setMode(mode) {
        this.state.mode = mode;
        this.state.open = {};
    }

    onFilter(field, ev) {
        const value = ev.target.value;
        this.state[field] = field === "status" ? value : Number(value) || 0;
    }

    _taskMatches(project, task, opts = this._mainOpts) {
        if (opts.status && task.status !== opts.status) {
            return false;
        }
        if (opts.userId && !task.members.some((m) => m.id === opts.userId)) {
            return false;
        }
        const q = fold(opts.q).trim();
        if (q) {
            const hay = [project.code, project.name, project.store, task.name, task.work_name, task.stage,
                ...task.members.map((m) => m.name)].map(fold);
            if (!hay.some((h) => h.includes(q))) {
                return false;
            }
        }
        return true;
    }

    get _mainOpts() {
        const s = this.state;
        return { projectId: s.projectId, userId: s.userId, status: s.status, q: s.q };
    }

    /** Dự án + công việc sau khi lọc. */
    get filtered() {
        return this._filter(this._mainOpts);
    }

    _filter(opts) {
        const out = [];
        for (const project of this.projects) {
            if (opts.projectId && project.id !== opts.projectId) {
                continue;
            }
            const tasks = project.tasks.filter((t) => this._taskMatches(project, t, opts));
            const noFilter = !opts.status && !opts.userId && !(opts.q || "").trim();
            if (tasks.length || noFilter) {
                out.push({ project, tasks });
            }
        }
        return out;
    }

    // ------------------------------------------------------------------ KPI + thống kê
    get kpi() {
        const members = new Set();
        let tasks = 0;
        let late = 0;
        let unassigned = 0;
        let running = 0;
        for (const { project, tasks: list } of this.filtered) {
            if (!["done", "cancel", "closed"].includes(project.workflow)) {
                running += 1;
            }
            for (const task of list) {
                tasks += 1;
                if (task.status === "late") {
                    late += 1;
                }
                if (!task.members.length) {
                    unassigned += 1;
                }
                for (const m of task.members) {
                    if (!this.state.userId || m.id === this.state.userId) {
                        members.add(m.id);
                    }
                }
            }
        }
        return { projects: this.filtered.length, running, members: members.size, tasks, late, unassigned };
    }

    get personStats() {
        const map = new Map();
        for (const { project, tasks } of this.filtered) {
            for (const task of tasks) {
                for (const m of task.members) {
                    if (this.state.userId && m.id !== this.state.userId) {
                        continue;
                    }
                    const row = map.get(m.id) || { id: m.id, name: m.name, projects: new Set(), tasks: 0 };
                    row.projects.add(project.id);
                    row.tasks += 1;
                    map.set(m.id, row);
                }
            }
        }
        return [...map.values()]
            .map((r) => ({ id: r.id, name: r.name, projects: r.projects.size, tasks: r.tasks }))
            .sort((a, b) => b.projects - a.projects || b.tasks - a.tasks || a.name.localeCompare(b.name, "vi"));
    }

    // ------------------------------------------------------------------ cây → danh sách dòng phẳng
    isOpen(key, level) {
        return key in this.state.open ? this.state.open[key] : level === 1;
    }

    toggle(row) {
        if (row.hasChildren) {
            this.state.open[row.key] = !this.isOpen(row.key, row.level);
        }
    }

    expandAll() {
        const open = {};
        for (const row of this._allRows(true)) {
            if (row.hasChildren) {
                open[row.key] = true;
            }
        }
        this.state.open = open;
    }

    collapseAll() {
        const open = {};
        for (const row of this._allRows(true)) {
            if (row.hasChildren) {
                open[row.key] = false;
            }
        }
        this.state.open = open;
    }

    /** Bảng chính: chỉ dòng cấp 1 (Dự án / Nhân sự) — bấm vào dòng để mở popup chi tiết, không xổ xuống. */
    get rows() {
        return this._allRows(true).filter((r) => r.level === 1);
    }

    // ------------------------------------------------------------------ popup dự án / nhân sự
    openRow(row) {
        if (row.kind === "task") {
            return this.openTask(row.taskId);
        }
        this.state.popup = row.kind === "project"
            ? { kind: "project", id: row.projectId }
            : { kind: "person", id: row.userId };
    }

    closePopup() {
        this.state.popup = null;
    }

    /** Popup: giữ bộ lọc Trạng thái / tìm kiếm, cố định dự án hoặc nhân sự, mở rộng hết. */
    get popupData() {
        const pop = this.state.popup;
        if (!pop || !this.state.data) {
            return null;
        }
        const opts = pop.kind === "project"
            ? { projectId: pop.id, userId: this.state.userId, status: this.state.status, q: "" }
            : { projectId: this.state.projectId, userId: pop.id, status: this.state.status, q: "" };
        const filtered = this._filter(opts);
        const mode = pop.kind === "project" ? "project" : "person";
        let rows = this._buildRows(mode, filtered, opts.userId, true);
        // Bỏ dòng cấp 1 (đã là tiêu đề popup), nâng các cấp còn lại lên.
        const head = rows[0];
        rows = rows.slice(1).map((r) => ({ ...r, level: r.level - 1 }));
        let title = "";
        let sub = "";
        if (pop.kind === "project") {
            const project = this.projects.find((p) => p.id === pop.id);
            title = project ? `[${project.code}] ${project.name}` : "";
            sub = project ? [project.store, project.end_label && `Hạn chót: ${project.end_label}`, project.workflow_label].filter(Boolean).join(" · ") : "";
        } else {
            title = this.peopleOptions.find((u) => u.id === pop.id)?.name || "";
            sub = head ? head.count : "";
        }
        return { kind: pop.kind, title, sub, head, rows, agg: head ? head.agg : aggregate([]) };
    }

    _taskRow(key, task, owner) {
        return {
            key, level: 3, kind: "task", hasChildren: false,
            label: task.name, sub: task.work_name ? `(${task.work_name})` : "", stage: task.stage,
            count: "", owner,
            deadline: task.deadline_label || "—",
            statusKey: task.status, statusLabel: task.status_label,
            pct: taskPct(task), taskId: task.id,
        };
    }

    _groupRow(key, level, kind, label, sub, tasks, countText, owner, deadlineLabel, statusOverride) {
        const agg = aggregate(tasks);
        return {
            key, level, kind, hasChildren: tasks.length > 0,
            label, sub, count: countText,
            owner: owner === undefined ? agg.summary : owner,
            deadline: deadlineLabel || agg.deadlineLabel || "—",
            badges: statusOverride ? null : agg.badges,
            statusLabel: statusOverride || "",
            statusKey: "",
            pct: agg.pct,
            agg,
        };
    }

    _allRows(all) {
        return this._buildRows(this.state.mode, this.filtered, this.state.userId, all);
    }

    _buildRows(mode, filtered, uid, all) {
        const out = [];
        if (mode === "project") {
            for (const { project, tasks } of filtered) {
                const people = new Map();
                for (const task of tasks) {
                    for (const m of task.members) {
                        if (uid && m.id !== uid) {
                            continue;
                        }
                        const p = people.get(m.id) || { id: m.id, name: m.name, roles: new Set(), tasks: [] };
                        m.roles.forEach((r) => p.roles.add(r));
                        p.tasks.push(task);
                        people.set(m.id, p);
                    }
                }
                const pKey = `p${project.id}`;
                const memberCount = people.size;
                const row = this._groupRow(pKey, 1, "project", `[${project.code}] ${project.name}`, project.store,
                    tasks, `${tasks.length} công việc`, `(${memberCount} nhân sự tham gia)`, project.end_label,
                    project.workflow_label);
                row.workflow = project.workflow;
                row.projectId = project.id;
                row.hasChildren = memberCount > 0;
                out.push(row);
                if (!all && !this.isOpen(pKey, 1)) {
                    continue;
                }
                const list = [...people.values()].sort((a, b) => b.tasks.length - a.tasks.length || a.name.localeCompare(b.name, "vi"));
                for (const person of list) {
                    const roles = [...person.roles];
                    if (person.id === project.leader_id) {
                        roles.unshift("Trưởng dự án");
                    }
                    const uKey = `${pKey}u${person.id}`;
                    out.push({ ...this._groupRow(uKey, 2, "person", person.name, roles.join(" / "), person.tasks,
                        `${person.tasks.length} việc`), userId: person.id });
                    if (!all && !this.isOpen(uKey, 2)) {
                        continue;
                    }
                    for (const task of person.tasks) {
                        out.push(this._taskRow(`${uKey}t${task.id}`, task, task.owners || person.name));
                    }
                }
            }
            return out;
        }
        // Theo Nhân sự
        const people = new Map();
        for (const { project, tasks } of filtered) {
            for (const task of tasks) {
                for (const m of task.members) {
                    if (uid && m.id !== uid) {
                        continue;
                    }
                    const p = people.get(m.id) || { id: m.id, name: m.name, projects: new Map(), tasks: [] };
                    const pr = p.projects.get(project.id) || { project, tasks: [], roles: new Set() };
                    pr.tasks.push(task);
                    m.roles.forEach((r) => pr.roles.add(r));
                    p.projects.set(project.id, pr);
                    p.tasks.push(task);
                    people.set(m.id, p);
                }
            }
        }
        const list = [...people.values()].sort((a, b) => b.tasks.length - a.tasks.length || a.name.localeCompare(b.name, "vi"));
        for (const person of list) {
            const uKey = `u${person.id}`;
            const projCount = person.projects.size;
            const row = this._groupRow(uKey, 1, "person", person.name, "", person.tasks,
                `${projCount} dự án · ${person.tasks.length} việc`);
            row.userId = person.id;
            out.push(row);
            if (!all && !this.isOpen(uKey, 1)) {
                continue;
            }
            for (const pr of person.projects.values()) {
                const project = pr.project;
                const roles = [...pr.roles];
                if (person.id === project.leader_id) {
                    roles.unshift("Trưởng dự án");
                }
                const pKey = `${uKey}p${project.id}`;
                out.push({ ...this._groupRow(pKey, 2, "project", `[${project.code}] ${project.name}`, roles.join(" / "),
                    pr.tasks, `${pr.tasks.length} việc`), projectId: project.id });
                if (!all && !this.isOpen(pKey, 2)) {
                    continue;
                }
                for (const task of pr.tasks) {
                    out.push(this._taskRow(`${pKey}t${task.id}`, task, task.owners || person.name));
                }
            }
        }
        return out;
    }

    // ------------------------------------------------------------------ hành động
    async openTask(taskId) {
        const act = await this.orm.call("project.stage.task", "action_open_popup", [[taskId]]);
        if (act) {
            await this.action.doAction(act, { onClose: () => this.load() });
        }
    }

    async exportExcel() {
        // Xuất đầy đủ 3 cấp (Dự án / Nhân sự / Công việc) theo bộ lọc đang chọn.
        const rows = this._allRows(true).map((r) => ({
            level: r.level,
            label: r.label + (r.sub && r.kind !== "task" ? ` (${r.sub})` : ""),
            count: r.count,
            owner: r.owner,
            deadline: r.deadline,
            status: r.statusLabel || (r.badges || []).map((b) => `${b.value} ${b.label}`).join(", "),
            status_key: r.statusKey || "",
            pct: r.pct,
        }));
        if (!rows.length) {
            this.notification.add("Không có dữ liệu để xuất.", { type: "warning" });
            return;
        }
        this.state.exporting = true;
        try {
            const res = await this.orm.call("project.project", "export_lug_assign_board_xlsx", [rows, this.state.mode]);
            const link = document.createElement("a");
            link.href = `data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,${res.file_base64}`;
            link.download = res.filename;
            document.body.appendChild(link);
            link.click();
            link.remove();
        } catch (error) {
            console.error(error);
            this.notification.add(error?.data?.message || "Không xuất được Excel.", { type: "danger" });
        } finally {
            this.state.exporting = false;
        }
    }
}

export { STATUS_KEYS };
