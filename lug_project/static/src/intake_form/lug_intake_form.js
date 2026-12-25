/** @odoo-module **/

import { registry } from "@web/core/registry";
import { formView } from "@web/views/form/form_view";
import { FormController } from "@web/views/form/form_controller";

/**
 * Form "Thêm dự án": dự án MỚI chỉ được tạo khi bấm nút "Lưu".
 *
 * Mặc định Odoo tự lưu bản ghi khi rời màn hình, bấm X, đổi tab trình duyệt
 * hoặc đóng trang → sinh ra các dự án rỗng "Dự án mới" ngoài ý muốn.
 * Với dự án đã có (đang sửa) vẫn giữ cách tự lưu của Odoo.
 */
export class LugIntakeFormController extends FormController {
    get _lugIsNew() {
        return Boolean(this.model.root && this.model.root.isNew);
    }

    async beforeLeave(options) {
        if (this._lugIsNew) {
            return;
        }
        return super.beforeLeave(options);
    }

    async beforeUnload(ev) {
        if (this._lugIsNew) {
            return;
        }
        return super.beforeUnload(ev);
    }

    beforeVisibilityChange() {
        if (this._lugIsNew) {
            return;
        }
        return super.beforeVisibilityChange();
    }
}

registry.category("views").add("lug_intake_form", {
    ...formView,
    Controller: LugIntakeFormController,
});
