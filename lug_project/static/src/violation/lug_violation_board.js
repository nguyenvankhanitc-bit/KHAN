/** @odoo-module **/
/**
 * Màn hình «Biên bản trễ Deadline» (thanh bên › BÁO CÁO DỰ ÁN › Biên bản):
 * 4 ô thống kê, bộ lọc Dự án / Tháng / tìm kiếm, bảng biên bản và popup chi tiết
 * (thanh trạng thái Chờ giải trình → Chờ xác nhận → Đã xác nhận → Đóng biên bản).
 */

import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { Dialog } from "@web/core/dialog/dialog";
import { debounce } from "@web/core/utils/timing";

const SEEN_KEY = "lug_violation_auto_seen";
const REPORT = "lug_project.report_deadline_violation";

function rpcMessage(error, fallback) {
    return (error && error.data && error.data.message) || (error && error.message) || fallback;
}

/**
 * Gom dòng biên bản: Dự án › Người vi phạm (dự án và người sắp theo tên).
 * Mỗi nhóm: count (số biên bản), late (đang trễ), draft (chờ giải trình).
 */
export function groupViolationRows(rows) {
    const byProject = new Map();
    for (const r of rows || []) {
        let g = byProject.get(r.project_id);
        if (!g) {
            g = { key: "p" + r.project_id, projectId: r.project_id, name: r.project, code: r.project_code, count: 0, late: 0, draft: 0, people: new Map() };
            byProject.set(r.project_id, g);
        }
        let u = g.people.get(r.violator_id);
        if (!u) {
            u = { key: g.key + "_u" + r.violator_id, name: r.violator, count: 0, late: 0, draft: 0, rows: [] };
            g.people.set(r.violator_id, u);
        }
        for (const x of [g, u]) {
            x.count += 1;
            x.late += r.still_late ? 1 : 0;
            x.draft += r.state === "draft" ? 1 : 0;
        }
        u.rows.push(r);
    }
    const byName = (a, b) => (a.name || "").localeCompare(b.name || "", "vi");
    return [...byProject.values()].sort(byName).map((g) => ({ ...g, people: [...g.people.values()].sort(byName) }));
}

function readFileB64(file) {
    return new Promise((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || "").split(",")[1] || "");
        reader.onerror = () => resolve("");
        reader.readAsDataURL(file);
    });
}

export class LugViolationDialog extends Component {
    static template = "lug_project.LugViolationDialog";
    static components = { Dialog };
    static props = { violationId: Number, close: Function, onChanged: { type: Function, optional: true } };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.steps = [
            { key: "draft", label: "Chờ giải trình" },
            { key: "explained", label: "Chờ xác nhận" },
            { key: "confirmed", label: "Đã xác nhận" },
            { key: "closed", label: "Đóng biên bản" },
        ];
        this.fixItems = [
            { key: "fix_remind", label: "Nhắc nhở và yêu cầu cập nhật tiến độ" },
            { key: "fix_explain", label: "Yêu cầu giải trình bổ sung" },
            { key: "fix_kpi", label: "Đánh giá theo tiêu chí / KPI đã công bố" },
            { key: "fix_escalate", label: "Chuyển cấp có thẩm quyền xem xét" },
            { key: "fix_other", label: "Khác" },
        ];
        this.yesNo = [
            { key: "reminded", label: "Đã nhắc nhở trước deadline" },
            { key: "risk_reported", label: "Đã báo nguy cơ trễ hạn" },
            { key: "extension", label: "Đã đề xuất / được chấp thuận gia hạn" },
        ];
        this.state = useState({ loading: true, error: "", d: null, drafts: {}, saving: false });
        onWillStart(() => this.load());
    }

    async load() {
        try {
            this.state.d = await this.orm.call("project.deadline.violation", "get_lug_violation_detail", [[this.props.violationId]]);
            this.state.error = "";
        } catch (error) {
            this.state.error = rpcMessage(error, "Không tải được biên bản.");
        } finally {
            this.state.loading = false;
        }
    }

    stepIndex(key) {
        return this.steps.findIndex((s) => s.key === key);
    }

    stepClass(step) {
        const cur = this.stepIndex(this.state.d.state);
        const idx = this.stepIndex(step.key);
        return "o_lvb_step" + (idx < cur ? " is-done" : idx === cur ? " is-current" : "");
    }

    val(key) {
        const drafts = this.state.drafts;
        if (key in drafts) {
            return drafts[key];
        }
        if (key.startsWith("fix_") && key in this.state.d.fix) {
            return this.state.d.fix[key];
        }
        return this.state.d[key];
    }

    setVal(key, value) {
        this.state.drafts[key] = value;
    }

    get dirty() {
        return Object.keys(this.state.drafts).length > 0;
    }

    async save() {
        if (!this.dirty) {
            return true;
        }
        this.state.saving = true;
        try {
            this.state.d = await this.orm.call("project.deadline.violation", "lug_violation_save", [
                [this.props.violationId],
                this.state.drafts,
            ]);
            this.state.drafts = {};
            this.notification.add("Đã lưu biên bản.", { type: "success" });
            this.props.onChanged?.();
            return true;
        } catch (error) {
            this.notification.add(rpcMessage(error, "Không lưu được biên bản."), { type: "danger" });
            return false;
        } finally {
            this.state.saving = false;
        }
    }

    async step(step) {
        if (!(await this.save())) {
            return;
        }
        try {
            this.state.d = await this.orm.call("project.deadline.violation", "lug_violation_step", [
                [this.props.violationId],
                step,
            ]);
            this.props.onChanged?.();
        } catch (error) {
            this.notification.add(rpcMessage(error, "Không chuyển được bước."), { type: "danger" });
        }
    }

    async onFiles(ev) {
        const files = [...(ev.target.files || [])];
        ev.target.value = "";
        if (!files.length) {
            return;
        }
        const payload = [];
        for (const file of files) {
            if (file.size > 25 * 1024 * 1024) {
                this.notification.add(`File «${file.name}» quá lớn (tối đa 25 MB).`, { type: "warning" });
                continue;
            }
            payload.push({ name: file.name, data: await readFileB64(file) });
        }
        if (!payload.length) {
            return;
        }
        try {
            this.state.d = await this.orm.call("project.deadline.violation", "lug_violation_add_files", [
                [this.props.violationId],
                payload,
            ]);
            this.notification.add(`Đã đính kèm ${payload.length} tài liệu.`, { type: "success" });
        } catch (error) {
            this.notification.add(rpcMessage(error, "Không đính kèm được tài liệu."), { type: "danger" });
        }
    }

    /** In biên bản: mở PDF trong tab mới để in. */
    print() {
        window.open(`/report/pdf/${REPORT}/${this.props.violationId}`, "_blank");
    }

    /** Xuất PDF: tải file về máy. */
    async exportPdf() {
        await this.action.doAction("lug_project.action_report_deadline_violation", {
            additionalContext: { active_ids: [this.props.violationId], active_id: this.props.violationId, active_model: "project.deadline.violation" },
            props: { resIds: [this.props.violationId] },
        });
    }

    async openFullForm() {
        this.props.close();
        await this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "project.deadline.violation",
            res_id: this.props.violationId,
            views: [[false, "form"]],
            target: "current",
        });
    }
}

/**
 * Popup 1 dự án: danh sách người vi phạm (bấm để xổ biên bản), bấm biên bản mở popup chi tiết.
 */
export class LugViolationProjectDialog extends Component {
    static template = "lug_project.LugViolationProjectDialog";
    static components = { Dialog };
    static props = {
        projectId: Number,
        name: { type: String, optional: true },
        code: { type: String, optional: true },
        search: { type: String, optional: true },
        month: { optional: true },
        kpi: { optional: true },
        close: Function,
    };

    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.state = useState({ loading: true, error: "", rows: [], open: {}, query: "" });
        onWillStart(() => this.load());
    }

    async load() {
        try {
            const data = await this.orm.call("project.deadline.violation", "get_lug_violation_board", [], {
                search: this.props.search || "",
                project_id: this.props.projectId || false,
                month: this.props.month || false,
                kpi: this.props.kpi || false,
                offset: 0,
                limit: 0,
            });
            this.state.rows = data.rows || [];
            this.state.error = "";
        } catch (error) {
            this.state.error = rpcMessage(error, "Không tải được biên bản.");
        } finally {
            this.state.loading = false;
        }
    }

    get group() {
        const groups = groupViolationRows(this.state.rows);
        return groups[0] || { key: "p" + this.props.projectId, name: this.props.name, code: this.props.code, count: 0, late: 0, draft: 0, people: [] };
    }

    /** Lọc người vi phạm theo tên (ô tìm trong popup). */
    get people() {
        const q = (this.state.query || "").trim().toLowerCase();
        const people = this.group.people;
        return q ? people.filter((u) => (u.name || "").toLowerCase().includes(q)) : people;
    }

    onQuery(ev) {
        this.state.query = ev.target.value;
    }

    isOpen(key) {
        return Boolean(this.state.open[key]);
    }

    toggle(key) {
        this.state.open[key] = !this.isOpen(key);
    }

    expandAll(open) {
        const next = {};
        for (const u of this.group.people) {
            next[u.key] = open;
        }
        this.state.open = next;
    }

    open(id) {
        this.dialog.add(LugViolationDialog, { violationId: id, onChanged: () => this.load() }, { onClose: () => this.load() });
    }
}

export class LugViolationBoard extends Component {
    static template = "lug_project.LugViolationBoard";
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.state = useState({
            loading: true,
            error: "",
            search: "",
            projectId: "",
            month: "",
            kpi: "",
            offset: 0,
            limit: 20,
            // "group": nhóm theo Dự án › Người vi phạm | "flat": danh sách phân trang
            mode: "group",
            data: { kpis: {}, rows: [], total: 0, projects: [], months: [], full: false, recent_auto: {} },
            toast: null,
        });
        this.kpiCards = [
            { key: "late", label: "Trễ hạn", icon: "fa-exclamation-triangle", tone: "late" },
            { key: "draft", label: "Chờ giải trình", icon: "fa-clock-o", tone: "warn" },
            { key: "explained", label: "Chờ xác nhận", icon: "fa-check-circle", tone: "info" },
            { key: "confirmed", label: "Đã xác nhận", icon: "fa-check-circle", tone: "ok" },
        ];
        this.onSearchInput = debounce(() => {
            this.state.offset = 0;
            this.load();
        }, 300);
        onWillStart(() => this.load(true));
    }

    async load(first = false) {
        try {
            const s = this.state;
            s.data = await this.orm.call("project.deadline.violation", "get_lug_violation_board", [], {
                search: s.search,
                project_id: s.projectId ? Number(s.projectId) : false,
                month: s.month || false,
                kpi: s.kpi || false,
                offset: s.mode === "group" ? 0 : s.offset,
                limit: s.mode === "group" ? 0 : s.limit,
            });
            s.error = "";
            if (first) {
                this._autoToast();
            }
        } catch (error) {
            this.state.error = rpcMessage(error, "Không tải được biên bản.");
        } finally {
            this.state.loading = false;
        }
    }

    /** «Tự động tạo biên bản thành công!» — hiện 1 lần cho mỗi đợt biên bản tự lập mới. */
    _autoToast() {
        const recent = this.state.data.recent_auto || {};
        let seen = 0;
        try {
            seen = Number(window.localStorage.getItem(SEEN_KEY) || 0);
        } catch {
            seen = 0;
        }
        if (recent.count && recent.last_id > seen) {
            this.state.toast = recent;
            // Tự ẩn sau 10 giây
            setTimeout(() => this.closeToast(), 10000);
            try {
                window.localStorage.setItem(SEEN_KEY, String(recent.last_id));
            } catch {
                // bỏ qua (trình duyệt chặn localStorage)
            }
        }
    }

    closeToast() {
        this.state.toast = null;
    }

    pad2(n) {
        return n < 10 ? "0" + n : String(n);
    }

    onFilter(field, ev) {
        this.state[field] = ev.target.value;
        this.state.offset = 0;
        this.load();
    }

    onSearch(ev) {
        this.state.search = ev.target.value;
        this.onSearchInput();
    }

    toggleKpi(key) {
        this.state.kpi = this.state.kpi === key ? "" : key;
        this.state.offset = 0;
        this.load();
    }

    page(delta) {
        const s = this.state;
        const next = s.offset + delta * s.limit;
        if (next < 0 || next >= s.data.total) {
            return;
        }
        s.offset = next;
        this.load();
    }

    setMode(mode) {
        if (this.state.mode === mode) {
            return;
        }
        this.state.mode = mode;
        this.state.offset = 0;
        this.load();
    }

    /** Dự án › Người vi phạm (dự án và người sắp theo tên). */
    get groups() {
        return groupViolationRows(this.state.data.rows);
    }

    /** Bấm 1 dự án: mở popup danh sách người vi phạm và biên bản của dự án đó (giữ bộ lọc đang chọn). */
    openProject(g) {
        const s = this.state;
        this.dialog.add(
            LugViolationProjectDialog,
            {
                projectId: g.projectId,
                name: g.name,
                code: g.code,
                search: s.search,
                month: s.month || false,
                kpi: s.kpi || false,
            },
            { onClose: () => this.load() }
        );
    }

    get rangeLabel() {
        const d = this.state.data;
        if (!d.total) {
            return "0 bản ghi";
        }
        if (this.state.mode === "group") {
            return `${this.groups.length} dự án · ${d.total} bản ghi`;
        }
        return `Hiển thị ${d.offset + 1}-${Math.min(d.offset + d.limit, d.total)} / ${d.total} bản ghi`;
    }

    open(id) {
        this.dialog.add(LugViolationDialog, { violationId: id, onChanged: () => this.load() }, { onClose: () => this.load() });
    }

    async create() {
        await this.action.doAction(
            {
                type: "ir.actions.act_window",
                name: "Tạo biên bản",
                res_model: "project.deadline.violation",
                views: [[false, "form"]],
                target: "new",
                context: { dialog_size: "extra-large" },
            },
            { onClose: () => this.load() }
        );
    }
}
