# -*- coding: utf-8 -*-

from collections import defaultdict
from datetime import datetime, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext

from .lug_roman import lug_roman, lug_stage_label


_LUG_LOGO_URL = "/lug_project/static/src/img/lug_logo.png"

_WEEKDAYS_VI = (
    "Thứ Hai",
    "Thứ Ba",
    "Thứ Tư",
    "Thứ Năm",
    "Thứ Sáu",
    "Thứ Bảy",
    "Chủ Nhật",
)
_TASK_BAR_COLORS = (
    "#3b82f6",
    "#22c55e",
    "#f59e0b",
    "#ef4444",
    "#8b5cf6",
    "#06b6d4",
    "#ec4899",
    "#84cc16",
    "#f97316",
    "#14b8a6",
)
_DONE_STATUSES = ("done",)
_PROJECT_DOMAIN = [("is_template", "=", False)]


class ProjectProjectDashboard(models.Model):
    _inherit = "project.project"

    @api.model
    def _lug_base_domain(self):
        return list(_PROJECT_DOMAIN)

    @api.model
    def get_lug_shell_data(self, project_id=False, period="month", type_id=False):
        """Header + dashboard for the custom Project shell."""
        header = self._get_lug_shell_header()
        try:
            dashboard = self._get_lug_dashboard(
                project_id=project_id,
                period=period,
                type_id=type_id,
            )
        except Exception:
            self.env.cr.rollback()
            dashboard = self._empty_lug_dashboard()
        return {**header, "dashboard": dashboard}

    @api.model
    def _get_lug_shell_header(self):
        if "lug.app.center" in self.env:
            try:
                # Module Dự án luôn dùng logo LUG.vn (không theo logo công ty của App Center).
                return {**self.env["lug.app.center"].get_portal_data(), "company_logo_url": _LUG_LOGO_URL}
            except Exception:
                self.env.cr.rollback()
        user = self.env.user
        company = self.env.company
        partner = user.partner_id
        today = fields.Date.context_today(self)
        weekday = _WEEKDAYS_VI[today.weekday()]
        avatar_url = False
        if partner and partner.image_128:
            avatar_url = "/web/image/res.partner/%s/image_128" % partner.id
        return {
            "company_name": "CÔNG TY TNHH SÁNG TÂM",
            "company_address": ", ".join(
                part
                for part in [
                    company.street,
                    company.street2,
                    company.city,
                    company.state_id.name if company.state_id else False,
                ]
                if part
            )
            or "30-34 Đường 74, Phường Bình Phú, TP. Hồ Chí Minh",
            # Module Dự án luôn dùng logo LUG.vn (không theo logo công ty).
            "company_logo_url": _LUG_LOGO_URL,
            "user_name": user.name or "",
            "user_login": user.login or "",
            "user_role": (
                "Quản trị hệ thống"
                if user.has_group("base.group_system")
                else (
                    "Quản lý dự án"
                    if user.has_group("project.group_project_manager")
                    else "Người dùng"
                )
            ),
            "user_initial": (user.name or user.login or "U")[:1].upper(),
            "avatar_url": avatar_url,
            "greeting": {
                "headline": "Xin chào, %s!" % (user.name or "bạn"),
                "today_label_full": "%s, %s" % (weekday, today.strftime("%d/%m/%Y")),
                "primary_line": "Tổng quan tiến độ và hạn các dự án đang phụ trách.",
            },
        }

    @api.model
    def _empty_lug_dashboard(self):
        return {
            "kpis": [],
            "months": [],
            "upcoming": [],
            "personnel": [],
            "activities": [],
            "overdue_count": 0,
            "project_count": 0,
            "archived_count": 0,
            "featured_title": "Báo cáo KPI dự án",
            "status": [],
            "gantt": [],
            "gantt_axis": [],
            "gantt_today": 0,
            "gantt_cal": {"months": [], "days": [], "count": 0, "today": 0, "day_px": 22},
            "progress": [],
            "status_pie": [],
            "at_risk_tasks": [],
            "heatmap": {"months": [], "rows": []},
            "filter_projects": [],
            "filter_project_id": False,
            "staff_load": [],
            "cost_top": [],
            "perf": [],
            "project_types": [],
            "period": "month",
            "type_id": False,
        }

    @api.model
    def _get_lug_dashboard(self, project_id=False, period="month", type_id=False):
        today = fields.Date.context_today(self)
        Project = self.with_context(active_test=True)
        try:
            project_id = int(project_id) if project_id else False
        except (TypeError, ValueError):
            project_id = False
        requested_project_id = project_id
        try:
            type_id = int(type_id) if type_id else False
        except (TypeError, ValueError):
            type_id = False
        period = (period or "month").strip()
        # "m1".."m12" = Tháng 1..12 của năm hiện tại.
        if period not in ("month", "quarter", "year") + tuple("m%d" % m for m in range(1, 13)):
            period = "month"
        domain = self._lug_base_domain()
        if type_id:
            domain.append(("lug_type_id", "=", type_id))
        date_from, date_to = self._lug_list_date_bounds(period)
        if date_from and date_to:
            start_dt = datetime.combine(date_from, datetime.min.time())
            end_exclusive = datetime.combine(date_to + timedelta(days=1), datetime.min.time())
            domain += [
                "|",
                "|",
                "|",
                "&",
                ("create_date", ">=", start_dt),
                ("create_date", "<", end_exclusive),
                "&",
                ("date_start", ">=", date_from),
                ("date_start", "<=", date_to),
                "&",
                ("lug_deadline", ">=", date_from),
                ("lug_deadline", "<=", date_to),
                "&",
                ("date", ">=", date_from),
                ("date", "<=", date_to),
            ]
        all_projects = Project.search(domain)
        gantt_domain = self._lug_base_domain()
        if type_id:
            gantt_domain.append(("lug_type_id", "=", type_id))
        gantt_all = Project.search(gantt_domain, order="lug_stt, id")
        filter_projects = [
            {"id": rec.id, "name": rec._lug_project_title(), "code": rec.lug_code or ""}
            for rec in gantt_all[:500]
        ]
        if project_id:
            projects = all_projects.filtered(lambda rec: rec.id == project_id)
            if not projects:
                projects = all_projects
                project_id = False
        else:
            projects = all_projects
        chart_domain = list(domain)
        if project_id:
            chart_domain.append(("id", "=", project_id))
        prev_end = today.replace(day=1) - timedelta(days=1)
        prev_start = prev_end.replace(day=1)

        def _is_done(project):
            return project.lug_workflow_state in ("done", "closed") or project.last_update_status in _DONE_STATUSES

        def _deadline(project):
            return project.lug_deadline or project.date

        total = len(projects)
        done_recs = projects.filtered(_is_done)
        overdue_recs = projects.filtered(
            lambda p: (not _is_done(p)) and _deadline(p) and _deadline(p) < today
        )
        ongoing_recs = projects.filtered(
            lambda p: not _is_done(p) and (p.lug_workflow_state or "") != "cancel"
        )
        done = len(done_recs)
        overdue = len(overdue_recs)
        ongoing = len(ongoing_recs)

        prev_month_dt = datetime.combine(today.replace(day=1), datetime.min.time())
        prev_projects = Project.search(
            chart_domain + [("create_date", "<", prev_month_dt)]
        )
        prev_done = len(prev_projects.filtered(_is_done))
        prev_overdue = len(
            prev_projects.filtered(
                lambda p: (not _is_done(p))
                and _deadline(p)
                and _deadline(p) < prev_start
            )
        )
        prev_total = len(prev_projects)
        prev_ongoing = max(prev_total - prev_done, 0)

        def _pct(now, prev):
            if not prev:
                return 0
            return round((now - prev) * 100.0 / prev)

        upcoming = []
        for project in projects.sorted(key=lambda p: _deadline(p) or fields.Date.to_date("9999-12-31")):
            due = _deadline(project)
            if _is_done(project) or not due:
                continue
            upcoming.append(
                {
                    "id": project.id,
                    "name": project._lug_project_title(),
                    "code": project.lug_code or "",
                    "deadline": due.strftime("%d/%m/%Y"),
                    "overdue": due < today,
                    "status_label": "Quá hạn" if due < today else "Sắp tới hạn",
                }
            )
            if len(upcoming) >= 6:
                break

        months = []
        month_start = today.replace(day=1) - relativedelta(months=5)
        for index in range(6):
            start = month_start + relativedelta(months=index)
            end = start + relativedelta(months=1)
            start_dt = datetime.combine(start, datetime.min.time())
            end_dt = datetime.combine(end, datetime.min.time())
            created_count = Project.search_count(
                chart_domain
                + [
                    ("create_date", ">=", start_dt),
                    ("create_date", "<", end_dt),
                ]
            )
            month_done = Project.search_count(
                chart_domain
                + [
                    "&",
                    "&",
                    "|",
                    ("lug_workflow_state", "in", ("done", "closed")),
                    ("last_update_status", "=", "done"),
                    ("write_date", ">=", start_dt),
                    ("write_date", "<", end_dt),
                ]
            )
            month_overdue = len(
                projects.filtered(
                    lambda p: (not _is_done(p))
                    and _deadline(p)
                    and start <= _deadline(p) < end
                    and _deadline(p) < today
                )
            )
            months.append(
                {
                    "label": "T%s" % start.month,
                    "created": created_count,
                    "done": month_done,
                    "ongoing": max(created_count - month_done, 0),
                    "overdue": month_overdue,
                }
            )

        staff_map = defaultdict(int)
        staff_names = {}
        for project in projects:
            users = (project.lug_pic_ids | project.lug_assignee_ids) or project.user_id
            for user in users:
                if not user:
                    continue
                staff_map[user.id] += 1
                staff_names[user.id] = user.name or "Người dùng"
        staff_load = [
            {"id": uid, "name": staff_names[uid], "value": count}
            for uid, count in sorted(staff_map.items(), key=lambda item: -item[1])[:8]
        ]

        cost_rows = []
        for project in projects:
            stage_cost = sum(project.stage_line_ids.mapped("total_cost"))
            task_cost = sum(project.task_ids.mapped("lug_cost"))
            total_cost = stage_cost or task_cost
            if total_cost <= 0:
                continue
            cost_rows.append(
                {
                    "id": project.id,
                    "name": (project._lug_project_title() or project.lug_code or "Dự án")[:28],
                    "value": round(total_cost / 1000000.0, 1),
                }
            )
        cost_top = sorted(cost_rows, key=lambda row: -row["value"])[:6]

        risk_recs = projects.filtered(
            lambda p: (not _is_done(p))
            and _deadline(p)
            and today <= _deadline(p) <= (today + timedelta(days=7))
        )
        late_n = overdue
        risk_n = len(risk_recs)
        on_time_n = max(total - late_n - risk_n, 0)
        if total:
            perf = [
                {
                    "key": "on_time",
                    "label": "Đúng hạn (%s%%)" % int(round(100.0 * on_time_n / total)),
                    "count": on_time_n,
                    "color": "#10b981",
                },
                {
                    "key": "late",
                    "label": "Chậm tiến độ (%s%%)" % int(round(100.0 * late_n / total)),
                    "count": late_n,
                    "color": "#ef4444",
                },
                {
                    "key": "risk",
                    "label": "Có nguy cơ (%s%%)" % int(round(100.0 * risk_n / total)),
                    "count": risk_n,
                    "color": "#f59e0b",
                },
            ]
        else:
            perf = []

        personnel = []
        if "project.task" in self.env:
            task_domain = [
                ("has_template_ancestor", "=", False),
                ("has_project_template", "=", False),
                ("user_ids", "!=", False),
            ]
            if project_id:
                task_domain.append(("project_id", "=", project_id))
            tasks = self.env["project.task"].search(task_domain)
            grouped = defaultdict(set)
            for task in tasks:
                label = (
                    task.project_id.lug_type_id.name
                    or task.project_id.name
                    or "Chưa phân loại"
                )
                grouped[label].update(task.user_ids.ids)
            personnel = [
                {"label": name, "value": len(user_ids)}
                for name, user_ids in sorted(grouped.items(), key=lambda item: -len(item[1]))[:6]
            ]

        activities = []
        try:
            messages = self.env["mail.message"].search(
                [
                    ("model", "=", "project.project"),
                    ("message_type", "in", ["comment", "notification", "auto_comment"]),
                ],
                limit=8,
                order="id desc",
            )
            now = fields.Datetime.now()
            for msg in messages:
                project = Project.browse(msg.res_id)
                if not project.exists():
                    continue
                body = (html2plaintext(msg.body or "") or msg.subject or "Cập nhật dự án").strip()
                if len(body) > 90:
                    body = body[:87] + "…"
                delta = now - (msg.date or now)
                secs = max(int(delta.total_seconds()), 0)
                if secs < 60:
                    ago = "Vừa xong"
                elif secs < 3600:
                    ago = "%s phút trước" % (secs // 60)
                elif secs < 86400:
                    ago = "%s giờ trước" % (secs // 3600)
                else:
                    ago = "%s ngày trước" % max(secs // 86400, 1)
                author = msg.author_id
                activities.append(
                    {
                        "id": msg.id,
                        "author": author.name or msg.email_from or "Hệ thống",
                        "avatar": (
                            "/web/image/res.partner/%s/image_128" % author.id
                            if author
                            else False
                        ),
                        "initial": (author.name or "H")[:1].upper(),
                        "text": body,
                        "project": project._lug_project_title(),
                        "project_id": project.id,
                        "ago": ago,
                    }
                )
        except Exception:
            self.env.cr.rollback()
            activities = []

        gantt_projects = gantt_all
        if requested_project_id:
            chosen = gantt_all.filtered(lambda rec: rec.id == requested_project_id)
            if chosen:
                gantt_projects = chosen
        gantt_rows, gantt_axis, gantt_today, gantt_cal = self._lug_gantt_data(gantt_projects, today)
        at_risk_tasks = self._lug_at_risk_tasks(today, project_id=project_id)
        heatmap = self._lug_heatmap(today, project_id=project_id)

        return {
            "kpis": [
                {
                    "key": "total",
                    "label": "① TỔNG DỰ ÁN",
                    "value": total,
                    "icon": "fa-folder-open",
                    "tone": "blue",
                    "delta": _pct(total, prev_total),
                    "hint": ("↑ +%s%% so với tháng trước" % abs(_pct(total, prev_total)))
                    if _pct(total, prev_total) > 0
                    else (
                        ("↓ %s%% so với tháng trước" % abs(_pct(total, prev_total)))
                        if _pct(total, prev_total) < 0
                        else "Ổn định so với tháng trước"
                    ),
                },
                {
                    "key": "ongoing",
                    "label": "② ĐANG LÀM",
                    "value": ongoing,
                    "icon": "fa-spinner",
                    "tone": "amber",
                    "delta": _pct(ongoing, prev_ongoing),
                    "hint": ("Chiếm %s%% tổng số" % int(round(100.0 * ongoing / total))) if total else "—",
                },
                {
                    "key": "done",
                    "label": "③ HOÀN THÀNH",
                    "value": done,
                    "icon": "fa-check-circle",
                    "tone": "green",
                    "delta": _pct(done, prev_done),
                    "hint": ("Đạt %s%% tiến độ KPI" % int(round(100.0 * done / total))) if total else "—",
                },
                {
                    "key": "overdue",
                    "label": "④ TRỄ HẠN",
                    "value": overdue,
                    "icon": "fa-exclamation-triangle",
                    "tone": "red",
                    "delta": _pct(overdue, prev_overdue),
                    "hint": "Cần can thiệp gấp" if overdue else "Không có dự án trễ",
                },
            ],
            "months": months,
            "upcoming": upcoming,
            "personnel": personnel,
            "staff_load": staff_load,
            "cost_top": cost_top,
            "perf": perf,
            "project_types": [
                {"id": rec.id, "name": rec.name}
                for rec in self.env["lug.project.type"].search([], order="sequence, name")
            ],
            "period": period,
            "type_id": type_id or False,
            "activities": activities,
            "overdue_count": overdue,
            "project_count": total,
            "archived_count": self.with_context(active_test=False).search_count(
                self._lug_base_domain() + [("active", "=", False)]
            ),
            "featured_title": self._lug_featured_title(projects),
            "status": self._lug_status_breakdown(projects),
            "gantt": gantt_rows,
            "gantt_axis": gantt_axis,
            "gantt_today": gantt_today,
            "gantt_cal": gantt_cal,
            "progress": self._lug_progress_rows(projects),
            # 4 biểu đồ Tổng quan đếm SỐ DỰ ÁN: lấy mọi dự án đang có (khớp Danh sách dự án), không lọc theo kỳ.
            "type_charts": self._lug_type_charts(gantt_all),
            # Hàng 4 thẻ KPI Tổng quan: cùng nguồn với 4 biểu đồ (mọi dự án đang có, kể cả chưa phân loại)
            "overview_kpi": self._lug_overview_kpi(gantt_all, today),
            "status_pie": self._lug_status_pie(projects, today, done, overdue, total),
            "at_risk_tasks": at_risk_tasks,
            "heatmap": heatmap,
            "filter_projects": filter_projects,
            "filter_project_id": project_id or False,
        }

    # Thứ tự 4 biểu đồ Tổng quan (theo mã Loại dự án); loại khác xếp sau theo sequence.
    _LUG_TYPE_CHART_ORDER = ("EVENT", "Khai_trương", "Out_Quầy", "BT")

    @api.model
    def _lug_type_charts(self, projects):
        """Biểu đồ tròn theo Loại dự án: tỷ lệ công việc Hoàn thành / Đang làm / Chưa làm.

        Mỗi biểu đồ kèm danh sách dự án của loại đó để chọn xem riêng 1 dự án.
        """
        types = self.env["lug.project.type"].search([], order="sequence, name")
        order = {code: index for index, code in enumerate(self._LUG_TYPE_CHART_ORDER)}
        types = types.sorted(lambda t: (order.get(t.code, 99), t.sequence or 0, t.id))
        charts = []
        for ptype in types:
            rows = []
            for project in projects.filtered(lambda rec: rec.lug_type_id == ptype):
                lines = project.sudo().stage_line_ids.sorted(lambda rec: (rec.sequence or 0, rec.id or 0))
                phases = []
                for index, line in enumerate(lines, 1):
                    phases.append(dict(
                        self._lug_type_chart_counts(line.task_ids),
                        key=line.id,
                        name="%s. %s" % (
                            lug_roman(index),
                            (line.name or "").strip() or lug_stage_label(False, index),
                        ),
                    ))
                counts = self._lug_type_chart_counts(lines.task_ids)
                month_day = project.date_start or project.lug_deadline or project.date or (
                    project.create_date and project.create_date.date())
                rows.append(dict(
                    counts,
                    # Tháng của dự án (theo Ngày bắt đầu) cho dropdown "Tháng" trên từng biểu đồ
                    month=month_day.strftime("%Y-%m") if month_day else "",
                    # Trạng thái dự án (biểu đồ đếm số dự án) + tiến độ công việc của dự án
                    run_state=self._lug_project_run_state(project, counts),
                    pct=self._lug_project_task_pct(counts),
                    id=project.id,
                    name=project._lug_project_title(),
                    code=project.lug_code or "",
                    store=self._lug_store_name(project) or "",
                    phases=phases,
                ))
            charts.append({
                "id": ptype.id,
                "code": ptype.code or "",
                "name": (ptype.name or "").upper(),
                "projects": rows,
            })
        return charts

    @api.model
    def _lug_overview_kpi(self, projects, today):
        """Tổng số / Hoàn thành / Đang triển khai / Trễ hạn — mỗi dự án đếm đúng 1 lần.
        Tổng = mọi dự án đang có (= tổng 4 loại + dự án chưa phân loại), khớp Danh sách dự án."""
        done = running = late = 0
        for project in projects:
            lines = project.sudo().stage_line_ids
            state = self._lug_project_run_state(project, self._lug_type_chart_counts(lines.task_ids))
            if state == "done":
                done += 1
            elif state == "running":
                running += 1
            deadline = project.lug_deadline or project.date
            if state != "done" and deadline and deadline < today:
                late += 1
        return {"total": len(projects), "done": done, "running": running, "late": late}

    @api.model
    def _lug_project_task_pct(self, counts):
        """% tiến độ công việc của dự án: Hoàn thành = 100%, Đang làm = 50%, Chưa làm = 0% (trung bình theo đầu việc)."""
        total = counts["done"] + counts["progress"] + counts["todo"]
        if not total:
            return 0
        return int(round((counts["done"] + 0.5 * counts["progress"]) * 100.0 / total))

    @api.model
    def _lug_project_run_state(self, project, counts):
        """Trạng thái dự án cho biểu đồ Tổng quan.
        - done    (Hoàn thành): dự án ở trạng thái Hoàn thành, hoặc mọi công việc đã Hoàn thành (tiến độ 100%).
        - running (Đang chạy) : đã có công việc Hoàn thành / Đang làm (tiến độ > 0% và < 100%).
        - todo    (Chưa chạy) : chưa có công việc nào bắt đầu (tiến độ 0%), kể cả dự án chưa có công việc."""
        total = counts["done"] + counts["progress"] + counts["todo"]
        if (project.lug_workflow_state or "") == "done" or (total and counts["done"] == total):
            return "done"
        if counts["done"] or counts["progress"]:
            return "running"
        return "todo"

    @api.model
    def _lug_type_chart_counts(self, tasks):
        """Số công việc Hoàn thành / Đang làm / Chưa làm (để cộng dồn theo số đầu việc)."""
        return {
            "done": len(tasks.filtered(lambda t: t.state == "done")),
            "progress": len(tasks.filtered(lambda t: t.state == "in_progress")),
            "todo": len(tasks.filtered(lambda t: (t.state or "draft") == "draft")),
        }

    @api.model
    def _lug_featured_title(self, projects):
        ongoing = projects.filtered(lambda p: p.last_update_status != "done")
        pick = ongoing[:1] or projects[:1]
        if pick:
            return pick.name
        return "Báo cáo KPI dự án"

    @api.model
    def _lug_status_breakdown(self, projects):
        total = len(projects) or 1
        mapping = [
            ("on_track", "Đúng tiến độ", "on-track", "#16a34a"),
            ("at_risk", "Có rủi ro", "at-risk", "#f59e0b"),
            ("off_track", "Nghiêm trọng", "critical", "#dc2626"),
            ("to_define", "Chưa đánh giá", "undefined", "#64748b"),
        ]
        counts = defaultdict(int)
        for project in projects:
            key = project.last_update_status or "to_define"
            if key == "on_hold":
                key = "to_define"
            if key == "done":
                continue
            counts[key] += 1
        rows = []
        for key, label, css, color in mapping:
            value = counts.get(key, 0)
            rows.append(
                {
                    "key": key,
                    "label": label,
                    "css": css,
                    "color": color,
                    "count": value,
                    "pct": round(value * 100.0 / total, 2),
                }
            )
        return rows

    @api.model
    def _lug_as_date(self, value):
        if not value:
            return None
        if hasattr(value, "date") and callable(value.date):
            return value.date()
        return value

    @api.model
    def _lug_gantt_clip(self, start, end, win_start, win_end):
        if not start:
            return None
        if not end or end < start:
            end = start
        start = max(start, win_start)
        end = min(end, win_end)
        if end < start:
            return None
        return (start - win_start).days, (end - start).days + 1

    @api.model
    def _lug_gantt_staff(self, users):
        names = []
        seen = set()
        for user in users:
            name = (user.name or "").strip()
            if not name or user.id in seen:
                continue
            seen.add(user.id)
            names.append(name)
        if not names:
            return "—", ""
        full = ", ".join(names)
        if len(names) <= 2:
            return full, full
        short = "%s, %s +%s" % (names[0], names[1], len(names) - 2)
        return short, full

    @api.model
    def _lug_gantt_data(self, projects, today):
        empty_cal = {"months": [], "days": [], "count": 0, "today": 0, "day_px": 22}
        single = len(projects) == 1
        picked = projects[:200]
        if not picked:
            return [], [], 0, empty_cal

        def _project_bounds(project):
            start = self._lug_as_date(project.date_start)
            ends = [
                day
                for day in (
                    self._lug_as_date(project.lug_deadline),
                    self._lug_as_date(project.date),
                )
                if day
            ]
            return start, (max(ends) if ends else None)

        bounds = {project.id: _project_bounds(project) for project in picked}
        picked_ids = picked.ids if hasattr(picked, "ids") else [p.id for p in picked]

        stage_tasks_by_project = defaultdict(list)
        if "project.stage.task" in self.env:
            try:
                stasks = self.env["project.stage.task"].search(
                    [("project_id", "in", picked_ids)],
                    limit=200 if single else 100,
                    order="sequence, id",
                )
                for st in stasks:
                    stage_tasks_by_project[st.project_id.id].append(st)
            except Exception:
                self.env.cr.rollback()
                stage_tasks_by_project = defaultdict(list)

        native_tasks_by_project = defaultdict(list)
        if "project.task" in self.env:
            try:
                ntasks = self.env["project.task"].search(
                    [
                        ("project_id", "in", picked_ids),
                        ("has_template_ancestor", "=", False),
                        ("has_project_template", "=", False),
                    ],
                    limit=200 if single else 100,
                    order="priority desc, date_deadline, id",
                )
                for nt in ntasks:
                    native_tasks_by_project[nt.project_id.id].append(nt)
            except Exception:
                self.env.cr.rollback()
                native_tasks_by_project = defaultdict(list)

        tasks_by_project = defaultdict(list)
        for project in picked:
            proj_start, proj_end = bounds.get(project.id, (None, None))
            proj_tasks = []

            # 1. First, check stage tasks (the modern WBS tasks for lug_project)
            if project.id in stage_tasks_by_project:
                for stask in stage_tasks_by_project[project.id]:
                    # Match start date with "Ngày thực hiện", falling back to project date_start
                    t_start = (
                        self._lug_as_date(stask.execution_date)
                        or proj_start
                        or self._lug_as_date(stask.create_date)
                        or today
                    )
                    # Match end date with "Ngày hết hạn", falling back to project Deadline
                    real_end = self._lug_as_date(stask.deadline)
                    t_end = real_end or proj_end or t_start
                    if t_end < t_start:
                        t_end = t_start
                    staff, staff_full = self._lug_gantt_staff(stask.user_ids)
                    pic, pic_full = self._lug_gantt_staff(stask.user_ids[:1] if stask.user_ids else [])
                    supervisor, supervisor_full = self._lug_gantt_staff(stask.supervisor_ids)
                    proj_tasks.append(
                        {
                            "id": stask.id,
                            "name": stask.name or "Công việc",
                            "start": t_start,
                            "end": t_end,
                            "has_end": bool(real_end),
                            "state": stask.state or "draft",
                            "staff": staff,
                            "staff_full": staff_full,
                            "pic": pic,
                            "pic_full": pic_full,
                            "supervisor": supervisor,
                            "supervisor_full": supervisor_full,
                            "model": "project.stage.task",
                        }
                    )

            # 2. If no stage tasks, fallback to native tasks
            if not proj_tasks and project.id in native_tasks_by_project:
                for ntask in native_tasks_by_project[project.id]:
                    # Match start date with "Ngày thực hiện", falling back to project date_start
                    t_start = (
                        self._lug_as_date(ntask.lug_execution_date)
                        or self._lug_as_date(ntask.date_assign)
                        or proj_start
                        or self._lug_as_date(ntask.create_date)
                        or today
                    )
                    # Match end date with "Ngày hết hạn", falling back to project Deadline
                    real_end = self._lug_as_date(ntask.date_deadline) or self._lug_as_date(ntask.date_end)
                    t_end = real_end or proj_end or t_start
                    if t_end < t_start:
                        t_end = t_start
                    staff, staff_full = self._lug_gantt_staff(ntask.user_ids or ntask.lug_pic_id)
                    pic, pic_full = self._lug_gantt_staff(ntask.lug_pic_id or (ntask.user_ids[:1] if ntask.user_ids else []))
                    supervisor, supervisor_full = self._lug_gantt_staff(ntask.lug_supervisor_id)
                    proj_tasks.append(
                        {
                            "id": ntask.id,
                            "name": ntask.name or "Nhiệm vụ",
                            "start": t_start,
                            "end": t_end,
                            "has_end": bool(real_end),
                            "state": ntask.state or "01_in_progress",
                            "staff": staff,
                            "staff_full": staff_full,
                            "pic": pic,
                            "pic_full": pic_full,
                            "supervisor": supervisor,
                            "supervisor_full": supervisor_full,
                            "model": "project.task",
                        }
                    )

            tasks_by_project[project.id] = proj_tasks

        milestones_by_project = defaultdict(list)
        if "project.milestone" in self.env:
            try:
                milestones = self.env["project.milestone"].search(
                    [
                        ("project_id", "in", picked_ids),
                        ("deadline", "!=", False),
                    ],
                    limit=24,
                    order="deadline, id",
                )
                for milestone in milestones:
                    due = self._lug_as_date(milestone.deadline)
                    if not due:
                        continue
                    milestones_by_project[milestone.project_id.id].append(
                        {"id": milestone.id, "name": milestone.name, "deadline": due}
                    )
            except Exception:
                self.env.cr.rollback()
                milestones_by_project = defaultdict(list)

        spans = {}
        axis_dates = []
        for project in picked:
            start, end = bounds[project.id]
            child = tasks_by_project.get(project.id, [])
            task_starts = [task["start"] for task in child if task.get("start")]
            task_ends = [task["end"] for task in child if task.get("has_end") and task.get("end")]
            if not start:
                start = (
                    min(task_starts)
                    if task_starts
                    else (self._lug_as_date(project.create_date) or today)
                )
            if not end:
                end = max(task_ends) if task_ends else start
            if end < start:
                end = start
            spans[project.id] = (start, end)
            axis_dates.extend((start, end))
            for task in child:
                if task.get("start") and task.get("end"):
                    axis_dates.extend((task["start"], task["end"]))
            for milestone in milestones_by_project.get(project.id, []):
                axis_dates.append(milestone["deadline"])

        if single:
            dates = [day for day in axis_dates if day]
            if not dates:
                dates = [today]
            win_start = min(dates)
            win_end = max(dates)
            # Dự án / công việc chưa có ngày: hiện tối thiểu 30 ngày để vẫn nhìn thấy biểu đồ
            if (win_end - win_start).days < 29:
                win_end = win_start + timedelta(days=29)
        else:
            near = [today]
            near.extend(day for day in axis_dates if day and abs((day - today).days) <= 400)
            min_d = min(near)
            max_d = max(near)
            win_start = min_d.replace(day=1)
            win_end = (max_d.replace(day=1) + relativedelta(months=1)) - timedelta(days=1)
            max_span = 366
            if (win_end - win_start).days + 1 > max_span:
                win_end = max(max_d, today)
                win_end = (win_end.replace(day=1) + relativedelta(months=1)) - timedelta(days=1)
                win_start = win_end.replace(day=1) - relativedelta(months=11)

        count = (win_end - win_start).days + 1
        months = []
        cursor = win_start
        while cursor <= win_end:
            month_end = min(
                (cursor.replace(day=1) + relativedelta(months=1)) - timedelta(days=1),
                win_end,
            )
            months.append(
                {
                    "label": "Tháng %s %s" % (cursor.month, cursor.year),
                    "days": (month_end - cursor).days + 1,
                }
            )
            cursor = month_end + timedelta(days=1)

        days = []
        for offset in range(count):
            day = win_start + timedelta(days=offset)
            days.append(
                {
                    "n": day.day,
                    "we": day.weekday() >= 5,
                    "su": day.weekday() == 6,
                    "t": day == today,
                }
            )

        raw_today = (today - win_start).days
        today_idx = raw_today if 0 <= raw_today < count else -1
        today_pct = round(today_idx * 100.0 / max(count - 1, 1), 2)
        axis = [month["label"] for month in months]
        cal = {
            "months": months,
            "days": days,
            "count": count,
            "today": today_idx,
            "day_px": 32,
        }

        status_label = {
            "done": "Hoàn thành",
            "on_track": "Đúng tiến độ",
            "at_risk": "Có rủi ro",
            "off_track": "Trễ hạn",
            "on_hold": "Tạm dừng",
            "to_define": "Chưa bắt đầu",
        }
        task_label = {
            "draft": "Chưa bắt đầu",
            "in_progress": "Đang làm",
            "done": "Hoàn thành",
            "01_in_progress": "Đang thực hiện",
            "02_changes_requested": "Chỉnh sửa",
            "03_approved": "Đã duyệt",
            "1_done": "Hoàn thành",
            "1_canceled": "Hủy",
            "04_waiting_normal": "Đang chờ",
        }

        rows = []
        for project in picked:
            start, end = spans[project.id]
            clip = self._lug_gantt_clip(start, end, win_start, win_end)
            child_tasks = tasks_by_project.get(project.id, [])[:80 if single else 20]
            child_ms = milestones_by_project.get(project.id, [])
            ms_idx = []
            for milestone in child_ms:
                if win_start <= milestone["deadline"] <= win_end:
                    ms_idx.append((milestone["deadline"] - win_start).days)
            stage_tasks = (
                project.stage_line_ids.task_ids
                if hasattr(project, "stage_line_ids") and project.stage_line_ids
                else False
            )
            staff, staff_full = self._lug_gantt_staff(
                project.lug_assignee_ids
                or (stage_tasks.user_ids if stage_tasks else False)
                or project.task_ids.user_ids
            )
            pic, pic_full = self._lug_gantt_staff(project.lug_pic_ids or project.lug_pic_id)
            supervisor, supervisor_full = self._lug_gantt_staff(
                (stage_tasks.supervisor_ids if stage_tasks else False)
                or project.task_ids.lug_supervisor_id
            )
            rows.append(
                {
                    "id": "p-%s" % project.id,
                    "kind": "project",
                    "name": project._lug_project_title(),
                    "staff": staff,
                    "staff_full": staff_full,
                    "pic": pic,
                    "pic_full": pic_full,
                    "supervisor": supervisor,
                    "supervisor_full": supervisor_full,
                    "project_id": project.id,
                    "res_id": project.id,
                    "has_children": bool(child_tasks or child_ms),
                    "start": clip[0] if clip else 0,
                    "span": clip[1] if clip else 1,
                    "left": 0,
                    "width": 6,
                    "color": "#334155",
                    "label": status_label.get(project.last_update_status or "to_define", ""),
                    "ms": ms_idx,
                    "status": project.last_update_status or "to_define",
                }
            )
            for task_index, task in enumerate(child_tasks):
                tclip = self._lug_gantt_clip(task["start"], task["end"], win_start, win_end)
                if not tclip:
                    continue
                rows.append(
                    {
                        "id": "t-%s-%s" % (task.get("model", "task").replace(".", "_"), task["id"]),
                        "kind": "task",
                        "name": task["name"],
                        "staff": task.get("staff") or "—",
                        "staff_full": task.get("staff_full") or "",
                        "pic": task.get("pic") or "—",
                        "pic_full": task.get("pic_full") or "",
                        "supervisor": task.get("supervisor") or "—",
                        "supervisor_full": task.get("supervisor_full") or "",
                        "project_id": project.id,
                        "res_id": task["id"],
                        "model": task.get("model", "project.task"),
                        "has_children": False,
                        "start": tclip[0],
                        "span": tclip[1],
                        "left": 0,
                        "width": 6,
                        "color": _TASK_BAR_COLORS[task_index % len(_TASK_BAR_COLORS)],
                        "label": task_label.get(task["state"], ""),
                        "ms": [],
                        "status": task["state"],
                    }
                )
            if child_ms:
                first_due = child_ms[0]["deadline"]
                mclip = self._lug_gantt_clip(first_due, first_due, win_start, win_end)
                rows.append(
                    {
                        "id": "m-%s" % project.id,
                        "kind": "milestone",
                        "name": "Milestone",
                        "staff": "—",
                        "staff_full": "",
                        "pic": "—",
                        "pic_full": "",
                        "supervisor": "—",
                        "supervisor_full": "",
                        "project_id": project.id,
                        "res_id": project.id,
                        "has_children": False,
                        "start": mclip[0] if mclip else 0,
                        "span": 1,
                        "left": 0,
                        "width": 6,
                        "color": "#64748b",
                        "label": "",
                        "ms": ms_idx,
                        "status": "milestone",
                    }
                )
        return rows, axis, today_pct, cal

    @api.model
    def _lug_status_pie(self, projects, today, done, overdue, total):
        not_started = len(
            projects.filtered(lambda p: (p.last_update_status or "to_define") == "to_define")
        )
        in_progress = max(total - done - overdue - not_started, 0)
        return [
            {"key": "done", "label": "Hoàn thành", "count": done, "color": "#22c55e"},
            {"key": "progress", "label": "Đang làm", "count": in_progress, "color": "#3b82f6"},
            {"key": "wait", "label": "Chưa bắt đầu", "count": not_started, "color": "#94a3b8"},
            {"key": "overdue", "label": "Trễ hạn", "count": overdue, "color": "#ef4444"},
        ]

    @api.model
    def _lug_progress_rows(self, projects):
        score = {
            "done": 100,
            "on_track": 72,
            "at_risk": 48,
            "off_track": 22,
            "on_hold": 15,
            "to_define": 8,
        }
        rows = []
        for project in projects[:8]:
            pct = score.get(project.last_update_status or "to_define", 8)
            if pct >= 70:
                tone = "green"
            elif pct >= 40:
                tone = "amber"
            else:
                tone = "red"
            rows.append(
                {
                    "id": project.id,
                    "name": project._lug_project_title(),
                    "pct": pct,
                    "tone": tone,
                }
            )
        return rows

    @api.model
    def _lug_at_risk_tasks(self, today, project_id=False):
        if "project.task" not in self.env:
            return []
        domain = [
            ("has_template_ancestor", "=", False),
            ("has_project_template", "=", False),
            "|",
            ("date_deadline", "<", today),
            ("project_id.last_update_status", "in", ["at_risk", "off_track"]),
        ]
        if project_id:
            domain.insert(0, ("project_id", "=", project_id))
        try:
            tasks = self.env["project.task"].search(
                domain,
                limit=8,
                order="priority desc, date_deadline",
            )
        except Exception:
            self.env.cr.rollback()
            return []
        priority_map = {
            "0": "Thấp",
            "1": "Trung bình",
            "2": "Cao",
            "3": "Khẩn",
        }
        status_map = {
            "on_track": ("Đúng tiến độ", "on-track"),
            "at_risk": ("Có rủi ro", "at-risk"),
            "off_track": ("Nghiêm trọng", "critical"),
            "done": ("Hoàn thành", "done"),
        }
        rows = []
        for task in tasks:
            project_status = task.project_id.last_update_status or "to_define"
            due = task.date_deadline
            if due and hasattr(due, "date"):
                due = due.date()
            overdue = bool(due and due < today)
            if overdue and project_status not in ("off_track", "at_risk"):
                label, css = "Có rủi ro", "at-risk"
            else:
                label, css = status_map.get(project_status, ("Chưa đánh giá", "undefined"))
            priority = task.priority or "0"
            rows.append(
                {
                    "id": task.id,
                    "name": task.name,
                    "status_label": label,
                    "status_css": css,
                    "priority_label": priority_map.get(priority, "Thấp"),
                    "priority_css": "high" if priority in ("2", "3") else "low",
                    "pr": int(priority) + 1,
                    "project_id": task.project_id.id,
                }
            )
        return rows

    @api.model
    def _lug_heatmap(self, today, project_id=False):
        empty = {"months": [], "rows": []}
        if "project.task" not in self.env:
            return empty
        month_starts = []
        start = today.replace(day=1) - relativedelta(months=5)
        for index in range(6):
            month_starts.append(start + relativedelta(months=index))
        month_labels = ["T%s" % dt.month for dt in month_starts]
        domain = [
            ("has_template_ancestor", "=", False),
            ("has_project_template", "=", False),
            ("user_ids", "!=", False),
            ("date_deadline", "!=", False),
            ("date_deadline", ">=", month_starts[0]),
            ("date_deadline", "<", month_starts[-1] + relativedelta(months=1)),
        ]
        if project_id:
            domain.append(("project_id", "=", project_id))
        try:
            tasks = self.env["project.task"].search(domain)
        except Exception:
            self.env.cr.rollback()
            return empty
        per_user = defaultdict(lambda: [0] * 6)
        names = {}
        for task in tasks:
            due = task.date_deadline
            if due and hasattr(due, "date"):
                due = due.date()
            if not due:
                continue
            month_index = None
            for index, month_start in enumerate(month_starts):
                month_end = month_start + relativedelta(months=1)
                if month_start <= due < month_end:
                    month_index = index
                    break
            if month_index is None:
                continue
            for user in task.user_ids[:3]:
                per_user[user.id][month_index] += 1
                names[user.id] = user.name
        if not per_user:
            return {"months": month_labels, "rows": []}
        ranked = sorted(per_user.items(), key=lambda item: -sum(item[1]))[:5]
        peak = max(max(values) for _uid, values in ranked) or 1
        rows = []
        for user_id, values in ranked:
            rows.append(
                {
                    "id": user_id,
                    "name": names.get(user_id) or "Người dùng",
                    "values": [round(value * 100.0 / peak) for value in values],
                }
            )
        return {"months": month_labels, "rows": rows}

    _LUG_WF_LABELS = {
        "todo": "Đang làm",
        "progress": "Đang làm",
        "pause": "Tạm dừng",
        "done": "Hoàn thành",
        "cancel": "Hủy",
        "closed": "Hủy",
    }
    _LUG_WF_FILTERS = (
        ("progress", "Đang làm"),
        ("pause", "Tạm dừng"),
        ("done", "Hoàn thành"),
        ("cancel", "Hủy"),
    )
    _LUG_STATUS_KEYS = {
        "progress": ("todo", "progress"),
        "pause": ("pause",),
        "done": ("done",),
        "cancel": ("cancel", "closed"),
    }
    _LUG_TASK_STATE_LABELS = {
        "draft": "Chưa bắt đầu",
        "in_progress": "Đang làm",
        "done": "Hoàn thành",
    }
    _LUG_PHASE_TONES = ("purple", "orange", "blue", "teal", "pink", "amber")

    @api.model
    @api.model
    def _lug_finance(self, project):
        """Khối Chi phí & Hiệu quả.

        Tổng chi phí = Chi phí nhập ở form dự án; chưa nhập thì cộng chi phí các công việc.
        Kết quả = Doanh thu thực tế − Target; % đạt = round(Doanh thu / Target × 100) (Target 0 → 0).
        Màu: < 50% đỏ, 50–99% cam, ≥ 100% xanh.
        """
        tasks = project.sudo().stage_line_ids.task_ids
        estimated, cost_source = project._lug_estimated_cost()
        cost = project._lug_cost_total()
        target = project.lug_target or 0.0
        revenue = project.lug_actual_revenue or 0.0
        pct = project.lug_target_result_percent or 0
        if not revenue:
            tone = "none"
        elif pct >= 100:
            tone = "ok"
        elif pct >= 50:
            tone = "mid"
        else:
            tone = "low"
        profit = revenue - cost

        def ratio(amount):
            # Tỷ lệ trên doanh thu thực tế; chưa có doanh thu → không chia (None).
            return amount * 100.0 / revenue if revenue > 0 else None

        def pct_label(value):
            # Chỉ làm tròn khi hiển thị: tối đa 2 số lẻ, dấu phẩy thập phân (133,33% · 7,5% · 40%).
            if value is None:
                return "—"
            text = ("%.2f" % value).rstrip("0").rstrip(".")
            return text.replace(".", ",") + "%"

        cost_lines = []
        for key, label, short, icon, amount, hint in (
            ("cogs", "Giá vốn", "Giá vốn", "fa-shopping-cart", project.lug_cogs or 0.0, ""),
            ("estimated", "Chi phí ước tính", "Ước tính", "fa-building", estimated, ""),
            ("premises", "Chi phí mặt bằng", "Mặt bằng", "fa-home", project.lug_cost_premises or 0.0,
             "Chi phí của công việc «Chi phí mặt bằng»"),
            ("service", "Chi phí dịch vụ", "Dịch vụ", "fa-cog", project.lug_cost_service or 0.0,
             "Chi phí của công việc «Chi phí dịch vụ»"),
            ("marketing", "Chi phí Marketing", "Marketing", "fa-bullhorn", project.lug_cost_marketing or 0.0,
             "Cộng Chi phí các công việc còn lại (tab Công việc cá nhân, theo từng hạng mục)"),
        ):
            cost_lines.append({
                "key": key, "label": label, "short": short, "icon": icon, "amount": amount, "hint": hint,
                "pct": ratio(amount), "pct_label": pct_label(ratio(amount)),
            })
        margin_raw = ratio(profit)
        margin = int(round(margin_raw)) if margin_raw is not None else 0
        if revenue <= 0:
            status = {"key": "none", "label": "CHƯA CÓ DỮ LIỆU"}
        elif profit > 0:
            status = {"key": "profit", "label": "ĐANG CÓ LÃI"}
        elif profit < 0:
            status = {"key": "loss", "label": "ĐANG BỊ LỖ"}
        else:
            status = {"key": "even", "label": "HÒA VỐN"}
        target_pct = revenue * 100.0 / target if target > 0 else None
        return {
            # Bảng CHI TIẾT CHI PHÍ + kết quả (tính ở backend, frontend chỉ hiển thị).
            "cost_lines": cost_lines,
            "cost_pct": ratio(cost),
            "cost_pct_label": pct_label(ratio(cost)),
            "profit_margin_raw": margin_raw,
            "profit_margin_label": pct_label(margin_raw),
            "status": status,
            "target_pct": target_pct,
            "target_pct_label": pct_label(target_pct),
            # Dòng "Lợi nhuận" = Doanh thu thực tế − Tổng chi phí; % = biên lợi nhuận trên doanh thu.
            "profit_amount": profit if revenue else None,
            "profit_margin": margin,
            "profit_tone": "none" if not revenue else ("ok" if profit > 0 else ("even" if profit == 0 else "low")),
            "cost": cost,
            "cost_source": cost_source,
            "target": target,
            "revenue": revenue,
            "pct": pct,
            "diff": project.lug_target_diff if revenue else None,
            "tone": tone,
            # Lợi nhuận = Doanh thu thực tế − Tổng chi phí (chỉ khi đã có doanh thu).
            "profit": (revenue - cost) if revenue else None,
            "task_result": sum(tasks.mapped("lug_result")) or 0.0,
        }

    _LUG_FINANCE_EDITABLE = ()  # Chi phí / Target / Doanh thu chỉ sửa ở form "Sửa dự án"

    def lug_set_finance(self, field, value=0):
        """Sửa Target / Doanh thu thực tế ngay trên khối Chi phí & Hiệu quả → trả lại khối mới."""
        self.ensure_one()
        if field not in self._LUG_FINANCE_EDITABLE:
            raise UserError("Không được sửa trường này.")
        if hasattr(self, "_lug_check_list_write"):
            self._lug_check_list_write()
        digits = "".join(ch for ch in str(value or "") if ch.isdigit())
        self.sudo().write({field: float(digits) if digits else 0.0})
        return self._lug_finance(self)

    def _lug_store_name(self, project):
        """Tên cửa hàng = trường name (form Nhập dự án); bỏ giá trị mặc định "Dự án mới".

        name là trường dịch: mỗi ngôn ngữ lưu riêng → lấy ngôn ngữ của user trước, rồi vi_VN, en_US.
        """
        if project.lug_store_id:
            return project.lug_store_id.sudo().name or "—"
        content = (project.lug_content or "").strip()
        langs = []
        for lang in (self.env.context.get("lang"), self.env.user.lang, "vi_VN", "en_US"):
            if lang and lang not in langs:
                langs.append(lang)
        for lang in langs:
            name = (project.with_context(lang=lang).name or "").strip()
            if name and name != "Dự án mới" and name != content:
                return name
        return "—"

    def _lug_fmt_date(self, value):
        if not value:
            return False
        if hasattr(value, "date"):
            value = value.date()
        return value.strftime("%d/%m/%Y")

    _LUG_TYPE_TONES = ("purple", "violet", "blue", "teal", "pink", "amber")
    _LUG_AVATAR_COLORS = (
        "#2563eb",
        "#7c3aed",
        "#0891b2",
        "#ea580c",
        "#db2777",
        "#16a34a",
        "#4f46e5",
        "#0d9488",
    )

    @api.model
    def _lug_user_chip(self, user):
        if not user:
            return False
        name = user.name or "?"
        partner = user.partner_id
        avatar_url = (
            "/web/image/res.partner/%s/image_128" % partner.id
            if partner and partner.image_128
            else False
        )
        return {
            "id": user.id,
            "name": name,
            "initial": name.strip()[:1].upper() or "?",
            "avatar_url": avatar_url,
            "color": self._LUG_AVATAR_COLORS[user.id % len(self._LUG_AVATAR_COLORS)],
        }

    @api.model
    def _lug_assignee_chips(self, project):
        if project.lug_pic_ids:
            pool = project.lug_pic_ids | project.lug_assignee_ids
        elif project.lug_assignee_ids:
            pool = project.lug_assignee_ids
        elif project.task_ids.user_ids:
            pool = project.task_ids.user_ids
        elif project.lug_pic_id:
            pool = project.lug_pic_id
        elif getattr(project, "lug_pic_partner_name", False):
            pname = (project.lug_pic_partner_name or "").strip()
            return {
                "users": [{
                    "id": False,
                    "name": pname,
                    "initial": pname[:1].upper() if pname else "P",
                    "avatar_url": False,
                    "color": "#64748B",
                }],
                "extra": 0,
            }
        else:
            return {"users": [], "extra": 0}
        total = len(pool)
        visible = pool[:3]
        chips = [self._lug_user_chip(user) for user in visible if user]
        return {"users": chips, "extra": max(0, total - len(chips))}

    @api.model
    def _lug_type_chip(self, type_rec):
        if not type_rec:
            return {"label": "—", "tone": "none"}
        name = type_rec.name or "—"
        key = name.lower()
        if "sự kiện" in key or "su kien" in key:
            tone = "purple"
        elif "bảo trì" in key or "bao tri" in key:
            tone = "teal"
        elif "setup" in key or "triển khai" in key or "trien khai" in key:
            tone = "blue"
        elif "r&d" in key or "nội bộ" in key or "noi bo" in key:
            tone = "amber"
        else:
            tone = self._LUG_TYPE_TONES[type_rec.id % len(self._LUG_TYPE_TONES)]
        return {"label": name, "tone": tone}

    @api.model
    def _lug_open_task_deadline(self, project):
        dates = []
        done_states = ("1_done", "1_canceled")
        for task in project.task_ids:
            if (task.state or "") in done_states:
                continue
            due = self._lug_as_date(task.date_deadline)
            if due:
                dates.append(due)
        return min(dates) if dates else False

    @api.model
    def _lug_project_timeleft_badge(self, project, today=None):
        """Timeleft của cả dự án (ô dưới "Kế hoạch & Thời gian").

        Đếm ngược tới hạn dự án; hết hạn thì dừng đếm (không cộng dồn ngày trễ).
        """
        today = today or fields.Date.context_today(self)
        wf = project.lug_workflow_state or "progress"
        deadline = self._lug_as_date(project.lug_deadline or project.date)
        # Khớp với ô Timeleft trên form: chỉ dừng khi hoàn thành hoặc hết hạn.
        if wf == "done":
            return {"state": "done", "label": "Hoàn thành · dừng đếm"}
        if not deadline:
            return {"state": "none", "label": "Chưa đặt hạn"}
        delta = (deadline - today).days
        if delta < 0:
            return {
                "state": "late",
                "label": "Đã hết hạn ngày %s · dừng đếm" % self._lug_fmt_date(deadline),
            }
        if delta == 0:
            return {"state": "soon", "label": "Hết hạn hôm nay"}
        label = "Còn %s ngày" % delta
        return {"state": "soon" if delta <= 5 else "ok", "label": label}

    @api.model
    def _lug_deadline_badge(self, project, today=None):
        today = today or fields.Date.context_today(self)
        wf = project.lug_workflow_state or "todo"
        deadline = project.lug_deadline or project.date
        task_due = self._lug_open_task_deadline(project)
        payload = {
            "date": self._lug_fmt_date(deadline or task_due),
            "state": "none",
            "label": False,
            "late": False,
        }
        if wf in ("done", "cancel", "closed"):
            if not deadline and not task_due:
                payload["label"] = "Chưa đặt hạn"
            return payload
        effective = deadline
        if task_due and task_due < today and (not effective or task_due < effective):
            effective = task_due
        if not effective:
            payload["label"] = "Chưa đặt hạn"
            return payload
        delta = (effective - today).days
        if delta < 0:
            payload.update({
                "state": "late",
                "label": "Quá hạn: Trễ %s ngày" % abs(delta),
                "late": True,
            })
        elif delta == 0:
            payload.update({
                "state": "soon",
                "label": "Đến hạn hôm nay",
                "late": True,
            })
        elif delta <= 5:
            payload.update({
                "state": "soon",
                "label": "Còn %s ngày (Đúng hạn)" % delta,
            })
        else:
            payload.update({
                "state": "ok",
                "label": "Còn %s ngày (Đúng hạn)" % delta,
            })
        return payload

    @api.model
    def _lug_phase_tracker(self, project):
        lines = project.stage_line_ids.sorted(lambda rec: (rec.sequence or 0, rec.id or 0))
        total = max(4, len(lines))
        steps = []
        for index in range(total):
            line = lines[index] if index < len(lines) else False
            name = ((line.name or "").strip() if line else "") or lug_stage_label(False, index + 1)
            tasks = line.task_ids if line else self.env["project.stage.task"]
            if not tasks:
                state = "todo"
            elif all(task.state == "done" for task in tasks):
                state = "done"
            else:
                state = "active"
            # Màu ô giai đoạn theo công việc con: empty (0 việc) / todo (chưa việc nào bắt đầu)
            # / active (có việc đang làm hoặc đã xong một phần) / done (xong hết).
            done_count = len(tasks.filtered(lambda task: task.state == "done"))
            started = tasks.filtered(lambda task: task.state in ("in_progress", "done"))
            if not tasks:
                tone = "empty"
            elif done_count == len(tasks):
                tone = "done"
            elif started:
                tone = "active"
            else:
                tone = "todo"
            steps.append({
                "index": index + 1,
                "name": name,
                "state": state,
                "tone": tone,
                "done": done_count,
                "total": len(tasks),
            })

        current = 0
        for index, step in enumerate(steps):
            if step["state"] == "active":
                current = index
                break
        else:
            for index, step in enumerate(steps):
                if step["state"] == "todo":
                    current = index
                    break
            else:
                current = total - 1

        active = steps[current]
        short = (active.get("name") or "").split("&")[0].strip()
        if len(short) > 22:
            short = short[:20] + "…"
        return {
            "steps": steps,
            "current": current + 1,
            "label": "GĐ %s/%s: %s" % (lug_roman(current + 1), lug_roman(total), short or lug_stage_label(False, current + 1)),
        }

    @api.model
    def _lug_parse_date(self, value):
        if not value:
            return False
        try:
            return fields.Date.to_date(value)
        except Exception:
            return False

    @api.model
    def _lug_list_date_bounds(self, preset, date_from=None, date_to=None):
        today = fields.Date.context_today(self)
        preset = (preset or "").strip()
        if preset == "today":
            return today, today
        if preset == "week":
            start = today - timedelta(days=today.weekday())
            return start, start + timedelta(days=6)
        if preset == "month":
            start = today.replace(day=1)
            return start, start + relativedelta(months=1) - timedelta(days=1)
        if len(preset) in (2, 3) and preset[0] == "m" and preset[1:].isdigit() and 1 <= int(preset[1:]) <= 12:
            start = today.replace(month=int(preset[1:]), day=1)
            return start, start + relativedelta(months=1) - timedelta(days=1)
        if preset == "quarter":
            month = ((today.month - 1) // 3) * 3 + 1
            start = today.replace(month=month, day=1)
            return start, start + relativedelta(months=3) - timedelta(days=1)
        if preset == "year":
            return today.replace(month=1, day=1), today.replace(month=12, day=31)
        if preset == "custom":
            return self._lug_parse_date(date_from), self._lug_parse_date(date_to)
        return False, False

    @api.model
    def _lug_list_domain(
        self,
        search="",
        priority=None,
        type_id=None,
        status=None,
        manager_id=None,
        date_preset=None,
        date_field="deadline",
        date_from=None,
        date_to=None,
        ids=None,
        archived=False,
        overdue=False,
    ):
        domain = self._lug_base_domain()
        if archived:
            domain.append(("active", "=", False))
        if overdue:
            today = fields.Date.context_today(self)
            late_task_ids = self.env["project.task"].search([
                ("date_deadline", "<", today),
                ("state", "not in", ("1_done", "1_canceled")),
                ("project_id.is_template", "=", False),
            ]).mapped("project_id").ids
            domain += [
                ("lug_workflow_state", "not in", ("done", "closed", "cancel")),
                ("last_update_status", "not in", list(_DONE_STATUSES)),
                "|",
                "|",
                ("lug_deadline", "<", today),
                "&",
                ("lug_deadline", "=", False),
                ("date", "<", today),
                ("id", "in", late_task_ids or [0]),
            ]
        if ids:
            domain.append(("id", "in", [int(item) for item in ids if item]))
        search = (search or "").strip()
        if search:
            domain += [
                "|",
                "|",
                "|",
                ("name", "ilike", search),
                ("lug_code", "ilike", search),
                ("lug_content", "ilike", search),
                ("user_id", "ilike", search),
            ]
        if priority == "urgent":
            domain.append(("lug_priority", "=", "high"))
        elif priority == "normal":
            domain.append(("lug_priority", "!=", "high"))
        try:
            type_id = int(type_id) if type_id else False
        except (TypeError, ValueError):
            type_id = False
        if type_id:
            domain.append(("lug_type_id", "=", type_id))
        status_keys = self._LUG_STATUS_KEYS.get(status)
        if status_keys:
            domain.append(("lug_workflow_state", "in", list(status_keys)))
        try:
            manager_id = int(manager_id) if manager_id else False
        except (TypeError, ValueError):
            manager_id = False
        if manager_id:
            # Trưởng dự án: người trong ô Trưởng dự án; dự án cũ chưa có thì theo người quản lý.
            domain += [
                "|",
                ("lug_pic_ids", "in", [manager_id]),
                "&",
                ("lug_pic_ids", "=", False),
                ("user_id", "=", manager_id),
            ]
        start, end = self._lug_list_date_bounds(date_preset, date_from, date_to)
        field_name = "date_start" if date_field == "start" else "lug_deadline"
        if start:
            domain.append((field_name, ">=", start))
        if end:
            domain.append((field_name, "<=", end))
        return domain

    @api.model
    def _lug_project_timeleft_meta(self, project, today=None):
        today = today or fields.Date.context_today(self)
        if project.lug_workflow_state == "done" or project.last_update_status == "done":
            return {"state": "done", "label": "Hoàn thành", "short": "Hoàn thành", "hint": False}
        deadline = project.lug_deadline or project.date
        if not deadline:
            return {"state": "none", "label": "—", "short": "—", "hint": False}
        delta = (deadline - today).days
        if delta >= 0:
            hint = "Đúng tiến độ" if (project.lug_progress_pct or 0) >= 50 else False
            short = "Còn %s n" % delta if delta >= 10 else "Còn %s ngày" % delta
            return {
                "state": "ok",
                "label": "Còn %s ngày" % delta,
                "short": short,
                "hint": hint,
            }
        return {
            "state": "late",
            "label": "Trễ %s ngày" % abs(delta),
            "short": "Trễ %s n" % abs(delta),
            "hint": "Quá hạn",
        }

    @api.model
    def _lug_task_timeleft_meta(self, task, today=None):
        today = today or fields.Date.context_today(self)
        if task.state == "done":
            if task.deadline:
                delta = (task.deadline - today).days
                if delta < 0:
                    return {"state": "done", "label": "%s ngày" % delta, "short": "%s ngày" % delta}
            return {"state": "done", "label": "Hoàn thành", "short": "Xong"}
        if not task.deadline:
            return {"state": "none", "label": "—", "short": "—"}
        delta = (task.deadline - today).days
        if delta >= 0:
            short = "Còn %s n" % delta if delta >= 10 else "Còn %s ngày" % delta
            return {"state": "ok", "label": "Còn %s ngày" % delta, "short": short}
        return {
            "state": "late",
            "label": "Trễ %s ngày" % abs(delta),
            "short": "%s ngày" % delta,
        }

    @api.model
    def _lug_project_assignees_label(self, project):
        users = (project.lug_pic_ids | project.lug_assignee_ids) or project.task_ids.user_ids
        if users:
            names = users.mapped("name")
            if len(names) <= 3:
                return ", ".join(names)
            return ", ".join(names[:2]) + ", …"
        if project.lug_pic_id:
            return project.lug_pic_id.name
        if getattr(project, "lug_pic_partner_name", False):
            return project.lug_pic_partner_name
        return "—"

    @api.model
    def _lug_serialize_project_row(self, project, today=None):
        today = today or fields.Date.context_today(self)
        wf = project.lug_workflow_state or "todo"
        if getattr(project, "lug_pic_type", False) == "partner" and getattr(project, "lug_pic_partner_name", False):
            pname = (project.lug_pic_partner_name or "").strip()
            manager = {
                "id": False,
                "name": pname,
                "initial": pname[:1].upper() if pname else "P",
                "avatar_url": False,
                "color": "#64748B",
            }
        else:
            manager = self._lug_user_chip(project.lug_pic_id or project.user_id)
        assignees = self._lug_assignee_chips(project)
        # Trưởng dự án (gộp "Trưởng DA" + "Phụ trách"): mọi người trong ô Trưởng dự án của form.
        leader_names = ", ".join(project.lug_pic_ids.mapped("name")) or (manager or {}).get("name") or ""
        progress_pct = max(0, min(100, int(project.lug_progress_pct or 0)))
        if wf in ("done", "closed", "cancel") or progress_pct >= 80:
            progress_tone = "high"
        elif progress_pct >= 50:
            progress_tone = "mid"
        elif progress_pct > 0:
            progress_tone = "low"
        else:
            progress_tone = "none"
        status_key = "cancel" if wf in ("cancel", "closed") else ("progress" if wf in ("todo", "progress") else wf)
        deadline = self._lug_deadline_badge(project, today=today)
        trash_days = self._lug_trash_days()
        trash_left = False
        if not project.active:
            archived_on = project.lug_archived_date
            if not archived_on and project.write_date:
                archived_on = project.write_date.date()
            if archived_on:
                trash_left = (archived_on + timedelta(days=trash_days) - today).days

        contract_files = []
        for att in project.lug_contract_attachment_ids:
            fname = att.name or "Hợp đồng"
            fext = (fname.rsplit(".", 1)[-1] if "." in fname else "").lower()
            ficon = "fa-file-pdf-o" if fext == "pdf" else (
                "fa-file-word-o" if fext in ("doc", "docx") else (
                    "fa-file-excel-o" if fext in ("xls", "xlsx") else "fa-file-text-o"
                )
            )
            contract_files.append({
                "id": att.id,
                "name": fname,
                "ext": fext,
                "icon": ficon,
                "download_url": f"/web/content/{att.id}?download=true",
            })

        return {
            "id": project.id,
            "stt": project.lug_stt or 0,
            "code": project.lug_code or "—",
            "name": project._lug_project_title(),
            "store_name": self._lug_store_name(project),
            # Nhãn NEW đỏ: dự án mới tạo trong 5 ngày gần nhất, quá 5 ngày thì tự ẩn.
            "is_new": bool(
                project.create_date
                and fields.Datetime.now() - project.create_date < timedelta(days=5)
            ),
            "budget_cost": project.lug_budget_cost or 0,
            "target": project.lug_target or 0,
            "finance": self._lug_finance(project),
            "type": self._lug_type_chip(project.lug_type_id),
            "date_start": self._lug_fmt_date(project.date_start),
            "deadline": deadline.get("date"),
            "deadline_late": deadline.get("late"),
            "deadline_state": deadline.get("state"),
            "deadline_badge": deadline.get("label"),
            "created": self._lug_fmt_date(project.create_date),
            "plan_deadline": self._lug_fmt_date(project.lug_deadline),
            "date_end": self._lug_fmt_date(project.date),
            "project_timeleft": self._lug_project_timeleft_badge(project, today=today),
            "urgent": project.lug_priority == "high",
            "manager": manager,
            "leader_names": leader_names,
            "assignees": assignees,
            "contract_files": contract_files,
            "phase": self._lug_phase_tracker(project),
            "status": status_key,
            "status_label": self._LUG_WF_LABELS.get(wf, wf),
            "progress_pct": progress_pct,
            "progress_tone": progress_tone,
            "total_expense": project.lug_total_expense or 0.0,
            "expense_count": project.lug_expense_count or 0,
            "timeleft": self._lug_project_timeleft_meta(project, today=today),
            "trash_days": trash_days,
            "trash_left": trash_left,
        }

    @api.model
    def get_lug_project_list_meta(self):
        types = self.env["lug.project.type"].search([], order="sequence, name")
        projects = self.search(_PROJECT_DOMAIN)
        # Bộ lọc Trưởng dự án: người trong ô Trưởng dự án + người quản lý của dự án cũ chưa có.
        managers = (projects.mapped("lug_pic_ids") | projects.filtered(lambda p: not p.lug_pic_ids).mapped("user_id")).filtered(lambda user: user)
        return {
            "types": [{"id": rec.id, "name": rec.name} for rec in types],
            "managers": [
                {"id": user.id, "name": user.name}
                for user in managers.sorted(lambda user: (user.name or "").lower())
            ],
            "statuses": [{"key": key, "label": label} for key, label in self._LUG_WF_FILTERS],
            "can_delete": self.env.user.has_group("base.group_system"),
        }

    @api.model
    def get_lug_project_list_data(
        self,
        search="",
        offset=0,
        limit=50,
        priority=None,
        type_id=None,
        status=None,
        manager_id=None,
        date_preset=None,
        date_field="deadline",
        date_from=None,
        date_to=None,
        archived=False,
        overdue=False,
    ):
        """Paginated project rows for the custom list UI."""
        today = fields.Date.context_today(self)
        archived = bool(archived)
        overdue = bool(overdue)
        domain = self._lug_list_domain(
            search=search,
            priority=priority,
            type_id=type_id,
            status=status,
            manager_id=manager_id,
            date_preset=date_preset,
            date_field=date_field,
            date_from=date_from,
            date_to=date_to,
            archived=archived,
            overdue=overdue,
        )
        Project = self.with_context(active_test=not archived)
        total = Project.search_count(domain)
        try:
            offset = max(0, int(offset or 0))
            limit = max(1, min(200, int(limit or 50)))
        except (TypeError, ValueError):
            offset, limit = 0, 50
        projects = Project.search(domain, order="lug_stt, id", offset=offset, limit=limit)
        rows = []
        for index, rec in enumerate(projects):
            row = self._lug_serialize_project_row(rec, today=today)
            row["stt"] = offset + index + 1
            rows.append(row)
        return {
            "total": total,
            "offset": offset,
            "limit": limit,
            "rows": rows,
        }

    @api.model
    def export_lug_project_list_xlsx(self, **params):
        import base64
        import io

        try:
            import xlsxwriter
        except ImportError as exc:
            raise UserError("Thiếu thư viện xlsxwriter. Cài đặt: pip install xlsxwriter") from exc

        domain = self._lug_list_domain(
            search=params.get("search") or "",
            priority=params.get("priority"),
            type_id=params.get("type_id"),
            status=params.get("status"),
            manager_id=params.get("manager_id"),
            date_preset=params.get("date_preset"),
            date_field=params.get("date_field") or "deadline",
            date_from=params.get("date_from"),
            date_to=params.get("date_to"),
            ids=params.get("ids"),
            archived=bool(params.get("archived")),
            overdue=bool(params.get("overdue")),
        )
        archived = bool(params.get("archived"))
        projects = self.with_context(active_test=not archived).search(domain, order="lug_stt, id", limit=5000)
        today = fields.Date.context_today(self)
        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
        sheet = workbook.add_worksheet("Danh sach du an")
        header_fmt = workbook.add_format({
            "bold": True,
            "bg_color": "#475569",
            "font_color": "#FFFFFF",
            "border": 1,
            "align": "center",
            "valign": "vcenter",
        })
        cell_fmt = workbook.add_format({"border": 1, "valign": "vcenter"})
        headers = [
            "STT", "Mã dự án", "Cửa hàng / Dự án", "Loại", "Bắt đầu", "Deadline",
            "Cảnh báo hạn", "Độ ưu tiên", "Trưởng DA", "Phụ trách", "Giai đoạn",
            "Trạng thái", "Tiến độ (%)", "Chi phí", "File hợp đồng",
        ]
        widths = [6, 16, 28, 16, 14, 14, 16, 12, 22, 28, 28, 14, 12, 16, 32]
        for col, title in enumerate(headers):
            sheet.write(0, col, title, header_fmt)
            sheet.set_column(col, col, widths[col])
        for index, project in enumerate(projects, 1):
            row = self._lug_serialize_project_row(project, today=today)
            assignees = ", ".join(user.get("name") or "" for user in (row["assignees"].get("users") or []))
            extra = row["assignees"].get("extra") or 0
            if extra:
                assignees = ("%s +%s" % (assignees, extra)).strip(" ,")
            contract_str = ", ".join(f.get("name") or "" for f in (row.get("contract_files") or []))
            values = [
                index,
                row["code"],
                row["name"],
                (row["type"] or {}).get("label") or "",
                row["date_start"] or "",
                row["deadline"] or "",
                row.get("deadline_badge") or "",
                "Gấp" if row.get("urgent") else "Không gấp",
                (row["manager"] or {}).get("name") or "",
                assignees,
                (row.get("phase") or {}).get("label") or "",
                row.get("status_label") or "",
                row.get("progress_pct") or 0,
                row.get("total_expense") or 0.0,
                contract_str,
            ]
            for col, value in enumerate(values):
                sheet.write(index, col, value, cell_fmt)
        workbook.close()
        return {
            "filename": "danh_sach_du_an.xlsx",
            "file_base64": base64.b64encode(buffer.getvalue()).decode(),
        }

    @api.model
    def export_lug_overview_xlsx(self, period="month", type_id=False):
        """Xuất báo cáo tổng quan dashboard."""
        import base64
        import io

        try:
            import xlsxwriter
        except ImportError as exc:
            raise UserError("Thiếu thư viện xlsxwriter. Cài đặt: pip install xlsxwriter") from exc

        data = self._get_lug_dashboard(period=period, type_id=type_id)
        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
        header_fmt = workbook.add_format({
            "bold": True,
            "bg_color": "#5b21b6",
            "font_color": "#FFFFFF",
            "border": 1,
        })
        cell_fmt = workbook.add_format({"border": 1})

        kpi_sheet = workbook.add_worksheet("KPI")
        kpi_sheet.write_row(0, 0, ["Chỉ số", "Giá trị", "Ghi chú"], header_fmt)
        for index, kpi in enumerate(data.get("kpis") or [], 1):
            kpi_sheet.write_row(
                index,
                0,
                [kpi.get("label") or "", kpi.get("value") or 0, kpi.get("hint") or ""],
                cell_fmt,
            )
        kpi_sheet.set_column(0, 0, 28)
        kpi_sheet.set_column(1, 1, 12)
        kpi_sheet.set_column(2, 2, 36)

        staff_sheet = workbook.add_worksheet("Nhan su")
        staff_sheet.write_row(0, 0, ["Nhân sự", "Số dự án"], header_fmt)
        for index, row in enumerate(data.get("staff_load") or [], 1):
            staff_sheet.write_row(index, 0, [row.get("name") or "", row.get("value") or 0], cell_fmt)
        staff_sheet.set_column(0, 0, 28)
        staff_sheet.set_column(1, 1, 12)

        cost_sheet = workbook.add_worksheet("Chi phi")
        cost_sheet.write_row(0, 0, ["Dự án", "Chi phí (Triệu VNĐ)"], header_fmt)
        for index, row in enumerate(data.get("cost_top") or [], 1):
            cost_sheet.write_row(index, 0, [row.get("name") or "", row.get("value") or 0], cell_fmt)
        cost_sheet.set_column(0, 0, 32)
        cost_sheet.set_column(1, 1, 18)

        trend_sheet = workbook.add_worksheet("Xu huong")
        trend_sheet.write_row(0, 0, ["Tháng", "Mới tạo", "Hoàn thành"], header_fmt)
        for index, row in enumerate(data.get("months") or [], 1):
            trend_sheet.write_row(
                index,
                0,
                [row.get("label") or "", row.get("created") or 0, row.get("done") or 0],
                cell_fmt,
            )

        workbook.close()
        period_label = {"month": "thang", "quarter": "quy", "year": "nam"}.get(period or "month", "thang")
        return {
            "filename": "bao_cao_tong_quan_%s.xlsx" % period_label,
            "file_base64": base64.b64encode(buffer.getvalue()).decode(),
        }

    @api.model
    def export_lug_timeline_xlsx(self, project_ids=None):
        """Xuất báo cáo tiến độ thi công nhiều dự án theo mẫu sheet BA RIA + BDUONG."""
        import base64
        import calendar
        import io
        import re

        try:
            import xlsxwriter
        except ImportError as exc:
            raise UserError("Thiếu thư viện xlsxwriter. Cài đặt: pip install xlsxwriter") from exc

        if isinstance(project_ids, (int, str)):
            project_ids = [int(project_ids)]
        elif project_ids:
            project_ids = [int(p) for p in project_ids if p]

        if project_ids:
            projects = self.browse(project_ids).filtered(lambda p: p.exists())
        else:
            projects = self.search([("active", "=", True)], order="lug_stt, id")

        if not projects:
            raise UserError("Vui lòng chọn ít nhất 1 dự án để xuất báo cáo.")

        buffer = io.BytesIO()
        workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})

        fmt_title = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 14,
            "bold": True,
            "valign": "vcenter",
        })
        fmt_month = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 10,
            "bold": True,
            "align": "center",
            "valign": "vcenter",
            "border": 1,
            "bg_color": "#EFEFEF",
        })
        fmt_dow = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 9,
            "bold": True,
            "align": "center",
            "valign": "vcenter",
            "border": 1,
            "bg_color": "#EFEFEF",
        })
        fmt_dow_sunday = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 9,
            "bold": True,
            "align": "center",
            "valign": "vcenter",
            "border": 1,
            "bg_color": "#FFFF00",
        })
        fmt_header_col = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 10,
            "bold": True,
            "align": "center",
            "valign": "vcenter",
            "text_wrap": True,
            "border": 1,
            "bg_color": "#EFEFEF",
        })
        fmt_header_day = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 9,
            "bold": True,
            "align": "center",
            "valign": "vcenter",
            "border": 1,
            "bg_color": "#EFEFEF",
        })
        fmt_header_day_sunday = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 9,
            "bold": True,
            "align": "center",
            "valign": "vcenter",
            "border": 1,
            "bg_color": "#FFFF00",
        })

        fmt_stage = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 10,
            "bold": True,
            "valign": "vcenter",
            "border": 1,
            "bg_color": "#CCCCCC",
        })
        fmt_stage_center = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 10,
            "bold": True,
            "align": "center",
            "valign": "vcenter",
            "border": 1,
            "bg_color": "#CCCCCC",
        })
        fmt_stage_pct = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 10,
            "bold": True,
            "align": "center",
            "valign": "vcenter",
            "num_format": "0%",
            "border": 1,
            "bg_color": "#CCCCCC",
        })

        fmt_task_text = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 10,
            "valign": "vcenter",
            "border": 1,
        })
        fmt_task_center = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 10,
            "align": "center",
            "valign": "vcenter",
            "border": 1,
        })
        fmt_task_pct = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 10,
            "align": "center",
            "valign": "vcenter",
            "num_format": "0%",
            "border": 1,
        })

        fmt_timeline_x = workbook.add_format({
            "font_name": "Roboto",
            "font_size": 10,
            "bold": True,
            "align": "center",
            "valign": "vcenter",
            "border": 1,
        })
        fmt_timeline_sunday = workbook.add_format({
            "border": 1,
            "bg_color": "#FFFF00",
        })
        fmt_timeline_empty = workbook.add_format({
            "border": 1,
        })

        DOW_VI = {0: "T2", 1: "T3", 2: "T4", 3: "T5", 4: "T6", 5: "T7", 6: "CN"}

        def sanitize_sheet_name(name, existing):
            clean = re.sub(r'[\\/:*?\[\]]', '-', str(name or "Dự án")).strip()
            clean = re.sub(r'\s+', ' ', clean)[:31].strip() or "Dự án"
            base = clean[:27]
            candidate = clean
            cnt = 1
            while candidate.lower() in existing:
                candidate = f"{base}-{cnt}"[:31]
                cnt += 1
            existing.add(candidate.lower())
            return candidate

        used_sheets = set()
        today = fields.Date.context_today(self)

        for project in projects:
            sheet_title = sanitize_sheet_name(project.name, used_sheets)
            sheet = workbook.add_worksheet(sheet_title)

            stage_lines = project.stage_line_ids.sorted(key=lambda s: (s.sequence, s.id))
            all_tasks = stage_lines.mapped("task_ids").sorted(key=lambda t: (t.sequence, t.id))

            valid_dates = []
            for t in all_tasks:
                s_date = t.execution_date or t.deadline
                e_date = t.deadline or t.execution_date
                if s_date:
                    valid_dates.append(fields.Date.to_date(s_date))
                if e_date:
                    valid_dates.append(fields.Date.to_date(e_date))

            if not valid_dates and project.date_start:
                valid_dates.append(fields.Date.to_date(project.date_start))
            if not valid_dates and project.date_end:
                valid_dates.append(fields.Date.to_date(project.date_end))

            if valid_dates:
                min_date = min(valid_dates)
                max_date = max(valid_dates)
                if min_date > max_date:
                    min_date, max_date = max_date, min_date
            else:
                min_date = today.replace(day=1)
                _, last_day = calendar.monthrange(today.year, today.month)
                max_date = today.replace(day=last_day)

            if (max_date - min_date).days > 365:
                max_date = min_date + timedelta(days=365)

            total_days = (max_date - min_date).days + 1
            day_list = [min_date + timedelta(days=i) for i in range(total_days)]

            # Chiều rộng cột
            sheet.set_column(0, 0, 3)
            sheet.set_column(1, 1, 8)
            sheet.set_column(2, 2, 38)
            sheet.set_column(3, 3, 26)
            sheet.set_column(4, 4, 13)
            sheet.set_column(5, 5, 13)
            sheet.set_column(6, 6, 10)
            sheet.set_column(7, 7, 14)

            start_timeline_col = 8
            for col_idx in range(start_timeline_col, start_timeline_col + total_days):
                sheet.set_column(col_idx, col_idx, 4.5)

            # Row 0: Tiêu đề
            proj_title = f"TIMELINE THI CÔNG - {str(project.name or '').upper()}"
            sheet.write(0, 1, proj_title, fmt_title)
            sheet.set_row(0, 24)

            # Row 1: Nhóm tháng
            sheet.set_row(1, 20)
            month_groups = []
            cur_month = None
            start_m_col = None
            for idx, d in enumerate(day_list):
                c = start_timeline_col + idx
                m_label = f"THÁNG {d.month:02d}"
                if m_label != cur_month:
                    if cur_month is not None:
                        month_groups.append((cur_month, start_m_col, c - 1))
                    cur_month = m_label
                    start_m_col = c
            if cur_month is not None:
                month_groups.append((cur_month, start_m_col, start_timeline_col + total_days - 1))

            for m_label, s_col, e_col in month_groups:
                if s_col == e_col:
                    sheet.write(1, s_col, m_label, fmt_month)
                else:
                    sheet.merge_range(1, s_col, 1, e_col, m_label, fmt_month)

            # Row 2: Thứ trong tuần
            sheet.set_row(2, 18)
            for idx, d in enumerate(day_list):
                c = start_timeline_col + idx
                dow = d.weekday()
                dow_label = DOW_VI.get(dow, "")
                sheet.write(2, c, dow_label, fmt_dow_sunday if dow == 6 else fmt_dow)

            # Row 3: Header cột & ngày
            sheet.set_row(3, 30)
            sheet.write(3, 1, "STT", fmt_header_col)
            sheet.write(3, 2, "TIÊU ĐỀ CÔNG VIỆC", fmt_header_col)
            sheet.write(3, 3, "NGƯỜI \nPHỤ TRÁCH \nCÔNG VIỆC", fmt_header_col)
            sheet.write(3, 4, "NGÀY BẮT \nĐẦU", fmt_header_col)
            sheet.write(3, 5, "NGÀY ĐẾN \nHẠN", fmt_header_col)
            sheet.write(3, 6, "THỜI \nGIAN", fmt_header_col)
            sheet.write(3, 7, "% CÔNG VIỆC \nHOÀN THÀNH", fmt_header_col)

            for idx, d in enumerate(day_list):
                c = start_timeline_col + idx
                is_sun = (d.weekday() == 6)
                sheet.write(3, c, d.day, fmt_header_day_sunday if is_sun else fmt_header_day)

            # Dữ liệu Giai đoạn & Công việc
            current_row = 4
            stage_counter = 1
            for stage in stage_lines:
                tasks = stage.task_ids.sorted(key=lambda t: (t.sequence, t.id))
                pct_map = {"done": 1.0, "in_progress": 0.5, "draft": 0.0}
                if tasks:
                    stage_pct = sum(pct_map.get(t.state, 0.0) for t in tasks) / len(tasks)
                else:
                    stage_pct = 0.0

                stage_label = lug_roman(stage_counter)
                stage_name = stage.name or f"GIAI ĐOẠN {lug_roman(stage_counter)}"

                sheet.set_row(current_row, 20)
                sheet.write(current_row, 1, stage_label, fmt_stage_center)
                sheet.write(current_row, 2, stage_name, fmt_stage)
                sheet.write(current_row, 3, "", fmt_stage)
                sheet.write(current_row, 4, "", fmt_stage)
                sheet.write(current_row, 5, "", fmt_stage)
                sheet.write(current_row, 6, "", fmt_stage)
                sheet.write(current_row, 7, stage_pct, fmt_stage_pct)

                for idx in range(total_days):
                    c = start_timeline_col + idx
                    sheet.write(current_row, c, "", fmt_stage)

                current_row += 1

                task_counter = 1
                for task in tasks:
                    t_stt = task.stt or f"{stage_counter}.{task_counter}"
                    t_name = task.name or ""
                    t_assignee = task.user_display or ", ".join(task.user_ids.mapped("name")) or ""
                    s_d = fields.Date.to_date(task.execution_date or task.deadline)
                    e_d = fields.Date.to_date(task.deadline or task.execution_date)
                    if s_d and e_d and s_d > e_d:
                        s_d, e_d = e_d, s_d

                    duration = ((e_d - s_d).days + 1) if (s_d and e_d) else ""
                    t_pct = pct_map.get(task.state, 0.0)

                    sheet.set_row(current_row, 18)
                    sheet.write(current_row, 1, t_stt, fmt_task_center)
                    sheet.write(current_row, 2, t_name, fmt_task_text)
                    sheet.write(current_row, 3, t_assignee, fmt_task_text)
                    sheet.write(current_row, 4, s_d.strftime("%d/%m/%Y") if s_d else "", fmt_task_center)
                    sheet.write(current_row, 5, e_d.strftime("%d/%m/%Y") if e_d else "", fmt_task_center)
                    sheet.write(current_row, 6, duration, fmt_task_center)
                    sheet.write(current_row, 7, t_pct, fmt_task_pct)

                    for idx, d in enumerate(day_list):
                        c = start_timeline_col + idx
                        dow = d.weekday()
                        in_range = (s_d and e_d and s_d <= d <= e_d)
                        if in_range:
                            sheet.write(current_row, c, "X", fmt_timeline_x)
                        elif dow == 6:
                            sheet.write(current_row, c, "", fmt_timeline_sunday)
                        else:
                            sheet.write(current_row, c, "", fmt_timeline_empty)

                    current_row += 1
                    task_counter += 1

                stage_counter += 1

            if not stage_lines:
                sheet.write(current_row, 1, "", fmt_task_center)
                sheet.write(current_row, 2, "Chưa có giai đoạn / công việc cho dự án này.", fmt_task_text)
                for c in range(3, start_timeline_col + total_days):
                    sheet.write(current_row, c, "", fmt_task_center)

        workbook.close()
        filename = f"bao_cao_tien_do_thi_cong_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
        return {
            "filename": filename,
            "file_base64": base64.b64encode(buffer.getvalue()).decode(),
        }

    _LUG_REPORT_SEGMENTS = (
        ("done", "Hoàn thành", "#16a34a"),
        ("progress", "Đang làm", "#2563eb"),
        ("todo", "Chưa bắt đầu", "#94a3b8"),
        ("late", "Trễ hạn", "#dc2626"),
    )
    _LUG_REPORT_STATUS_COLORS = {
        "progress": "#2563eb",
        "pause": "#f59e0b",
        "done": "#16a34a",
        "cancel": "#64748b",
    }

    @api.model
    def get_lug_project_report(self, type_id=False, status=False):
        """Báo cáo tổng thể: biểu đồ tròn công việc theo từng dự án."""
        today = fields.Date.context_today(self)
        domain = self._lug_list_domain(type_id=type_id, status=status or None)
        projects = self.search(domain, order="lug_stt, id")
        rows = []
        totals = {key: 0 for key, _label, _color in self._LUG_REPORT_SEGMENTS}
        status_counts = defaultdict(int)
        for project in projects:
            counts = {key: 0 for key in totals}
            for task in project.stage_line_ids.task_ids:
                if task.state == "done":
                    counts["done"] += 1
                elif task.deadline and task.deadline < today:
                    counts["late"] += 1
                elif task.state == "in_progress":
                    counts["progress"] += 1
                else:
                    counts["todo"] += 1
            for key, value in counts.items():
                totals[key] += value
            base = self._lug_serialize_project_row(project, today=today)
            status_counts[base["status"]] += 1
            total = sum(counts.values())
            rows.append({
                "id": project.id,
                "code": base["code"],
                "name": base["name"],
                "type": base["type"],
                "manager_name": (base["manager"] or {}).get("name") or "—",
                "store_name": base["store_name"],
                "is_new": base["is_new"],
                "date_start": self._lug_fmt_date(project.date_start) if project.date_start else "",
                "date_end": self._lug_fmt_date(project.date) if project.date else "",
                "status": base["status"],
                "status_label": base["status_label"],
                "deadline_badge": base["deadline_badge"] or "Chưa đặt hạn",
                "deadline_state": base["deadline_state"] or "none",
                "progress_pct": base["progress_pct"],
                "total": total,
                "done_pct": round(counts["done"] * 100.0 / total) if total else 0,
                "segments": [
                    {"key": key, "label": label, "color": color, "value": counts[key]}
                    for key, label, color in self._LUG_REPORT_SEGMENTS
                ],
            })
        status_labels = {"progress": "Đang làm", "pause": "Tạm dừng", "done": "Hoàn thành", "cancel": "Hủy"}
        return {
            "rows": rows,
            "project_count": len(rows),
            "task_total": sum(totals.values()),
            "task_segments": [
                {"key": key, "label": label, "color": color, "value": totals[key]}
                for key, label, color in self._LUG_REPORT_SEGMENTS
            ],
            "status_segments": [
                {"key": key, "label": label, "color": self._LUG_REPORT_STATUS_COLORS[key],
                 "value": status_counts.get(key, 0)}
                for key, label in status_labels.items()
            ],
            "types": [
                {"id": rec.id, "name": rec.name}
                for rec in self.env["lug.project.type"].search([], order="sequence, name")
            ],
            "statuses": [{"key": key, "label": label} for key, label in self._LUG_WF_FILTERS],
        }

    @api.model
    def get_lug_project_list_detail(self, project_id):
        """Expanded row payload: project info + staged tasks."""
        project = self.with_context(active_test=False).browse(int(project_id)).exists()
        if not project or project.is_template:
            return False
        today = fields.Date.context_today(self)
        docs = project.lug_attachment_ids.filtered(
            lambda att: (att.name or "").lower().endswith(
                (".pdf", ".doc", ".docx", ".xls", ".xlsx")
            )
        )
        attachment = docs.sorted("id", reverse=True)[:1] or project.lug_attachment_ids[:1]
        tasks = project.stage_line_ids.task_ids
        done_count = len(tasks.filtered(lambda t: t.state == "done"))
        total_count = len(tasks)
        stages = []
        can_image = self.env["project.stage.task"]._lug_can_set_image()
        img_full = self.env.su or self.env["lug.project.app.perm"]._is_full()
        for index, stage in enumerate(
            project.stage_line_ids.sorted(lambda rec: (rec.sequence or 0, rec.id or 0)),
            1,
        ):
            tone = self._LUG_PHASE_TONES[(index - 1) % len(self._LUG_PHASE_TONES)]
            stage_name = lug_stage_label(stage.name, index)
            stage_tasks = []
            for task in stage.task_ids.sorted(lambda rec: (rec.sequence or 0, rec.id or 0)):
                tl = self._lug_task_timeleft_meta(task, today=today)
                state = task.state or "draft"
                stage_tasks.append(
                    {
                        "id": task.id,
                        "stt": task.stt or "%s.%s" % (index, len(stage_tasks) + 1),
                        "name": task.name or "—",
                        "assignees": task.user_display or "—",
                        "supervisors": task.supervisor_display or False,
                        "deadline": self._lug_fmt_date(task.deadline),
                        "result": (task.notes or "")[:120] or "—",
                        "state": state,
                        "state_label": self._LUG_TASK_STATE_LABELS.get(state, state),
                        "timeleft": tl,
                        "notes": task.notes or "",
                        "percent": task._lug_effective_percent(),
                        "result": task.lug_result or 0,
                        "cost": task.cost or 0,
                        "cost_kind": task.lug_cost_kind or False,
                        **task._lug_image_urls(),
                        "can_image": task._lug_image_editable(can_image, img_full),
                        "violations": task._lug_violation_refs(),
                    }
                )
            stages.append(
                {
                    "id": stage.id,
                    "phase_no": index,
                    "phase_label": stage_name,
                    "phase_tone": tone,
                    "tasks": stage_tasks,
                }
            )
        tl = self._lug_project_timeleft_meta(project, today=today)
        wf = project.lug_workflow_state or "todo"
        type_chip = self._lug_type_chip(project.lug_type_id)
        assignees = self._lug_assignee_chips(project)
        return {
            "id": project.id,
            "code": project.lug_code or "—",
            "name": project._lug_project_title(),
            "type": type_chip,
            "type_label": type_chip.get("label") or "—",
            "type_id": project.lug_type_id.id if project.lug_type_id else False,
            "manager": self._lug_user_chip(project.user_id),
            "assignees": assignees,
            "assignees_label": self._lug_project_assignees_label(project),
            "pdf_name": attachment.name if attachment else False,
            "pdf_id": attachment.id if attachment else False,
            "date_start": self._lug_fmt_date(project.date_start),
            "deadline": self._lug_fmt_date(project.lug_deadline or project.date),
            "date_end": self._lug_fmt_date(project.date),
            "supply_date": self._lug_fmt_date(project.lug_supply_date),
            "timeleft": tl,
            "workflow_state": "cancel" if wf in ("cancel", "closed") else ("progress" if wf in ("todo", "progress") else wf),
            "progress_pct": project.lug_progress_pct or 0,
            "progress_done": done_count,
            "progress_total": total_count,
            "stages": stages,
        }

    def lug_set_workflow_state(self, state):
        self.ensure_one()
        allowed = set(self._LUG_WF_LABELS)
        if state not in allowed:
            return False
        self.write({"lug_workflow_state": state})
        return True

    @api.model
    def lug_toggle_stage_task_done(self, task_id, is_done=None, new_state=None):
        task = self.env["project.stage.task"].browse(int(task_id)).exists()
        if not task:
            return False
        return task.lug_toggle_done(is_done=is_done, new_state=new_state)

    @api.model
    def _lug_project_access_groups(self):
        return (
            self.env.ref("project.group_project_user"),
            self.env.ref("project.group_project_manager"),
        )

    @api.model
    def _lug_user_group_ids(self, user):
        """Odoo 19: res.users.group_ids (all_group_ids = + implied)."""
        if "all_group_ids" in user._fields:
            return user.all_group_ids
        if "group_ids" in user._fields:
            return user.group_ids
        return user.groups_id  # older Odoo

    @api.model
    def _lug_can_edit_project_access(self):
        """Administrator / Settings / Project Manager can edit access."""
        user = self.env.user
        return bool(
            user.has_group("base.group_system")
            or user.has_group("base.group_erp_manager")
            or user.has_group("project.group_project_manager")
        )

    @api.model
    def _lug_user_access_payload(self, user, role):
        return {
            "id": user.id,
            "name": user.name or "",
            "login": user.login or "",
            "role": role,
            "initial": (user.name or "U")[:1].upper(),
        }

    @api.model
    def get_lug_project_access_data(self):
        """Members of native Project User / Manager groups (no custom ACL)."""
        g_user, g_mgr = self._lug_project_access_groups()
        Users = self.env["res.users"].sudo()
        internal = Users.search(
            [("share", "=", False), ("active", "=", True)], order="name, login"
        )
        managers = internal.filtered(lambda u: g_mgr in self._lug_user_group_ids(u))
        users_only = internal.filtered(
            lambda u: g_user in self._lug_user_group_ids(u)
            and g_mgr not in self._lug_user_group_ids(u)
        )
        assigned_ids = set(managers.ids) | set(users_only.ids)
        candidates = [
            self._lug_user_access_payload(user, "none")
            for user in internal
            if user.id not in assigned_ids
        ]
        return {
            "can_edit": self._lug_can_edit_project_access(),
            "note": (
                "Phân quyền dùng nhóm Project chuẩn của Odoo "
                "(User / Administrator). Quản trị viên hệ thống luôn có quyền cao nhất."
            ),
            "roles": [
                {
                    "key": "manager",
                    "label": "Quản lý dự án",
                    "hint": "Project / Administrator — cấu hình & toàn quyền dự án",
                    "users": [
                        self._lug_user_access_payload(user, "manager")
                        for user in managers
                    ],
                },
                {
                    "key": "user",
                    "label": "Người dùng dự án",
                    "hint": "Project / User — xem và làm việc trên dự án được giao",
                    "users": [
                        self._lug_user_access_payload(user, "user")
                        for user in users_only
                    ],
                },
            ],
            "candidates": candidates,
        }

    @api.model
    def lug_set_project_access_role(self, user_id, role):
        """Assign native Project group membership. role: manager|user|none."""
        if not self._lug_can_edit_project_access():
            raise UserError(
                "Chỉ Quản lý dự án hoặc Quản trị viên mới được đổi phân quyền."
            )
        if role not in ("manager", "user", "none"):
            raise UserError("Vai trò không hợp lệ.")
        user = self.env["res.users"].sudo().browse(int(user_id or 0))
        if not user.exists() or user.share:
            raise UserError("Không tìm thấy người dùng nội bộ.")
        # Never demote Settings / System administrators from Project Manager.
        admin_user = self.env.ref("base.user_admin", raise_if_not_found=False)
        if role != "manager" and (
            user.has_group("base.group_system")
            or (admin_user and user.id == admin_user.id)
        ):
            raise UserError(
                "Không thể hạ quyền tài khoản Quản trị viên hệ thống (Administrator)."
            )
        g_user, g_mgr = self._lug_project_access_groups()
        commands = [(3, g_mgr.id), (3, g_user.id)]
        if role == "manager":
            commands = [(4, g_user.id), (4, g_mgr.id)]
        elif role == "user":
            commands = [(3, g_mgr.id), (4, g_user.id)]
        # Odoo 19 field is group_ids (not groups_id).
        group_field = "group_ids" if "group_ids" in user._fields else "groups_id"
        user.write({group_field: commands})
        return self.get_lug_project_access_data()
