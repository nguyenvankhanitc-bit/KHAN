/** @odoo-module **/
// Danh sách Cấu hình (Giai đoạn / Công việc dự án / Loại dự án): mở ngoài trang Dự án
// (đường dẫn cũ /action-xxx, menu Cấu hình) thì tự chuyển vào trang Dự án để giữ thanh sidebar.

import { onMounted, onWillStart, reactive, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { listView } from "@web/views/list/list_view";
import { ListController } from "@web/views/list/list_controller";
import { ListRenderer } from "@web/views/list/list_renderer";
import { LugCfgImportDialog, lugDownloadXlsx } from "../cfg_io/lug_cfg_io_dialog";
import { patch } from "@web/core/utils/patch";
import { DynamicRecordList } from "@web/model/relational_model/dynamic_record_list";

// Công việc dự án Event: kéo thả xong → server đánh lại STT + chuyển việc trong dự án đang chạy → tải lại danh sách.
patch(DynamicRecordList.prototype, {
    async resequence() {
        const res = await super.resequence(...arguments);
        if (this.resModel === "lug.project.work.item") {
            await this.model.load();
            if (this.model.notification) {
                this.model.notification.add("Đã đánh lại STT và cập nhật các dự án đang chạy.", { type: "success" });
            }
        }
        return res;
    },
});

// Danh mục có Nhập / Xuất Excel
const IO_MODELS = ["lug.project.work.item", "lug.intem.work.item"];

const SHELL_CODE = {
    "lug.project.work.item": "cfg_work_item",
    "lug.intem.work.item": "cfg_intem",
    "lug.project.phase": "cfg_phase",
    "lug.project.type": "types",
};

// Công việc dự án Event: hạng mục (STT La Mã) dạng dropdown — mặc định thu gọn, bấm ô STT để mở / thu.
const WI_MODEL = "lug.project.work.item";
const lugWiFold = reactive({ open: {} });

export class LugCfgListRenderer extends ListRenderer {
    setup() {
        super.setup();
        this.lugFold = useState(lugWiFold);
    }

    get lugFoldOn() {
        return this.props.list.resModel === WI_MODEL;
    }

    lugSectionOf(record) {
        let section = false;
        for (const rec of this.props.list.records) {
            if (rec === record) {
                return section;
            }
            if (rec.data.is_section) {
                section = rec.resId;
            }
        }
        return false;
    }

    getRowClass(record) {
        let cls = super.getRowClass(record);
        if (!this.lugFoldOn) {
            return cls;
        }
        if (record.data.is_section) {
            cls += " o_lug_wi_sec " + (this.lugFold.open[record.resId] ? "is-open" : "is-closed");
        } else if (record.resId && !record.isInEdition) {
            const section = this.lugSectionOf(record);
            if (section && !this.lugFold.open[section]) {
                cls += " o_lug_wi_hidden";
            }
        }
        return cls;
    }

    async onCellClicked(record, column, ev, newWindow) {
        if (this.lugFoldOn && record.data.is_section && record.resId && column.name === "stt") {
            this.lugFold.open[record.resId] = !this.lugFold.open[record.resId];
            return;
        }
        return super.onCellClicked(record, column, ev, newWindow);
    }
}

export class LugCfgListController extends ListController {
    static template = "lug_project.LugCfgListView";

    setup() {
        super.setup();
        const actionService = useService("action");
        this.lugOrm = useService("orm");
        this.lugDialog = useService("dialog");
        this.lugNotify = useService("notification");
        this.lugIo = useState({ enabled: false });
        if (IO_MODELS.includes(this.props.resModel)) {
            onWillStart(async () => {
                try {
                    Object.assign(
                        this.lugIo,
                        await this.lugOrm.call("lug.project.cfg.io", "get_io_rights", [this.props.resModel])
                    );
                } catch {
                    this.lugIo.enabled = false;
                }
            });
        }
        if (this.props.resModel === WI_MODEL) {
            // Mở trang → các hạng mục thu gọn
            for (const key of Object.keys(lugWiFold.open)) {
                delete lugWiFold.open[key];
            }
        }
        const code = SHELL_CODE[this.props.resModel];
        const inShell = Boolean(this.props.context && this.props.context.lug_in_shell);
        if (code && !inShell && !this.env.inDialog) {
            onMounted(() => {
                actionService.doAction("lug_project.action_lug_project_shell", {
                    clearBreadcrumbs: true,
                    additionalContext: { lug_shell_active: code },
                });
            });
        }
    }
}

LugCfgListController.prototype.onLugFoldAll = function (open) {
    for (const rec of this.model.root.records) {
        if (rec.data.is_section && rec.resId) {
            lugWiFold.open[rec.resId] = open;
        }
    }
};

LugCfgListController.prototype.onLugExport = async function (template) {
    const res = await this.lugOrm.call("lug.project.cfg.io", "export_cfg_xlsx", [this.props.resModel, Boolean(template)]);
    lugDownloadXlsx(res);
};

LugCfgListController.prototype.onLugImport = function () {
    this.lugDialog.add(LugCfgImportDialog, {
        resModel: this.props.resModel,
        title: this.lugIo.title || "",
        rights: { ...this.lugIo },
        onDone: async () => {
            await this.model.load();
            this.lugNotify.add("Đã nhập dữ liệu từ file Excel.", { type: "success" });
        },
    });
};

registry.category("views").add("lug_cfg_list", {
    ...listView,
    Controller: LugCfgListController,
    Renderer: LugCfgListRenderer,
});
