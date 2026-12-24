/** @odoo-module **/

import { TimeOffDashboard } from "@hr_holidays/dashboard/time_off_dashboard";
import { CalendarModel } from "@web/views/calendar/calendar_model";
import { patch } from "@web/core/utils/patch";

// Năm hiện tại cho dòng phụ "Tính trong năm ..." (thẻ Số phép đã sử dụng)
patch(TimeOffDashboard.prototype, {
    get lugYear() {
        return new Date().getFullYear();
    },
});

// Lịch nghỉ phép trong khung Ngày nghỉ: luôn mở ở chế độ Tháng hiện tại cho mọi user
patch(CalendarModel.prototype, {
    getLocalStorageScale() {
        if (this.meta?.context?.lug_force_month || this.env?.searchModel?.context?.lug_force_month) {
            return "month";
        }
        return super.getLocalStorageScale(...arguments);
    },
});
