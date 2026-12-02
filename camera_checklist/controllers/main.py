# -*- coding: utf-8 -*-
import io

import xlsxwriter

from odoo import http
from odoo.http import request


class CameraReportController(http.Controller):
    @http.route("/camera_checklist/no_sale_report/xlsx", type="http", auth="user")
    def no_sale_report_xlsx(self, year=None, month=None, region=None, **kw):
        """Kết xuất Báo cáo No Sale ra file Excel."""
        import datetime

        today = datetime.date.today()
        year = int(year or today.year)
        month = int(month or today.month)
        region = region or False
        data = request.env["camera.check.schedule"].get_no_sale_report(year, month, region)
        region_label = dict((r["value"], r["label"]) for r in data["regions"]).get(region, "Tất cả")

        output = io.BytesIO()
        wb = xlsxwriter.Workbook(output, {"in_memory": True})
        ws = wb.add_worksheet("Báo cáo No Sale")
        title = wb.add_format({"bold": True, "font_size": 16, "align": "center", "valign": "vcenter"})
        sub = wb.add_format({"italic": True, "align": "center"})
        head = wb.add_format({"bold": True, "border": 1, "bg_color": "#EEF2F7", "align": "center", "valign": "vcenter"})
        cell = wb.add_format({"border": 1})
        center = wb.add_format({"border": 1, "align": "center"})
        num = wb.add_format({"border": 1, "num_format": "#,##0"})
        total_txt = wb.add_format({"bold": True, "border": 1, "bg_color": "#E2E8F0", "align": "center"})
        total_num = wb.add_format({"bold": True, "border": 1, "bg_color": "#E2E8F0", "num_format": "#,##0"})

        ws.merge_range(0, 0, 0, 5, "BÁO CÁO NO SALE", title)
        ws.merge_range(1, 0, 1, 5, "Tháng %02d/%d - %s" % (month, year, region_label), sub)
        ws.set_row(0, 26)
        headers = ["STT", "Miền", "Cửa hàng", "Tổng No Sale", "Tổng lượng khách", "Số biên bản"]
        for col, text in enumerate(headers):
            ws.write(3, col, text, head)
        row = 4
        for line in data["rows"]:
            ws.write(row, 0, line["stt"], center)
            ws.write(row, 1, line["region"], cell)
            ws.write(row, 2, line["store"], cell)
            ws.write(row, 3, line["no_sale"], num)
            ws.write(row, 4, line["customers"], num)
            ws.write(row, 5, line["reports"], num)
            row += 1
        ws.merge_range(row, 0, row, 2, "TỔNG CỘNG", total_txt)
        ws.write(row, 3, data["total_no_sale"], total_num)
        ws.write(row, 4, data["total_customers"], total_num)
        ws.write(row, 5, data["total_reports"], total_num)
        ws.set_column(0, 0, 8)
        ws.set_column(1, 1, 16)
        ws.set_column(2, 2, 24)
        ws.set_column(3, 5, 20)
        wb.close()

        filename = "bao_cao_no_sale_%02d_%d.xlsx" % (month, year)
        return request.make_response(
            output.getvalue(),
            headers=[
                ("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                ("Content-Disposition", "attachment; filename=%s" % filename),
            ],
        )
