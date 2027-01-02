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

    /** Dự án mới: các ô bắt buộc (view: required="not id") + Diện tích phải lớn hơn 0. */
    async _lugCheckNew() {
        const record = this.model.root;
        if (!this._lugIsNew) {
            return true;
        }
        // Odoo tô đỏ + báo danh sách các ô bắt buộc còn trống.
        if (!(await record.checkValidity({ displayNotification: true }))) {
            return false;
        }
        if (!(Number(record.data.lug_area) > 0)) {
            await record.setInvalidField("lug_area");
            this.env.services.notification.add("Nhập Diện tích (lớn hơn 0) trước khi Lưu.", {
                title: "Chưa nhập đủ thông tin",
                type: "danger",
            });
            return false;
        }
        return true;
    }

    async beforeExecuteActionButton(clickParams) {
        if (clickParams.special === "save" && !(await this._lugCheckNew())) {
            return false;
        }
        return super.beforeExecuteActionButton(clickParams);
    }

    async saveButtonClicked(params = {}) {
        if (!(await this._lugCheckNew())) {
            return false;
        }
        return super.saveButtonClicked(params);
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
