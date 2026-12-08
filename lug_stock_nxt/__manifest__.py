# -*- coding: utf-8 -*-
{
    "name": "Quản lý Xuất Nhập Tồn (NXT)",
    "version": "19.0.1.4.0",
    "category": "Inventory/Inventory",
    "summary": "Kế thừa Tồn kho (stock): Dashboard Tổng quan, Báo cáo 7 tab NXT, Xuất/Nhập Excel NXT theo cột đa kho",
    "description": """
Quản lý Xuất Nhập Tồn (kế thừa module stock)
=============================================
- Dashboard Tổng quan (OWL): KPI tồn kho, doanh thu, lãi gộp, biểu đồ 6 tháng / 30 ngày, cơ cấu kho & nhóm hàng, cảnh báo tồn kho & phiếu gần đây.
- Hệ thống Báo cáo 7+1 tab:
  1. Nhập - Xuất - Tồn (kèm biểu đồ theo tháng & xuất Excel)
  2. Thẻ kho (chi tiết lịch sử nhập xuất tồn luỹ kế)
  3. Doanh thu & Lãi gộp (giá vốn bình quân gia quyền)
  4. Theo khách hàng
  5. Theo nhà cung cấp
  6. Định mức tháng (tồn tối thiểu / tối đa & đề xuất nhập)
  7. Hàng tồn lâu (phân tích tuổi tồn kho)
  8. Tổng hợp NXT theo cột (ma trận đa kho theo miền & xuất Excel theo mẫu)
- Wizard Import danh mục Kho & Vật tư từ file Excel mẫu "Tổng hợp nhập xuất tồn theo cột".
    """,
    "author": "LUG",
    "license": "LGPL-3",
    "depends": [
        "stock",
        # Khung thanh bên dùng chung (giống Checklist Audit)
        "lug_phan_he",
    ],
    "data": [
        "security/ir.model.access.csv",
        "views/stock_nxt_wizards.xml",
        "views/stock_nxt_region_views.xml",
        "views/stock_warehouse_views.xml",
        "views/product_quant_views.xml",
        "views/stock_picking_views.xml",
        "report/stock_nxt_issue_report.xml",
        "views/stock_nxt_menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "lug_stock_nxt/static/src/app/nxt_app.scss",
            "lug_stock_nxt/static/src/app/nxt_app.xml",
            "lug_stock_nxt/static/src/app/nxt_app.js",
            "lug_stock_nxt/static/src/shell/nxt_shell.scss",
            "lug_stock_nxt/static/src/shell/nxt_shell.xml",
            "lug_stock_nxt/static/src/shell/nxt_shell.js",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
