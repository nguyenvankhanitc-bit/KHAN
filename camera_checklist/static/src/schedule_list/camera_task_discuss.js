/** @odoo-module **/
// Cột "Thảo luận" của Danh sách lịch check: mở khung chat của công việc giao (giống Quản lý công việc)

import { Component, onMounted, onWillUnmount, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

export class CameraTaskChatPanel extends Component {
    static template = "camera_checklist.TaskChatPanel";
    static props = ["taskId", "taskName", "close"];

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.busService = useService("bus_service");
        this.bodyRef = useRef("chatBody");
        this.state = useState({
            loading: true,
            sending: false,
            draft: "",
            messages: [],
            taskName: this.props.taskName || "",
            assigneeName: "",
        });
        this._busCb = (payload) => {
            if (Number(payload?.task_id) === this.props.taskId) {
                this.load();
            }
        };
        onMounted(() => {
            this.busService.subscribe("daily_task/discussion", this._busCb);
            this.load();
        });
        onWillUnmount(() => this.busService.unsubscribe("daily_task/discussion", this._busCb));
    }

    _apply(data) {
        this.state.taskName = data.task_name || this.state.taskName;
        this.state.assigneeName = data.assignee_name ? `Nhân viên: ${data.assignee_name}` : "";
        this.state.messages = data.messages || [];
        requestAnimationFrame(() => {
            const el = this.bodyRef.el;
            if (el) {
                el.scrollTop = el.scrollHeight;
            }
        });
    }

    async load() {
        try {
            this._apply(await this.orm.call("daily.task", "get_task_discussion", [this.props.taskId]));
        } catch (e) {
            this.notification.add(e?.data?.message || "Không mở được thảo luận.", { type: "danger" });
            this.props.close();
        } finally {
            this.state.loading = false;
        }
    }

    onKeydown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            this.send();
        }
    }

    async send() {
        const text = (this.state.draft || "").trim();
        if (!text || this.state.sending) {
            return;
        }
        this.state.sending = true;
        try {
            const data = await this.orm.call("daily.task", "post_task_discussion", [this.props.taskId, text]);
            this.state.draft = "";
            this._apply(data);
        } catch (e) {
            this.notification.add(e?.data?.message || "Không gửi được tin nhắn.", { type: "danger" });
        } finally {
            this.state.sending = false;
        }
    }
}

export class CameraTaskDiscussField extends Component {
    static template = "camera_checklist.TaskDiscussField";
    static props = { ...standardFieldProps };

    setup() {
        this.overlay = useService("overlay");
    }

    get task() {
        const value = this.props.record.data[this.props.name];
        return value ? { id: value.id, name: value.display_name } : false;
    }

    open(ev) {
        ev.stopPropagation();
        const task = this.task;
        if (!task) {
            return;
        }
        if (this._remove) {
            this._remove();
        }
        this._remove = this.overlay.add(CameraTaskChatPanel, {
            taskId: task.id,
            taskName: task.name || "",
            close: () => this._remove && this._remove(),
        });
    }
}

registry.category("fields").add("camera_task_discuss", {
    component: CameraTaskDiscussField,
    supportedTypes: ["many2one"],
});
