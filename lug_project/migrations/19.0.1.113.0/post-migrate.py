# -*- coding: utf-8 -*-
"""% hoàn thành công việc giai đoạn: điền theo trạng thái (Hoàn thành 100, Đang làm 50, còn lại 0)."""


def migrate(cr, version):
    cr.execute(
        """
        UPDATE project_stage_task
           SET lug_percent = CASE state WHEN 'done' THEN 100 WHEN 'in_progress' THEN 50 ELSE 0 END
         WHERE lug_percent IS NULL
            OR (state = 'done' AND lug_percent <> 100)
            OR (state = 'draft' AND lug_percent <> 0)
            OR (state = 'in_progress' AND (lug_percent < 1 OR lug_percent > 99))
        """
    )
