# -*- coding: utf-8 -*-
{
    "name": "Ngày nghỉ - giao diện menu trái",
    "version": "19.0.1.110.0",
    "category": "Human Resources/Time Off",
    "summary": "App Ngày nghỉ dùng khung menu trái giống Checklist Audit",
    "description": """
Ngày nghỉ (kế thừa hr_holidays)
===============================
- Mở app Ngày nghỉ bằng khung menu trái dùng chung với Checklist Audit (PhanHeInternetShell).
- Menu trái lấy theo menu gốc của Ngày nghỉ (đúng phân quyền từng người dùng).
- Các màn hình gốc (lịch, danh sách, form...) được nhúng ngay trong khung bên phải.
- Phân quyền theo hạng mục (lug.leave.perm.rule): ẩn/hiện mục + nút, không đổi quyền dữ liệu / quy trình duyệt.
    """,
    "author": "LUG",
    "license": "LGPL-3",
    "depends": [
        "hr_holidays",
        # Khung thanh bên dùng chung (giống Checklist Audit)
        "lug_phan_he",
        # Form đơn nghỉ phép bố cục mới dùng lại phần bàn giao / nhật ký duyệt có sẵn
        "time_off_work_handover",
        "hr_leave_type_mien",
    ],
    "data": [
        "security/lug_leave_perm_security.xml",
        "security/ir.model.access.csv",
        "views/time_off_shell_views.xml",
        "views/hr_leave_report_month_views.xml",
        "views/hr_leave_form_layout_views.xml",
        "views/hr_leave_kanban_mobile_views.xml",
        "views/hr_leave_handover_menu_views.xml",
        "views/hr_leave_hide_group_btn_views.xml",
        "data/lug_leave_perm_data.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "lug_time_off/static/src/shell/time_off_shell.scss",
            "lug_time_off/static/src/shell/time_off_shell.xml",
            "lug_time_off/static/src/dialog/lug_form_dialog_buttons.xml",
            "lug_time_off/static/src/shell/time_off_shell.js",
            "lug_time_off/static/src/calendar/lug_calendar.scss",
            "lug_time_off/static/src/calendar/lug_calendar_dashboard.xml",
            "lug_time_off/static/src/calendar/lug_calendar_dashboard.js",
        ],
    },
    "installable": True,
    "application": False,
}
