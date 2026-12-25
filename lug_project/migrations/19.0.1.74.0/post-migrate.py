# -*- coding: utf-8 -*-
"""Loại dự án EVENT tự điền giai đoạn, công việc và người phụ trách mẫu."""


def migrate(cr, version):
    cr.execute("UPDATE lug_project_type SET auto_fill_tasks = TRUE WHERE UPPER(code) = 'EVENT'")
