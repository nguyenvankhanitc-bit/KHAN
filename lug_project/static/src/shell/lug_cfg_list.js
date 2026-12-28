/** @odoo-module **/
// Danh sách Cấu hình (Giai đoạn / Công việc dự án / Loại dự án): mở ngoài trang Dự án
// (đường dẫn cũ /action-xxx, menu Cấu hình) thì tự chuyển vào trang Dự án để giữ thanh sidebar.

import { onMounted, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { listView } from "@web/views/list/list_view";
import { ListController } from "@web/views/list/list_controller";
import { LugCfgImportDialog, lugDownloadXlsx } from "../cfg_io/lug_cfg_io_dialog";

// Danh mục có Nhập / Xuất Excel
const IO_MODELS = ["lug.project.work.item", "lug.intem.work.item"];

const SHELL_CODE = {
    "lug.project.work.item": "cfg_work_item",
    "lug.intem.work.item": "cfg_intem",
    "lug.project.phase": "cfg_phase",
    "lug.project.type": "types",
};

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
});
