/** @odoo-module **/
// Hộp thoại Nhập Excel cho Cấu hình → Công việc dự án Event / Công việc in tem.
// Bước 1: chọn file + cách nhập → Kiểm tra file. Bước 2: xem trước từng dòng → Nhập. Bước 3: kết quả.

import { Component, useRef, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";

export function lugDownloadXlsx(res) {
    if (!res || !res.file_base64) {
        return;
    }
    const link = document.createElement("a");
    link.href = `data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,${res.file_base64}`;
    link.download = res.filename || "du_lieu.xlsx";
    document.body.appendChild(link);
    link.click();
    link.remove();
}

const ACTION_LABELS = {
    create: "Thêm mới",
    update: "Cập nhật",
    same: "Không đổi",
    skip: "Bỏ qua (đã có)",
    error: "Lỗi",
};

export class LugCfgImportDialog extends Component {
    static template = "lug_project.LugCfgImportDialog";
    static components = { Dialog };
    static props = {
        resModel: String,
        title: String,
        rights: Object,
        onDone: Function,
        close: Function,
    };

    setup() {
        this.orm = useService("orm");
        this.fileInput = useRef("file");
        this.state = useState({
            step: "pick",
            fileName: "",
            fileData: "",
            mode: "upsert",
            busy: false,
            error: "",
            preview: null,
            filter: "all",
            result: null,
            drag: false,
        });
    }

    get modes() {
        const r = this.props.rights;
        return [
            {
                key: "upsert",
                label: "Thêm mới & cập nhật",
                desc: "Dòng đã có (khớp Mã ID, hoặc STT + Tiêu đề) được cập nhật; dòng chưa có được thêm mới. Không xoá dòng nào.",
                disabled: !(r.create || r.write),
            },
            {
                key: "create",
                label: "Chỉ thêm mới",
                desc: "Chỉ thêm các dòng chưa có. Dòng đã có trong danh sách được giữ nguyên.",
                disabled: !r.create,
            },
            {
                key: "replace",
                label: "Thay thế toàn bộ danh sách",
                desc: "Như «Thêm mới & cập nhật», và các dòng KHÔNG có trong file sẽ được lưu trữ (khôi phục được).",
                disabled: !r.unlink,
                warn: true,
            },
        ];
    }

    get actionLabels() {
        return ACTION_LABELS;
    }

    get rows() {
        const p = this.state.preview;
        if (!p) {
            return [];
        }
        const f = this.state.filter;
        return f === "all" ? p.rows : p.rows.filter((r) => r.action === f);
    }

    get chips() {
        const s = (this.state.preview && this.state.preview.summary) || {};
        return [
            { key: "all", label: "Tất cả", count: s.total || 0 },
            { key: "create", label: "Thêm mới", count: s.create || 0 },
            { key: "update", label: "Cập nhật", count: s.update || 0 },
            { key: "same", label: "Không đổi", count: s.same || 0 },
            { key: "skip", label: "Bỏ qua", count: s.skip || 0 },
            { key: "error", label: "Lỗi", count: s.error || 0 },
        ].filter((c) => c.key === "all" || c.count);
    }

    get applyCount() {
        const s = (this.state.preview && this.state.preview.summary) || {};
        return (s.create || 0) + (s.update || 0) + (s.archive || 0);
    }

    get canApply() {
        const p = this.state.preview;
        return Boolean(p && !p.missing_rights.length && this.applyCount && !this.state.busy);
    }

    pickFile() {
        this.fileInput.el && this.fileInput.el.click();
    }

    onFileChange(ev) {
        const file = ev.target.files && ev.target.files[0];
        this._loadFile(file);
        ev.target.value = "";
    }

    onDrop(ev) {
        ev.preventDefault();
        this.state.drag = false;
        const file = ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0];
        this._loadFile(file);
    }

    onDragOver(ev) {
        ev.preventDefault();
        this.state.drag = true;
    }

    _loadFile(file) {
        if (!file) {
            return;
        }
        if (!/\.xlsx$/i.test(file.name)) {
            this.state.error = "Chỉ nhận file Excel .xlsx.";
            return;
        }
        if (file.size > 10 * 1024 * 1024) {
            this.state.error = "File quá lớn (tối đa 10 MB).";
            return;
        }
        const reader = new FileReader();
        reader.onload = () => {
            this.state.fileName = file.name;
            this.state.fileData = String(reader.result || "").split(",").pop();
            this.state.error = "";
        };
        reader.onerror = () => {
            this.state.error = "Không đọc được file.";
        };
        reader.readAsDataURL(file);
    }

    setMode(key) {
        const m = this.modes.find((x) => x.key === key);
        if (m && !m.disabled) {
            this.state.mode = key;
        }
    }

    async downloadTemplate() {
        const res = await this.orm.call("lug.project.cfg.io", "export_cfg_xlsx", [this.props.resModel, true]);
        lugDownloadXlsx(res);
    }

    async check() {
        if (!this.state.fileData || this.state.busy) {
            return;
        }
        this.state.busy = true;
        this.state.error = "";
        try {
            this.state.preview = await this.orm.call("lug.project.cfg.io", "preview_cfg_import", [
                this.props.resModel,
                this.state.fileData,
                this.state.mode,
            ]);
            this.state.filter = this.state.preview.summary.error ? "error" : "all";
            this.state.step = "preview";
        } catch (e) {
            this.state.error = (e && e.data && e.data.message) || (e && e.message) || "Không kiểm tra được file.";
        } finally {
            this.state.busy = false;
        }
    }

    back() {
        this.state.step = "pick";
        this.state.preview = null;
    }

    async apply() {
        if (!this.canApply) {
            return;
        }
        this.state.busy = true;
        this.state.error = "";
        try {
            this.state.result = await this.orm.call("lug.project.cfg.io", "apply_cfg_import", [
                this.props.resModel,
                this.state.fileData,
                this.state.mode,
            ]);
            this.state.step = "done";
            await this.props.onDone();
        } catch (e) {
            this.state.error = (e && e.data && e.data.message) || (e && e.message) || "Nhập dữ liệu không thành công.";
        } finally {
            this.state.busy = false;
        }
    }
}
