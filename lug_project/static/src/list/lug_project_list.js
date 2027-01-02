/** @odoo-module **/

import { Component, onWillStart, useExternalListener, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { debounce } from "@web/core/utils/timing";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { Dialog } from "@web/core/dialog/dialog";
import { lugRoman } from "../lug_roman";

const PAGE_SIZE = 35;

const LIST_TABS = [
    { key: "projects", label: "Dự án", icon: "fa-folder-open-o" },
    { key: "people", label: "Công việc cá nhân", icon: "fa-user" },
    { key: "flow", label: "Sơ đồ quy trình", icon: "fa-sitemap" },
];

const WORKFLOW_OPTIONS = [
    { key: "progress", label: "Đang làm" },
    { key: "pause", label: "Tạm dừng" },
    { key: "done", label: "Hoàn thành" },
    { key: "cancel", label: "Hủy" },
];

/** Nút lọc công việc trong phần chi tiết dự án (theo trạng thái công việc). */
const TASK_FILTER_OPTIONS = [
    // Trễ hạn: chưa hoàn thành và đã quá deadline (theo Timeleft của công việc)
    { key: "late", label: "Trễ hạn" },
    { key: "draft", label: "Chưa bắt đầu" },
    { key: "in_progress", label: "Đang làm" },
    { key: "done", label: "Hoàn thành" },
];

/** Lỗi server → câu hiển thị được cho người dùng. */
/** Nén ảnh trước khi lưu: cạnh dài tối đa 1024px, JPEG 60% (nền trắng cho ảnh trong suốt). */
function compressImage(dataUrl, maxSide = 1024, quality = 0.6) {
    return new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => {
            const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
            const w = Math.max(1, Math.round(img.width * scale));
            const h = Math.max(1, Math.round(img.height * scale));
            const canvas = document.createElement("canvas");
            canvas.width = w;
            canvas.height = h;
            const ctx = canvas.getContext("2d");
            ctx.fillStyle = "#fff";
            ctx.fillRect(0, 0, w, h);
            ctx.drawImage(img, 0, 0, w, h);
            const out = canvas.toDataURL("image/jpeg", quality);
            resolve(out.length < dataUrl.length ? out : dataUrl);
        };
        img.onerror = reject;
        img.src = dataUrl;
    });
}

/** Đọc file ảnh người dùng chọn → data URL đã nén; false nếu file không hợp lệ (đã báo lỗi). */
function readImageFile(file, notify) {
    return new Promise((resolve) => {
        if (!file.type.startsWith("image/")) {
            notify("Chỉ chọn được file hình ảnh.");
            resolve(false);
            return;
        }
        if (file.size > 30 * 1024 * 1024) {
            notify("Hình ảnh quá lớn (tối đa 30 MB).");
            resolve(false);
            return;
        }
        const reader = new FileReader();
        reader.onload = async () => {
            const original = String(reader.result || "");
            try {
                resolve(await compressImage(original));
            } catch {
                resolve(original);
            }
        };
        reader.onerror = () => resolve(false);
        reader.readAsDataURL(file);
    });
}

/** Chọn 1 / nhiều hình → nén → lưu ngay (dùng chung tab Thông tin dự án và Công việc cá nhân). */
/** Nút «BB»: mở biên bản vi phạm deadline của công việc (1 biên bản → form, nhiều → danh sách). */
async function openTaskViolations(comp, task, onClose) {
    const list = task.violations || [];
    if (!list.length) {
        return;
    }
    const action = comp.action || comp.env.services.action;
    const one = list.length === 1;
    await action.doAction(
        {
            type: "ir.actions.act_window",
            name: "Biên bản vi phạm deadline",
            res_model: "project.deadline.violation",
            res_id: one ? list[0].id : false,
            domain: one ? [] : [["task_id", "=", task.id]],
            views: one ? [[false, "form"]] : [[false, "list"], [false, "form"]],
            target: "new",
            context: { create: false },
        },
        { onClose: onClose || (() => {}) }
    );
}

function violationTitleOf(task) {
    return (task.violations || []).map((v) => `${v.name} – ${v.who}`).join("\n");
}

/** Dòng đã bấm «Sửa» → máy chủ cho sửa hình dù đã Hoàn thành / đã Lưu (vẫn kiểm tra deadline). */
function lugReopenOf(comp, task) {
    return Boolean(comp.isReopened && comp.isReopened(task));
}

/** File khác hình (PDF, Word, Excel...): đọc nguyên bản dạng base64, tối đa 25 MB. */
function readRawFile(file, notify) {
    return new Promise((resolve) => {
        if (file.size > 25 * 1024 * 1024) {
            notify(`File «${file.name}» quá lớn (tối đa 25 MB).`);
            resolve(false);
            return;
        }
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || "").split(",")[1] || false);
        reader.onerror = () => resolve(false);
        reader.readAsDataURL(file);
    });
}

/** Chọn hình và / hoặc file → hình được nén, file giữ nguyên → lưu ngay. */
async function uploadTaskImages(comp, task, ev) {
    const files = [...((ev.target && ev.target.files) || [])];
    ev.target.value = "";
    if (!files.length) {
        return;
    }
    const notify = (msg) => comp.notification.add(msg, { type: "warning" });
    const datas = [];
    const others = [];
    for (const file of files) {
        // SVG / HEIC không nén được trên trình duyệt → lưu như file thường.
        const isPic = file.type.startsWith("image/") && !["image/svg+xml", "image/heic", "image/heif"].includes(file.type);
        if (isPic) {
            const dataUrl = await readImageFile(file, notify);
            if (dataUrl) {
                datas.push(dataUrl.split(",")[1] || "");
            }
        } else {
            const data = await readRawFile(file, notify);
            if (data) {
                others.push({ name: file.name, data });
            }
        }
    }
    if (!datas.length && !others.length) {
        return;
    }
    const reopen = lugReopenOf(comp, task);
    try {
        if (datas.length) {
            Object.assign(task, await comp.orm.call("project.stage.task", "lug_add_images", [[task.id], datas, reopen]));
        }
        if (others.length) {
            Object.assign(task, await comp.orm.call("project.stage.task", "lug_add_files", [[task.id], others, reopen]));
        }
        const parts = [];
        if (datas.length) {
            parts.push(`${datas.length} hình ảnh`);
        }
        if (others.length) {
            parts.push(`${others.length} file`);
        }
        comp.notification.add(`Đã thêm ${parts.join(" và ")}.`, { type: "success" });
    } catch (error) {
        comp.notification.add(rpcErrorMessage(error, "Không lưu được hình ảnh / file."), { type: "danger" });
    }
}

function removeTaskImageConfirm(comp, task, img) {
    comp.dialog.add(ConfirmationDialog, {
        title: img.is_file ? "Xóa file" : "Xóa hình ảnh",
        body: img.is_file
            ? `Xóa file «${img.name}» của công việc «${task.name}»?`
            : `Xóa hình ảnh này của công việc «${task.name}»?`,
        confirmLabel: "Xóa",
        cancelLabel: "Hủy",
        confirm: async () => {
            try {
                const res = await comp.orm.call("project.stage.task", "lug_remove_image", [[task.id], img.key, lugReopenOf(comp, task)]);
                Object.assign(task, res);
                comp.notification.add(img.is_file ? "Đã xóa file." : "Đã xóa hình ảnh.", { type: "success" });
            } catch (error) {
                comp.notification.add(rpcErrorMessage(error, "Không xóa được hình ảnh."), { type: "danger" });
            }
        },
        cancel: () => {},
    });
}

function rpcErrorMessage(error, fallback) {
    return error?.data?.message || fallback;
}

/** Tab "Công việc cá nhân": công việc dự án gom theo từng nhân sự. */
export class LugProjectPeople extends Component {
    static template = "lug_project.LugProjectPeople";
    // projectId: nhúng bảng công việc của 1 dự án (trong popup tab Dự án), hiện cả việc đã hoàn thành.
    // onGantt(projectId): nút "Xem Gantt Chart"; onDirty(n): báo số thay đổi chưa lưu cho popup Dự án.
    static props = {
        projectId: { type: Number, optional: true },
        onGantt: { type: Function, optional: true },
        onDirty: { type: Function, optional: true },
    };
    // Getter: LugProjectFlow khai báo phía dưới file.
    static get components() {
        return { LugProjectFlow };
    }

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        // Hằng JS (không phải chữ trong template) → Odoo không tự dịch "Link" thành "Liên kết".
        this.linkHeader = "Link";
        this.taskStates = [
            { key: "draft", label: "Chưa bắt đầu" },
            { key: "in_progress", label: "Đang làm" },
            { key: "done", label: "Hoàn thành" },
        ];
        this.state = useState({
            loading: true,
            error: "",
            uid: 0,
            only_me: false,
            people: [],
            projects: [],
            search: "",
            userId: "",
            projectId: this.props.projectId ? String(this.props.projectId) : "",
            // Mặc định hiện cả việc đã Hoàn thành
            status: "all",
            collapsed: {},
            // Dự án đang mở popup ở tab Công việc cá nhân (false = không mở)
            popupId: false,
            // Tab trong popup: "tasks" (Công việc cá nhân) | "flow" (Sơ đồ quy trình)
            popupTab: "tasks",
            // Chế độ Chỉnh sửa: editId = dự án đang sửa; drafts = {taskId: {field: value}} chờ bấm Lưu
            editId: false,
            drafts: {},
            // Dòng đã bấm «Sửa» (mở khóa trên màn hình; bấm Lưu mới ghi): {taskId: true}
            reopened: {},
            saving: false,
            // Đã bấm vào 1 ô nhập trong bảng → nút Lưu sáng lên ngay (không chờ rời ô).
            inputFocus: false,
        });
        this.dialog = useService("dialog");
        useExternalListener(window, "keydown", (ev) => {
            if (ev.key !== "Escape" || !this.state.popupId) {
                return;
            }
            if (document.querySelector(".modal.show, .o_dialog")) {
                return;
            }
            this.closeGroupPopup();
        });
        onWillStart(() => this.load());
    }

    async load() {
        try {
            const data = await this.orm.call("project.project", "get_lug_people_tasks", []);
            Object.assign(this.state, data, { error: "" });
        } catch (error) {
            console.error(error);
            this.state.error = rpcErrorMessage(error, "Không tải được công việc cá nhân.");
        } finally {
            this.state.loading = false;
        }
    }

    matchTask(task, person) {
        const { projectId, status, search } = this.state;
        if (projectId && task.project.id !== Number(projectId)) {
            return false;
        }
        // Mặc định ẩn việc đã Hoàn thành; chỉ hiện khi lọc "Hoàn thành" hoặc "Tất cả".
        if (!status && task.state === "done") {
            return false;
        }
        if (status === "late" ? !task.late : status && status !== "all" && task.state !== status) {
            return false;
        }
        const query = search.trim().toLowerCase();
        return (
            !query ||
            [person.name, task.name, task.work_name || "", task.project.code, task.project.name].some((text) =>
                text.toLowerCase().includes(query)
            )
        );
    }

    /** Các dự án (trong bộ lọc) mà người này tham gia nhưng chưa được giao việc nào. */
    idleProjects(person) {
        const { projectId, status, search } = this.state;
        const inScope = (project) => !projectId || project.id === Number(projectId);
        // Bộ lọc "Tất cả" vẫn liệt kê dự án chưa giao việc như khi không lọc.
        if ((status && status !== "all") || person.tasks.some((task) => inScope(task.project))) {
            return [];
        }
        const query = search.trim().toLowerCase();
        const projects = person.projects.filter(inScope);
        const matched =
            !query ||
            [person.name, ...projects.flatMap((p) => [p.code, p.name])].some((text) =>
                text.toLowerCase().includes(query)
            );
        return matched ? projects : [];
    }

    get groups() {
        const groups = [];
        for (const person of this.state.people) {
            if (this.state.userId && person.id !== Number(this.state.userId)) {
                continue;
            }
            const tasks = person.tasks.filter((task) => this.matchTask(task, person));
            const idleProjects = this.idleProjects(person);
            if (tasks.length || idleProjects.length) {
                groups.push({
                    person,
                    tasks,
                    idleProjects,
                    done: tasks.filter((task) => task.state === "done").length,
                    late: tasks.filter((task) => task.late).length,
                });
            }
        }
        return groups;
    }

    /** Gom công việc theo dự án (mỗi công việc chỉ hiện 1 lần dù nhiều người cùng làm). */
    get projectGroups() {
        const byProject = new Map();
        const groupOf = (project) => {
            let g = byProject.get(project.id);
            if (!g) {
                g = { project, tasks: [], seen: new Set(), done: 0, late: 0, cost: 0 };
                byProject.set(project.id, g);
            }
            return g;
        };
        for (const person of this.state.people) {
            if (this.state.userId && person.id !== Number(this.state.userId)) {
                continue;
            }
            for (const task of person.tasks) {
                if (!this.matchTask(task, person)) {
                    continue;
                }
                const g = groupOf(task.project);
                if (g.seen.has(task.id)) {
                    continue;
                }
                g.seen.add(task.id);
                g.tasks.push(task);
                g.done += task.state === "done" ? 1 : 0;
                g.late += task.late ? 1 : 0;
                g.cost += Number(task.cost) || 0;
            }
            for (const project of this.idleProjects(person)) {
                groupOf(project);
            }
        }
        // Trong mỗi dự án: nhóm tiếp theo giai đoạn La Mã (I, II, III...) đúng thứ tự.
        const groups = [...byProject.values()];
        for (const g of groups) {
            const phases = new Map();
            for (const task of g.tasks) {
                const key = task.stage_index || 0;
                if (!phases.has(key)) {
                    phases.set(key, { key, label: task.stage, tone: task.stage_tone, tasks: [], done: 0 });
                }
                const ph = phases.get(key);
                ph.tasks.push(task);
                ph.done += task.state === "done" ? 1 : 0;
            }
            g.phases = [...phases.values()].sort((a, b) => a.key - b.key);
        }
        return groups;
    }

    formatCost(value) {
        const num = Number(value) || 0;
        return num ? num.toLocaleString("vi-VN") : "—";
    }

    /** Ô chi phí đang nhập: chỉ giữ chữ số, hiển thị dạng 1.000.000. */
    costInputValue(value) {
        const num = typeof value === "string"
            ? Number(value.split("").filter((ch) => ch >= "0" && ch <= "9").join("")) || 0
            : Number(value) || 0;
        return num ? num.toLocaleString("vi-VN") : "";
    }

    onCostInput(ev) {
        const digits = ev.target.value.split("").filter((ch) => ch >= "0" && ch <= "9").join("");
        ev.target.value = digits ? Number(digits).toLocaleString("vi-VN") : "";
    }

    /** Lưu 1 ô của công việc ngay khi rời ô / chọn xong. */
    /** Chỉ ghi nhớ thay đổi; bấm Lưu mới ghi vào hệ thống. */
    saveCell(task, field, value) {
        this.state.drafts[task.id] = { ...(this.state.drafts[task.id] || {}), [field]: value };
        this.props.onDirty?.(this.pendingCount);
    }

    /** Giá trị đang nhập chưa Lưu (nếu có) — để vẽ lại không làm mất chữ vừa gõ. */
    draftOf(task, field, fallback) {
        const draft = this.state.drafts[task.id];
        return draft && field in draft ? draft[field] : fallback;
    }

    /** Cột Hình ảnh: thêm được nhiều hình, lưu ngay (không chờ nút Lưu). */
    uploadTaskImage(task, ev) {
        return uploadTaskImages(this, task, ev);
    }

    removeTaskImage(task, img) {
        removeTaskImageConfirm(this, task, img);
    }

    get pendingCount() {
        return Object.values(this.state.drafts).reduce((n, d) => n + Object.keys(d).length, 0);
    }

    _findTask(taskId) {
        for (const person of this.state.people) {
            const task = person.tasks.find((t) => t.id === taskId);
            if (task) {
                return task;
            }
        }
        return null;
    }

    startEdit(projectId) {
        this.state.drafts = {};
        this.state.editId = projectId;
    }

    /** Bấm vào ô nhập / chọn bất kỳ trong bảng → bật nút Lưu. */
    onTableFocus(ev) {
        const el = ev.target;
        if (el && ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName) && !el.disabled && !el.readOnly) {
            this.state.inputFocus = true;
        }
    }

    cancelEdit() {
        this.state.inputFocus = false;
        // Vẽ lại các dòng đã sửa để ô nhập trở về giá trị cũ.
        for (const taskId of Object.keys(this.state.drafts)) {
            for (const person of this.state.people) {
                for (const task of person.tasks) {
                    if (task.id === Number(taskId)) {
                        task._rev = (task._rev || 0) + 1;
                    }
                }
            }
        }
        for (const taskId of Object.keys(this.state.reopened)) {
            const task = this._findTask(Number(taskId));
            if (task) {
                task._rev = (task._rev || 0) + 1;
            }
        }
        this.state.reopened = {};
        this.state.drafts = {};
        this.state.editId = false;
        this.props.onDirty?.(0);
    }

    /** Nút «Sửa»: chỉ mở khóa dòng trên màn hình (không đổi dữ liệu); bấm Lưu mới ghi.
     *  Máy chủ kiểm tra lại: Người phụ trách và hôm nay < deadline. */
    reopenTask(task) {
        this.state.reopened[task.id] = true;
        task._rev = (task._rev || 0) + 1;
    }

    isReopened(task) {
        return Boolean(this.state.reopened[task.id]);
    }

    /** Ô nhập trên dòng: Người phụ trách, việc chưa Hoàn thành; hoặc dòng đã bấm «Sửa». */
    rowEditable(task) {
        return this.isReopened(task) || Boolean(task.can_edit && task.state !== "done");
    }

    /** Bấm Lưu: ghi lần lượt mọi thay đổi (trạng thái trước để % / ngày hoàn thành tính đúng). */
    async saveEdits() {
        const order = ["state", "execution_date", "deadline", "date_done", "lug_work_name", "lug_image", "link", "cost", "notes"];
        const entries = Object.entries(this.state.drafts);
        this.state.inputFocus = false;
        if (!entries.length) {
            // Bấm Lưu khi chưa đổi gì: không có gì để ghi.
            this.notification.add("Chưa có thay đổi nào để lưu.", { type: "info" });
            return;
        }
        this.state.saving = true;
        let ok = 0;
        let failed = 0;
        const savedIds = [];
        try {
            for (const [taskId, fields] of entries) {
                const task = this._findTask(Number(taskId));
                const keys = Object.keys(fields).sort((a, b) => order.indexOf(a) - order.indexOf(b));
                let taskOk = false;
                for (const field of keys) {
                    if (task && (await this.writeCell(task, field, fields[field]))) {
                        ok += 1;
                        taskOk = true;
                    } else {
                        failed += 1;
                    }
                }
                if (taskOk) {
                    savedIds.push(Number(taskId));
                }
            }
            // Người phụ trách bấm Lưu → khóa công việc vừa lưu (quản lý thì máy chủ bỏ qua).
            if (savedIds.length) {
                try {
                    await this.orm.call("project.project", "lug_people_lock_tasks", [savedIds]);
                } catch (error) {
                    this.notification.add(rpcErrorMessage(error, "Không khóa được công việc."), { type: "warning" });
                }
            }
        } finally {
            this.state.saving = false;
        }
        this.state.drafts = {};
        this.state.reopened = {};
        this.state.editId = false;
        this.props.onDirty?.(0);
        // Cùng 1 công việc có thể nằm ở nhiều nhân sự → tải lại để mọi chỗ hiện giá trị mới.
        await this.load();
        if (ok) {
            this.notification.add(`Đã lưu ${ok} thay đổi.`, { type: "success" });
        }
        if (failed) {
            this.notification.add(`${failed} thay đổi không lưu được.`, { type: "warning" });
        }
    }

    async writeCell(task, field, value) {
        try {
            const fresh = await this.orm.call("project.project", "lug_people_save_task", [
                task.id,
                field,
                value,
                this.isReopened(task),
            ]);
            Object.assign(task, fresh);
            return true;
        } catch (error) {
            this.notification.add(rpcErrorMessage(error, "Không lưu được công việc."), {
                type: "danger",
            });
            // Hoàn lại giá trị cũ trên màn hình.
            Object.assign(task, { _rev: (task._rev || 0) + 1 });
            return false;
        }
    }

    openDatePicker(ev) {
        const native = ev.currentTarget.parentElement.querySelector(".o_lug_pc_native");
        if (native && native.showPicker) {
            native.showPicker();
        }
    }

    /** yyyy-mm-dd (lịch trình duyệt) → dd/mm/yyyy rồi lưu. */
    onNativeDate(task, field, ev) {
        const iso = ev.target.value;
        if (!iso) {
            return;
        }
        const [y, m, d] = iso.split("-");
        const text = ev.target.parentElement.querySelector('input[type="text"]');
        if (text) {
            text.value = `${d}/${m}/${y}`;
        }
        this.saveCell(task, field, `${d}/${m}/${y}`);
    }

    isoOf(text) {
        const parts = (text || "").split("/");
        return parts.length === 3 ? `${parts[2]}-${parts[1]}-${parts[0]}` : "";
    }

    get isMine() {
        return Number(this.state.userId) === this.state.uid;
    }

    toggleMine() {
        this.state.userId = this.isMine ? "" : String(this.state.uid);
    }

    onFilter(field, ev) {
        this.state[field] = ev.target.value;
    }

    /** Bấm thanh dự án → mở popup công việc của dự án đó; bấm lại / X / nền mờ / Esc → đóng. */
    toggleGroup(projectId) {
        if (this.state.popupId === projectId) {
            this.closeGroupPopup();
            return;
        }
        this.cancelEdit();
        this.state.popupId = projectId;
        this.state.popupTab = "tasks";
    }

    closeGroupPopup() {
        if (this.pendingCount) {
            this.dialog.add(ConfirmationDialog, {
                title: "Chưa lưu thay đổi",
                body: `Có ${this.pendingCount} thay đổi chưa lưu. Đóng và bỏ các thay đổi này?`,
                confirmLabel: "Bỏ thay đổi",
                cancelLabel: "Quay lại",
                confirm: () => {
                    this.cancelEdit();
                    this.state.popupId = false;
                },
                cancel: () => {},
            });
            return;
        }
        this.cancelEdit();
        this.state.popupId = false;
    }

    openTask(taskId) {
        openLugTaskRow(this, taskId, () => this.load());
    }

    openViolations(task) {
        return openTaskViolations(this, task);
    }

    violationTitle(task) {
        return violationTitleOf(task);
    }
}

/** Popup «Công việc chi tiết»: đúng 1 dòng như bảng Công việc cá nhân
 *  (cùng cột, cùng quy tắc Sửa / Lưu, thêm / xóa hình). */
export class LugTaskRowDialog extends LugProjectPeople {
    static template = "lug_project.LugTaskRowDialog";
    static components = { Dialog };
    static props = {
        taskId: Number,
        close: Function,
    };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.dialog = useService("dialog");
        this.linkHeader = "Link";
        this.taskStates = [
            { key: "draft", label: "Chưa bắt đầu" },
            { key: "in_progress", label: "Đang làm" },
            { key: "done", label: "Hoàn thành" },
        ];
        this.state = useState({
            loading: true,
            error: "",
            row: null,
            project: null,
            stage: "",
            full: false,
            people: [{ tasks: [] }],
            editId: false,
            drafts: {},
            reopened: {},
            saving: false,
            inputFocus: false,
        });
        onWillStart(() => this.load());
    }

    async load() {
        try {
            const data = await this.orm.call("project.project", "get_lug_task_row", [this.props.taskId]);
            this.state.row = data.row;
            this.state.project = data.project;
            this.state.stage = data.stage;
            this.state.full = data.full;
            this.state.people = [{ tasks: [data.row] }];
            this.state.error = "";
        } catch (error) {
            console.error(error);
            this.state.error = rpcErrorMessage(error, "Không tải được công việc.");
        } finally {
            this.state.loading = false;
        }
    }

    /** Dòng hiện tại (đã nằm trong state.people → cùng đối tượng khi tải lại). */
    get row() {
        return this.state.people[0].tasks[0] || null;
    }

    async saveEdits() {
        await super.saveEdits();
        this.state.row = this.row;
    }

    /** Đang ở trong popup chi tiết rồi: bấm tên công việc không mở thêm gì. */
    openTask() {}

    /** Quản lý: mở form Odoo đầy đủ (người phụ trách, giám sát, đối tác...). */
    async openFullForm() {
        const act = await this.orm.call("project.stage.task", "action_open_popup", [[this.props.taskId]]);
        this.props.close();
        await this.action.doAction(act);
    }
}

/** Mở popup «Công việc chi tiết» (1 dòng như bảng Công việc cá nhân); đóng → onClose (tải lại). */
export function openLugTaskRow(comp, taskId, onClose) {
    const dialog = comp.dialog || comp.env.services.dialog;
    dialog.add(LugTaskRowDialog, { taskId: Number(taskId) }, { onClose: onClose || (() => {}) });
}

/** Tab "Sơ đồ quy trình": các giai đoạn của 1 dự án nối tiếp nhau, kèm công việc. */
export class LugProjectFlow extends Component {
    static template = "lug_project.LugProjectFlow";
    // projectId: nhúng sơ đồ 1 dự án (trong popup Công việc cá nhân), không có danh sách/popup riêng.
    static props = { projectId: { type: Number, optional: true } };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.stateLabels = {
            done: "Hoàn thành",
            active: "Đang thực hiện",
            todo: "Chờ thực hiện",
            empty: "Chưa có công việc",
        };
        // Biểu tượng đi kèm màu trạng thái (giai đoạn + công việc) để không chỉ phân biệt bằng màu.
        this.stateIcons = {
            done: "fa-check-circle",
            active: "fa-play-circle",
            in_progress: "fa-play-circle",
            todo: "fa-clock-o",
            draft: "fa-clock-o",
            empty: "fa-circle-o",
            late: "fa-exclamation-circle",
        };
        // collapsed: {stageId: true} — giữ nguyên khi tải lại sơ đồ hoặc đổi dự án.
        // popupId: dự án đang mở popup sơ đồ (false = không mở).
        this.state = useState({ loading: true, error: "", projects: [], flow: false, collapsed: {}, popupId: false });
        useExternalListener(window, "keydown", (ev) => {
            if (ev.key !== "Escape" || !this.state.popupId) {
                return;
            }
            if (document.querySelector(".modal.show, .o_dialog")) {
                return;
            }
            this.closeFlowPopup();
        });
        onWillStart(() => this.load(this.props.projectId || false));
    }

    /** Màu + biểu tượng cho trạng thái dự án, dùng chung bảng màu trạng thái của sơ đồ. */
    get projectStatus() {
        const status = this.state.flow.status;
        if (status === "done") {
            return { tone: "done", icon: "fa-check-circle" };
        }
        if (status === "pause") {
            return { tone: "empty", icon: "fa-pause-circle" };
        }
        if (status === "cancel" || status === "closed") {
            return { tone: "late", icon: "fa-ban" };
        }
        return { tone: "in_progress", icon: "fa-play-circle" };
    }

    /** Số công việc trễ hạn (chưa hoàn thành, quá deadline) của giai đoạn. */
    lateCount(stage) {
        return stage.tasks.filter((task) => task.late).length;
    }

    /** Độ rộng thanh tiến độ, giới hạn 0–100%. */
    barWidth(value, total = 100) {
        const pct = total ? (Number(value) / total) * 100 : 0;
        return `width: ${Math.min(100, Math.max(0, pct || 0))}%`;
    }

    /** Giai đoạn có công việc mới thu gọn/mở rộng được. */
    get collapsibleStages() {
        return this.state.flow.stages.filter((stage) => stage.total);
    }

    get allCollapsed() {
        return this.collapsibleStages.every((stage) => this.state.collapsed[stage.id]);
    }

    toggleStage(stageId) {
        this.state.collapsed[stageId] = !this.state.collapsed[stageId];
    }

    toggleAllStages() {
        const collapse = !this.allCollapsed;
        for (const stage of this.collapsibleStages) {
            this.state.collapsed[stage.id] = collapse;
        }
    }

    async load(projectId = false) {
        const request = (this.lastRequest = Symbol());
        try {
            const data = await this.orm.call("project.project", "get_lug_project_flow", [projectId]);
            if (request === this.lastRequest) {
                Object.assign(this.state, data, { error: "" });
            }
        } catch (error) {
            console.error(error);
            if (request === this.lastRequest) {
                this.state.error = rpcErrorMessage(error, "Không tải được sơ đồ quy trình.");
            }
        } finally {
            this.state.loading = false;
        }
    }

    /** Bấm thanh dự án → mở popup sơ đồ của dự án đó (tải sơ đồ nếu chưa có). */
    toggleFlow(projectId) {
        if (this.state.popupId === projectId) {
            this.closeFlowPopup();
            return;
        }
        this.state.popupId = projectId;
        if (!this.state.flow || this.state.flow.id !== projectId) {
            this.load(projectId);
        }
    }

    closeFlowPopup() {
        this.state.popupId = false;
    }

    openTask(taskId) {
        openLugTaskRow(this, taskId, () => this.load(this.state.flow.id));
    }
}

export class LugProjectList extends Component {
    static template = "lug_project.LugProjectList";
    static components = { LugProjectPeople, LugProjectFlow };
    static props = {
        onNew: { type: Function, optional: true },
        onGantt: { type: Function, optional: true },
        archived: { type: Boolean, optional: true },
        overdue: { type: Boolean, optional: true },
        perm: { type: Object, optional: true },
    };

    get canWrite() {
        return this.props.perm?.write !== false;
    }

    /** Nút «Sửa dự án»: theo quyền Sửa của dòng «Thêm dự án» trên ma trận. */
    get canEditProject() {
        return !this.props.perm || this.props.perm.editProject !== false;
    }

    /** Administrator / Quản lý dự án: được bỏ Hoàn thành của công việc. */
    get canReopen() {
        return !this.props.perm || this.props.perm.full !== false;
    }

    get canExport() {
        return this.props.perm?.export !== false;
    }

    get canCreate() {
        return this.props.perm?.create !== false;
    }

    get permKwargs() {
        return { context: { lug_perm_group: this.props.perm?.group || "list" } };
    }

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.workflowOptions = WORKFLOW_OPTIONS;
        this.taskFilterOptions = TASK_FILTER_OPTIONS;
        // Ẩn tab không có quyền Xem (ma trận phân quyền).
        this.tabs = LIST_TABS.filter((tab) => this.props.perm?.[tab.key] !== false);
        useExternalListener(window, "keydown", (ev) => this._onPopupKeydown(ev));
        this.state = useState({
            tab: "projects",
            loading: true,
            exporting: false,
            search: "",
            offset: 0,
            total: 0,
            rows: [],
            expandedId: false,
            // Tab trong popup dự án: "info" | "people" | "flow"
            popupTab: "info",
            // Số thay đổi chưa lưu ở tab Công việc cá nhân trong popup
            peopleDirty: 0,
            detailLoading: false,
            taskFilter: {},
            phaseOpen: {},
            details: {},
            selected: {},
            selectAllTrash: false,
            priority: "",
            typeId: "",
            status: "",
            managerId: "",
            datePreset: "",
            dateField: "deadline",
            dateFrom: "",
            dateTo: "",
            types: [],
            managers: [],
            statuses: WORKFLOW_OPTIONS,
            canDelete: false,
        });
        this._loadDebounced = debounce(() => this.loadList(), 300);

        onWillStart(async () => {
            await this.loadMeta();
            await this.loadList();
        });
    }

    /** Thùng rác và Dự án trễ hạn dùng chung component này nhưng không có tab. */
    get showTabs() {
        return !this.props.archived && !this.props.overdue;
    }

    async setTab(tab) {
        if (tab === this.state.tab) {
            return;
        }
        this.state.tab = tab;
        if (tab === "projects") {
            // Công việc có thể đã được sửa ở 2 tab kia.
            const openId = this.state.expandedId;
            this.state.details = {};
            await Promise.all([this.reloadListSilently(), openId && this.loadDetail(openId)]);
        }
    }

    get pagerLabel() {
        const total = this.state.total || 0;
        if (!total) {
            return "0 / Tổng số 0";
        }
        const from = this.state.offset + 1;
        const to = Math.min(this.state.offset + this.state.rows.length, total);
        return `${from}-${to} / Tổng số ${total}`;
    }

    get canPrev() {
        return this.state.offset > 0;
    }

    get canNext() {
        return this.state.offset + this.state.rows.length < this.state.total;
    }

    get selectedIds() {
        return Object.entries(this.state.selected)
            .filter(([, on]) => on)
            .map(([id]) => Number(id));
    }

    get allPageSelected() {
        const rows = this.state.rows;
        return Boolean(rows.length) && rows.every((row) => this.state.selected[row.id]);
    }

    get filterParams() {
        return {
            search: this.state.search,
            priority: this.state.priority || null,
            type_id: this.state.typeId || null,
            status: this.state.status || null,
            manager_id: this.state.managerId || null,
            date_preset: this.state.datePreset || null,
            date_field: this.state.dateField || "deadline",
            date_from: this.state.dateFrom || null,
            date_to: this.state.dateTo || null,
            archived: Boolean(this.props.archived),
            overdue: Boolean(this.props.overdue),
        };
    }

    isExpanded(projectId) {
        return this.state.expandedId === projectId;
    }

    isSelected(projectId) {
        return Boolean(this.state.selected[projectId]);
    }

    formatMoney(value) {
        return (Number(value) || 0).toLocaleString("vi-VN", { maximumFractionDigits: 0 });
    }

    /** Thời gian thực hiện: «01/01 – 10/01/2027» (cùng năm thì bỏ năm ở ngày bắt đầu). */
    periodLabel(row) {
        const start = row.date_start || "";
        const end = row.date_end || "";
        if (!start && !end) {
            return "—";
        }
        if (!start || !end) {
            return start || end;
        }
        const sameYear = start.length === 10 && end.length === 10 && start.slice(6) === end.slice(6);
        return `${sameYear ? start.slice(0, 5) : start} – ${end}`;
    }

    onMoneyInput(ev) {
        const digits = (ev.target.value || "").replace(/\D/g, "");
        ev.target.value = digits ? Number(digits).toLocaleString("vi-VN") : "";
    }

    async saveFinance(row, field, value) {
        try {
            const finance = await this.orm.call("project.project", "lug_set_finance", [[row.id], field, value], this.permKwargs);
            if (finance) {
                row.finance = finance;
            }
        } catch (error) {
            this.notification.add(
                error?.data?.message || error?.message || "Không lưu được số liệu.",
                { type: "danger" }
            );
            await this.reloadListSilently();
        }
    }

    /** Cột Hình ảnh bảng giai đoạn: chọn 1 / nhiều hình → nén → lưu ngay. */
    uploadTaskImage(task, ev) {
        return uploadTaskImages(this, task, ev);
    }

    removeTaskImage(task, img) {
        removeTaskImageConfirm(this, task, img);
    }

    /** Cột Chi phí của bảng giai đoạn = Chi phí công việc (giống tab Công việc cá nhân). */
    async saveTaskCost(projectId, task, value) {
        try {
            const res = await this.orm.call("project.stage.task", "lug_set_cost", [[task.id], value], this.permKwargs);
            task.cost = res.cost;
            const row = this.state.rows.find((item) => item.id === projectId);
            if (row && res.finance) {
                row.finance = res.finance;
            }
        } catch (error) {
            this.notification.add(
                error?.data?.message || error?.message || "Không lưu được Chi phí.",
                { type: "danger" }
            );
            await this.refreshDetailSilently(projectId);
        }
    }

    progressLabel(detail) {
        const pct = detail.progress_pct || 0;
        const done = detail.progress_done || 0;
        const total = detail.progress_total || 0;
        return `${pct}% (${done}/${total} việc)`;
    }

    keepOpen() {
        return true;
    }

    decorateRow(row) {
        const pct = Math.max(0, Math.min(100, Number(row.progress_pct) || 0));
        const late = Boolean(row.deadline_late);
        const closed = row.status === "done" || row.status === "cancel";
        const statusTone = late && !closed ? "late" : row.status || "progress";
        const donutColor = late ? "#ef4444" : pct >= 50 ? "#22c55e" : "#f59e0b";
        const steps = (row.phase && row.phase.steps) || [];
        // Dự án có hơn 4 giai đoạn (vd: điền theo mẫu EVENT) thì hiện đúng tên từng giai đoạn.
        const labels =
            steps.length > 4
                ? steps.map((step) => step.name.replace(/\s*\([^)]*\)/g, ""))
                : ["Chuẩn bị", "Thực hiện", "Nghiệm thu", "Đóng DA"];
        const type = row.type || {};
        const assignees = row.assignees && row.assignees.users ? row.assignees : { users: [], extra: 0 };
        return Object.assign(row, {
            progress_pct: pct,
            status_tone: statusTone,
            status_badge: statusTone === "late" ? "Trễ hạn" : row.status_label || "Đang làm",
            donut_style: "background: conic-gradient(" + donutColor + " " + pct * 3.6 + "deg, #e2e8f0 0deg);",
            bar_class: late ? "is-late" : pct >= 50 ? "is-high" : "is-mid",
            pills: labels.map((name, index) => ({
                index: lugRoman(index + 1),
                name: name,
                state: (steps[index] && steps[index].state) || "todo",
                tone: (steps[index] && steps[index].tone) || "empty",
                done: (steps[index] && steps[index].done) || 0,
                total: (steps[index] && steps[index].total) || 0,
            })),
            type_tone: type.tone || "none",
            type_label: type.label || "",
            manager_name: row.manager && row.manager.name ? row.manager.name : "—",
            leader_names: row.leader_names || (row.manager && row.manager.name) || "—",
            assignees: assignees,
            dl_state: row.deadline_state || "none",
            dl_badge: row.deadline_badge || "Chưa đặt hạn",
            contract_files: row.contract_files || [],
        });
    }

    donutStyle(row) {
        const pct = Math.max(0, Math.min(100, Number(row.progress_pct) || 0));
        const color = row.deadline_late ? "#ef4444" : pct >= 50 ? "#22c55e" : "#f59e0b";
        return `background: conic-gradient(${color} ${pct * 3.6}deg, #e2e8f0 0deg);`;
    }

    barClass(row) {
        if (row.deadline_late) {
            return "is-late";
        }
        return (Number(row.progress_pct) || 0) >= 50 ? "is-high" : "is-mid";
    }

    cardStatus(row) {
        if (row.deadline_late && row.status === "progress") {
            return { label: "Trễ hạn", tone: "late" };
        }
        return { label: row.status_label || "Đang làm", tone: row.status || "progress" };
    }

    phasePills(row) {
        const labels = ["Chuẩn bị", "Thực hiện", "Nghiệm thu", "Đóng DA"];
        const steps = row.phase?.steps || [];
        return labels.map((name, index) => {
            const step = steps[index] || {};
            return { index: index + 1, name, state: step.state || "todo" };
        });
    }

    async loadMeta() {
        try {
            const meta = await this.orm.call("project.project", "get_lug_project_list_meta", []);
            this.state.types = meta.types || [];
            this.state.managers = meta.managers || [];
            this.state.statuses = meta.statuses || WORKFLOW_OPTIONS;
            this.state.canDelete = Boolean(meta.can_delete);
        } catch (error) {
            console.error(error);
        }
    }

    onSearchInput(ev) {
        this.state.search = ev.target.value;
        this.state.offset = 0;
        this._loadDebounced();
    }

    onFilterChange(field, ev) {
        this.state[field] = ev.target.value;
        this.state.offset = 0;
        this.loadList();
    }

    onUrgentOnly() {
        this.state.priority = this.state.priority === "urgent" ? "" : "urgent";
        this.state.offset = 0;
        this.loadList();
    }

    async loadList() {
        this.state.loading = true;
        try {
            const data = await this.orm.call("project.project", "get_lug_project_list_data", [], {
                ...this.filterParams,
                ...this.permKwargs,
                offset: this.state.offset,
                limit: PAGE_SIZE,
            });
            this.state.total = data.total || 0;
            this.state.rows = (data.rows || []).map((row) => this.decorateRow(row));
            if (
                this.state.expandedId &&
                !this.state.rows.some((row) => row.id === this.state.expandedId)
            ) {
                this.state.expandedId = false;
            }
        } catch (error) {
            console.error(error);
            this.state.rows = [];
            this.state.total = 0;
        } finally {
            this.state.loading = false;
        }
    }

    prevPage() {
        if (!this.canPrev) {
            return;
        }
        this.state.offset = Math.max(0, this.state.offset - PAGE_SIZE);
        this.loadList();
    }

    nextPage() {
        if (!this.canNext) {
            return;
        }
        this.state.offset += PAGE_SIZE;
        this.loadList();
    }

    toggleSelect(projectId, ev) {
        ev.stopPropagation();
        this.state.selected[projectId] = !this.state.selected[projectId];
    }

    toggleSelectAll(ev) {
        ev.stopPropagation();
        const next = !this.allPageSelected;
        for (const row of this.state.rows) {
            this.state.selected[row.id] = next;
        }
    }

    /** Đóng popup chi tiết dự án (bấm nền mờ, nút X hoặc phím Esc). */
    closeProjectPopup() {
        this._guardPeopleDirty(() => {
            this.state.expandedId = false;
        });
    }

    setPopupTab(tab) {
        if (this.state.popupTab === tab) {
            return;
        }
        this._guardPeopleDirty(() => {
            this.state.popupTab = tab;
        });
    }

    /** Còn thay đổi chưa lưu ở tab Công việc cá nhân → hỏi trước khi rời. */
    _guardPeopleDirty(proceed) {
        const count = this.state.peopleDirty;
        if (!count) {
            proceed();
            return;
        }
        this.dialog.add(ConfirmationDialog, {
            title: "Chưa lưu thay đổi",
            body: `Có ${count} thay đổi chưa lưu ở tab Công việc cá nhân. Rời đi và bỏ các thay đổi này?`,
            confirmLabel: "Bỏ thay đổi",
            cancelLabel: "Quay lại",
            confirm: () => {
                this.state.peopleDirty = 0;
                proceed();
            },
            cancel: () => {},
        });
    }

    _onPopupKeydown(ev) {
        if (ev.key !== "Escape" || !this.state.expandedId) {
            return;
        }
        // Đang mở hộp thoại Odoo (xác nhận, thêm công việc...) thì để hộp thoại đó xử lý Esc.
        if (document.querySelector(".modal.show, .o_dialog")) {
            return;
        }
        this.closeProjectPopup();
    }

    async toggleRow(projectId) {
        if (this.state.expandedId === projectId) {
            this.closeProjectPopup();
            return;
        }
        this.state.expandedId = projectId;
        this.state.popupTab = "info";
        this.state.peopleDirty = 0;
        if (!this.state.details[projectId]) {
            await this.loadDetail(projectId);
        }
    }

    async loadDetail(projectId) {
        this.state.detailLoading = projectId;
        try {
            const detail = await this.orm.call(
                "project.project",
                "get_lug_project_list_detail",
                [projectId]
            );
            if (detail) {
                this.state.details[projectId] = detail;
            }
        } catch (error) {
            console.error(error);
        } finally {
            this.state.detailLoading = false;
        }
    }

    async setWorkflow(projectId, state) {
        try {
            await this.orm.call(
                "project.project",
                "lug_set_workflow_state",
                [[projectId], state],
                this.permKwargs
            );
            if (this.state.details[projectId]) {
                this.state.details[projectId].workflow_state = state;
            }
            const row = this.state.rows.find((item) => item.id === projectId);
            if (row) {
                row.status = state;
                row.status_label =
                    WORKFLOW_OPTIONS.find((opt) => opt.key === state)?.label || state;
                this.decorateRow(row);
            }
            await this.reloadListSilently();
            await this.refreshDetailSilently(projectId);
        } catch (error) {
            console.error(error);
        }
    }

    async togglePriority(projectId, ev) {
        ev.stopPropagation();
        try {
            const urgent = await this.orm.call(
                "project.project",
                "lug_toggle_priority",
                [[projectId]],
                this.permKwargs
            );
            const row = this.state.rows.find((item) => item.id === projectId);
            if (row) {
                row.urgent = Boolean(urgent);
            }
        } catch (error) {
            console.error(error);
            this.notification.add("Không đổi được độ ưu tiên.", { type: "danger" });
        }
    }

    async onNew() {
        if (this.props.onNew) {
            this.props.onNew();
            return;
        }
        await this.action.doAction({
            type: "ir.actions.act_window",
            name: "Thêm dự án",
            res_model: "project.project",
            views: [[false, "form"]],
            target: "new",
            context: {
                form_view_ref: "lug_project.view_project_intake_form",
                default_allow_milestones: true,
            },
        }, {
            onClose: () => this.loadList(),
        });
    }

    async exportExcel() {
        this.state.exporting = true;
        try {
            const ids = this.selectedIds;
            const result = await this.orm.call(
                "project.project",
                "export_lug_project_list_xlsx",
                [],
                ids.length ? { ids, ...this.permKwargs } : { ...this.filterParams, ...this.permKwargs }
            );
            if (!result?.file_base64) {
                this.notification.add("Không có dữ liệu để xuất.", { type: "warning" });
                return;
            }
            this._downloadBase64Excel(result.file_base64, result.filename || "danh_sach_du_an.xlsx");
        } catch (error) {
            console.error(error);
            this.notification.add("Xuất Excel thất bại.", { type: "danger" });
        } finally {
            this.state.exporting = false;
        }
    }

    _downloadBase64Excel(b64, filename) {
        const binary = atob(String(b64).replace(/\s/g, ""));
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) {
            bytes[i] = binary.charCodeAt(i);
        }
        const blob = new Blob([bytes], {
            type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
    }

    async editProject(projectId) {
        const act = await this.orm.call(
            "project.project",
            "lug_action_open_form",
            [[projectId]],
            this.permKwargs
        );
        if (act) {
            await this.action.doAction(act, {
                onClose: async () => {
                    await this.loadList();
                    if (this.state.expandedId === projectId) {
                        delete this.state.details[projectId];
                        await this.loadDetail(projectId);
                    }
                },
            });
        }
    }

    async deleteProject(projectId, ev) {
        ev.stopPropagation();
        this.dialog.add(ConfirmationDialog, {
            title: "Xóa dự án",
            body: "Dự án sẽ được chuyển vào Thùng rác. Bạn có thể khôi phục trong 30 ngày.",
            confirmLabel: "Chuyển vào thùng rác",
            confirmClass: "btn-danger",
            confirm: async () => {
                try {
                    await this.orm.call(
                        "project.project",
                        "lug_action_delete",
                        [[projectId]],
                        this.permKwargs
                    );
                    delete this.state.selected[projectId];
                    if (this.state.expandedId === projectId) {
                        this.state.expandedId = false;
                    }
                    this.notification.add("Đã chuyển vào Thùng rác.", { type: "success" });
                    await this.loadList();
                } catch (error) {
                    console.error(error);
                    this.notification.add(
                        error?.data?.message || error?.message || "Không xóa được dự án.",
                        { type: "danger" }
                    );
                }
            },
        });
    }

    /** Thùng rác: đã chọn "tất cả dự án trong thùng rác" (mọi trang, theo bộ lọc). */
    get trashSelectCount() {
        return this.state.selectAllTrash ? this.state.total : this.selectedIds.length;
    }

    toggleTrashSelectAll(ev) {
        this.toggleSelectAll(ev);
        if (!this.allPageSelected) {
            this.state.selectAllTrash = false;
        }
    }

    toggleTrashRow(projectId, ev) {
        this.toggleSelect(projectId, ev);
        this.state.selectAllTrash = false;
    }

    selectAllTrash() {
        for (const row of this.state.rows) {
            this.state.selected[row.id] = true;
        }
        this.state.selectAllTrash = true;
    }

    clearTrashSelection() {
        this.state.selected = {};
        this.state.selectAllTrash = false;
    }

    purgeSelected() {
        const count = this.trashSelectCount;
        if (!count) {
            return;
        }
        const all = this.state.selectAllTrash;
        const ids = this.selectedIds;
        this.dialog.add(ConfirmationDialog, {
            title: "Xóa vĩnh viễn",
            body: `Xóa vĩnh viễn ${count} dự án khỏi Thùng rác? Dự án, giai đoạn, công việc và timesheet liên quan sẽ bị xóa hẳn, KHÔNG thể khôi phục.`,
            confirmLabel: `Xóa vĩnh viễn ${count} dự án`,
            confirmClass: "btn-danger",
            cancelLabel: "Hủy",
            cancel: () => {},
            confirm: async () => {
                try {
                    const done = all
                        ? await this.orm.call("project.project", "lug_purge_trash_filtered", [], {
                              ...this.filterParams,
                              ...this.permKwargs,
                          })
                        : await this.orm.call("project.project", "lug_action_purge", [ids], this.permKwargs);
                    this.clearTrashSelection();
                    this.state.expandedId = false;
                    this.state.offset = 0;
                    const doneCount = typeof done === "object" && done ? done.count : done;
                    const skipped = (typeof done === "object" && done && done.skipped) || [];
                    this.notification.add(`Đã xóa vĩnh viễn ${doneCount || 0} dự án.`, { type: "success" });
                    if (skipped.length) {
                        this.notification.add(
                            `Giữ lại ${skipped.length} dự án nội bộ (chứa chấm công ngày nghỉ / ngày lễ): ${skipped.join(", ")}.`,
                            { type: "warning", sticky: true }
                        );
                    }
                    const failed = (typeof done === "object" && done && done.failed) || [];
                    if (failed.length) {
                        this.notification.add(
                            `Không xóa được ${failed.length} dự án (đang liên kết dữ liệu khác): ${failed.join("; ")}`,
                            { type: "warning", sticky: true }
                        );
                    }
                    await this.loadList();
                } catch (error) {
                    console.error(error);
                    this.notification.add(
                        error?.data?.message || error?.message || "Không xóa được dự án.",
                        { type: "danger" }
                    );
                }
            },
        });
    }

    async restoreProject(projectId, ev) {
        ev.stopPropagation();
        try {
            await this.orm.call("project.project", "lug_action_restore", [[projectId]]);
            delete this.state.selected[projectId];
            if (this.state.expandedId === projectId) {
                this.state.expandedId = false;
            }
            this.notification.add("Đã khôi phục dự án.", { type: "success" });
            await this.loadList();
        } catch (error) {
            console.error(error);
            this.notification.add("Không khôi phục được dự án.", { type: "danger" });
        }
    }

    async addTask(projectId) {
        let detail = this.state.details[projectId];
        if (!detail) {
            await this.loadDetail(projectId);
            detail = this.state.details[projectId];
        }
        const stageId = detail?.stages?.[0]?.id;
        if (!stageId) {
            await this.editProject(projectId);
            return;
        }
        const act = await this.orm.call("project.stage.line", "action_add_task_popup", [[stageId]]);
        if (act) {
            await this.action.doAction(act, {
                onClose: async () => {
                    delete this.state.details[projectId];
                    await this.loadList();
                    if (this.state.expandedId === projectId) {
                        await this.loadDetail(projectId);
                    }
                },
            });
        }
    }

    openViolations(task) {
        return openTaskViolations(this, task);
    }

    violationTitle(task) {
        return violationTitleOf(task);
    }

    openTask(taskId) {
        if (!taskId) return;
        openLugTaskRow(this, taskId, async () => {
            const projectId = this.state.expandedId;
            if (projectId) {
                delete this.state.details[projectId];
                await this.loadList();
                await this.loadDetail(projectId);
            }
        });
    }

    viewGantt(projectId) {
        if (this.props.onGantt) {
            this.props.onGantt(projectId);
        }
    }

    async openPdf(projectId) {
        const act = await this.orm.call("project.project", "lug_action_open_pdf", [[projectId]]);
        if (act) {
            await this.action.doAction(act);
        }
    }

    /** Gom công việc theo nhóm (giai đoạn): các giai đoạn cùng tên liền nhau gộp thành 1 nhóm. */
    phaseGroups(detail, stateFilter = false) {
        const groups = [];
        // Tỷ trọng GĐ = số việc của GĐ / tổng việc dự án; % đạt = tổng % việc của GĐ / tổng việc dự án.
        let projectTotal = 0;
        for (const stage of (detail && detail.stages) || []) {
            projectTotal += (stage.tasks || []).length;
        }
        for (const stage of (detail && detail.stages) || []) {
            const label = stage.phase_label || "";
            let g = groups.length ? groups[groups.length - 1] : null;
            if (!g || g.label !== label) {
                g = { key: stage.id, label, tone: stage.phase_tone, tasks: [], done: 0, count: 0, pctSum: 0 };
                groups.push(g);
            }
            for (const task of stage.tasks || []) {
                g.count += 1;
                g.pctSum += Number(task.percent) || 0;
            }
            for (const task of stage.tasks || []) {
                if (stateFilter && !this.taskMatchesFilter(task, stateFilter)) {
                    continue;
                }
                g.tasks.push(task);
                if (task.state === "done") {
                    g.done += 1;
                }
            }
        }
        for (const g of groups) {
            const weight = projectTotal ? (g.count * 100) / projectTotal : 0;
            const reached = projectTotal ? g.pctSum / projectTotal : 0;
            g.weightLabel = this.formatPhasePct(weight);
            g.reachedLabel = this.formatPhasePct(reached);
            g.reachedFull = g.count > 0 && reached >= weight - 0.0001;
        }
        // Đang lọc: bỏ các nhóm không còn công việc nào khớp.
        return stateFilter ? groups.filter((g) => g.tasks.length) : groups;
    }

    formatPhasePct(value) {
        const rounded = Math.round((Number(value) || 0) * 10) / 10;
        const text = Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1).replace(".", ",");
        return `${text}%`;
    }

    taskStateCount(detail, stateKey) {
        let count = 0;
        for (const stage of (detail && detail.stages) || []) {
            for (const task of stage.tasks || []) {
                if (this.taskMatchesFilter(task, stateKey)) {
                    count += 1;
                }
            }
        }
        return count;
    }

    /** Mặc định thu gọn mọi hạng mục; chỉ mở khi người dùng bấm. */
    isPhaseCollapsed(projectId, phaseKey) {
        return !this.state.phaseOpen[`${projectId}:${phaseKey}`];
    }

    togglePhase(projectId, phaseKey) {
        const key = `${projectId}:${phaseKey}`;
        this.state.phaseOpen[key] = !this.state.phaseOpen[key];
    }

    /** Công việc khớp nút lọc: "late" = chưa xong và quá deadline; còn lại so theo trạng thái. */
    taskMatchesFilter(task, key) {
        if (key === "late") {
            return task.state !== "done" && task.timeleft?.state === "late";
        }
        return (task.state || "draft") === key;
    }

    toggleTaskFilter(projectId, stateKey) {
        const next = this.state.taskFilter[projectId] === stateKey ? false : stateKey;
        this.state.taskFilter[projectId] = next;
        // Lọc Trễ hạn: mở sẵn mọi hạng mục để thấy ngay toàn bộ công việc trễ.
        if (next === "late") {
            for (const g of this.phaseGroups(this.state.details[projectId], "late")) {
                this.state.phaseOpen[`${projectId}:${g.key}`] = true;
            }
        }
    }

    async toggleTaskDone(projectId, taskId, isDone) {
        if (!this.canWrite) {
            return;
        }
        const detail = this.state.details[projectId];
        let targetTask = null;
        if (detail?.stages) {
            for (const stage of detail.stages) {
                const found = stage.tasks?.find((t) => t.id === taskId);
                if (found) {
                    targetTask = found;
                    break;
                }
            }
        }
        const prev = targetTask
            ? {
                  state: targetTask.state,
                  state_label: targetTask.state_label,
                  timeleft: targetTask.timeleft,
              }
            : null;

        if (targetTask) {
            targetTask.state = isDone ? "done" : "draft";
            targetTask.state_label = isDone ? "Hoàn thành" : "Chưa bắt đầu";
            targetTask.percent = isDone ? 100 : 0;
            if (isDone) {
                targetTask.timeleft = { state: "done", label: "Hoàn thành", short: "Xong" };
            }
            let doneCount = 0;
            let totalCount = 0;
            for (const stage of detail.stages || []) {
                for (const t of stage.tasks || []) {
                    totalCount++;
                    if (t.state === "done") {
                        doneCount++;
                    }
                }
            }
            detail.progress_done = doneCount;
            detail.progress_total = totalCount;
            // % tiến độ dự án = trung bình % hoàn thành các việc con → lấy số từ server ngay sau đây.
        }

        try {
            const res = await this.orm.call(
                "project.stage.task",
                "lug_toggle_done",
                [[taskId], isDone],
                this.permKwargs
            );
            if (res && targetTask) {
                targetTask.state = res.state;
                targetTask.state_label = res.state_label;
                targetTask.timeleft = res.timeleft;
                if (detail) {
                    detail.progress_done = res.progress_done;
                    detail.progress_total = res.progress_total;
                    detail.progress_pct = res.progress_pct;
                }
                const row = this.state.rows.find((item) => item.id === projectId);
                if (row) {
                    row.progress_pct = res.progress_pct;
                    this.decorateRow(row);
                }
            }
            await this.reloadListSilently();
            await this.refreshDetailSilently(projectId);
        } catch (error) {
            console.error(error);
            if (targetTask && prev) {
                targetTask.state = prev.state;
                targetTask.state_label = prev.state_label;
                targetTask.timeleft = prev.timeleft;
            }
            this.notification.add(
                error?.data?.message || error?.message || "Không cập nhật được trạng thái công việc.",
                { type: "danger" }
            );
            await this.refreshDetailSilently(projectId);
        }
    }

    async reloadListSilently() {
        try {
            const data = await this.orm.call("project.project", "get_lug_project_list_data", [], {
                ...this.filterParams,
                ...this.permKwargs,
                offset: this.state.offset,
                limit: PAGE_SIZE,
            });
            this.state.total = data.total || 0;
            this.state.rows = (data.rows || []).map((row) => this.decorateRow(row));
        } catch (error) {
            console.error(error);
        }
    }

    async refreshDetailSilently(projectId) {
        try {
            const detail = await this.orm.call(
                "project.project",
                "get_lug_project_list_detail",
                [projectId]
            );
            if (detail) {
                this.state.details[projectId] = detail;
                const row = this.state.rows.find((item) => item.id === projectId);
                if (row) {
                    row.progress_pct = detail.progress_pct;
                    this.decorateRow(row);
                }
            }
        } catch (e) {
            console.error(e);
        }
    }
}
