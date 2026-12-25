/** @odoo-module **/

import { Component } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

/**
 * Nút X đỏ ở góc phải màn chi tiết dự án: thoát về màn trước (Tổng quan / Danh sách...).
 * Không hiện khi form mở trong popup (popup đã có nút đóng riêng).
 */
export class LugFormClose extends Component {
    static template = "lug_project.LugFormClose";
    static props = { ...standardWidgetProps };

    setup() {
        this.action = useService("action");
    }

    get inDialog() {
        return Boolean(this.env.inDialog);
    }

    async close() {
        try {
            await this.action.restore();
        } catch {
            // Không có màn trước (mở thẳng bằng link): về màn chính của ứng dụng Dự án.
            await this.action.doAction("lug_project.action_lug_project_shell", { clearBreadcrumbs: true });
        }
    }
}

registry.category("view_widgets").add("lug_form_close", { component: LugFormClose });
