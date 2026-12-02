# -*- coding: utf-8 -*-
{
    "name": "Check Camera",
    "version": "19.0.1.54.0",
    "category": "Operations",
    "summary": "Checklist công việc xem camera hằng ngày",
    "description": """
Check Camera
============
Checklist công việc xem camera hằng ngày của nhân viên giám sát cửa hàng.
Nằm trong app Quản lý dịch vụ.

* Phiếu check theo ngày và nhân viên camera
* Lịch đầu việc theo từng cửa hàng
* Check trực tiếp nhân sự: điểm danh và 6 tiêu chí vi phạm
* Gửi email biên bản và in PDF
* Tổng hợp vi phạm theo cửa hàng
* Lịch check No sale / Chi tiết theo miền, nhân viên báo cáo, admin duyệt hoặc trả lại
    """,
    "author": "Custom",
    "license": "LGPL-3",
    "depends": [
        "base",
        "mail",
        "hr",
        "lug_phan_he",
        "daily_work_task",
    ],
    "data": [
        "security/camera_security.xml",
        "security/ir.model.access.csv",
        "data/camera_task_cell_option_data.xml",
        "data/camera_task_template_data.xml",
        "data/camera_criterion_data.xml",
        "data/camera_section_criterion_data.xml",
        "data/camera_store_data.xml",
        "data/camera_store_roster.xml",
        "data/mail_template_data.xml",
        "data/ir_cron_data.xml",
        "data/camera_migration_data.xml",
        "data/camera_task_backfill.xml",
        "report/camera_violation_report.xml",
        "views/camera_store_views.xml",
        "views/camera_task_template_views.xml",
        "views/camera_criterion_views.xml",
        "views/camera_daily_check_views.xml",
        "views/camera_staff_line_views.xml",
        "views/camera_schedule_wizard_views.xml",
        "views/camera_check_schedule_views.xml",
        "views/camera_menus.xml",
        "views/phan_he_service_perm_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "camera_checklist/static/src/sheet/camera_sheet.scss",
            "camera_checklist/static/src/sheet/camera_sheet.xml",
            "camera_checklist/static/src/sheet/camera_sheet.js",
            "camera_checklist/static/src/schedule_grid/camera_schedule_grid.scss",
            "camera_checklist/static/src/schedule_grid/camera_schedule_grid.xml",
            "camera_checklist/static/src/schedule_grid/camera_schedule_grid.js",
            "camera_checklist/static/src/report/camera_no_sale_report.scss",
            "camera_checklist/static/src/report/camera_no_sale_report.xml",
            "camera_checklist/static/src/report/camera_no_sale_report.js",
            "camera_checklist/static/src/perm/camera_perm_admin.xml",
            "camera_checklist/static/src/perm/camera_perm_admin.js",
            "camera_checklist/static/src/shell/camera_shell.scss",
            "camera_checklist/static/src/shell/camera_shell.xml",
            "camera_checklist/static/src/shell/camera_shell.js",
            "camera_checklist/static/src/store_list/camera_store_list_view.xml",
            "camera_checklist/static/src/store_list/camera_store_list_view.js",
            "camera_checklist/static/src/schedule_list/camera_schedule_list.scss",
            "camera_checklist/static/src/schedule_list/camera_task_discuss.xml",
            "camera_checklist/static/src/schedule_list/camera_schedule_list_view.xml",
            "camera_checklist/static/src/schedule_list/camera_schedule_list_view.js",
            "camera_checklist/static/src/schedule_list/camera_task_discuss.js",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
