# -*- coding: utf-8 -*-
"""Người phụ trách chọn được nhiều user: đưa người phụ trách cũ vào lug_pic_ids."""


def migrate(cr, version):
    cr.execute(
        """
        INSERT INTO lug_project_pic_rel (project_id, user_id)
        SELECT id, lug_pic_id
          FROM project_project
         WHERE lug_pic_id IS NOT NULL
        ON CONFLICT DO NOTHING
        """
    )
