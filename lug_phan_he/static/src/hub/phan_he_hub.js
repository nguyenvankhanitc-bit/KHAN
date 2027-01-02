/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import {
    Component,
    onError,
    onMounted,
    onWillStart,
    onWillUnmount,
    useState,
    useSubEnv,
} from "@odoo/owl";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { View, getDefaultConfig } from "@web/views/view";
import { PhanHePermRules } from "../perm_matrix/phan_he_perm_rules";

const SIDEBAR_WIDTH_KEY = "lug_phan_he_hub_sidebar_width";
const SIDEBAR_COLLAPSED_KEY = "lug_phan_he_hub_sidebar_collapsed";
const SIDEBAR_WIDTH_DEFAULT = 250;
const SIDEBAR_WIDTH_MIN = 200;
const SIDEBAR_WIDTH_MAX = 400;
const MOBILE_BREAKPOINT = 900;

const SERVICE_APPS = [
    {
        code: "internet",
        name: "Dịch vụ Internet",
        desc: "Đường truyền, hợp đồng, chi phí & thanh toán Internet",
        icon: "/lug_phan_he/static/description/icon_hub_internet.png",
        fa: "fa-globe",
        action: "lug_phan_he.action_phan_he_dashboard",
        enabled: true,
    },
    {
        code: "camera",
        name: "Dịch vụ Camera",
        desc: "Hệ thống camera cửa hàng & chi phí sửa chữa",
        icon: "/lug_phan_he/static/description/icon_hub_camera.png",
        fa: "fa-video-camera",
        action: "lug_phan_he.action_phan_he_dashboard_camera",
        enabled: true,
    },
    {
        code: "camera_checklist",
        rightCode: "camera_checklist",
        name: "Checklist Camera",
        desc: "Kiểm tra, giám sát hoạt động camera định kỳ",
        icon: "/lug_phan_he/static/description/icon_hub_camera.png",
        fa: "fa-check-square-o",
        action: "camera_checklist.action_camera_shell",
        enabled: true,
    },
    {
        code: "attendance",
        name: "Máy chấm công",
        desc: "Thiết bị chấm công, nhập liệu & thanh toán",
        icon: "/lug_phan_he/static/description/icon_hub_attendance.png",
        fa: "fa-mobile",
        action: "lug_phan_he.action_phan_he_dashboard_attendance",
        enabled: true,
    },
    {
        code: "server",
        name: "Máy chủ",
        desc: "Hạ tầng máy chủ, gia hạn & lịch thanh toán",
        icon: "/lug_phan_he/static/description/icon_hub_server.png",
        fa: "fa-server",
        action: "lug_phan_he.action_phan_he_dashboard_server",
        enabled: true,
    },
    {
        code: "linkq_nb",
        name: "LinkQ ERP",
        desc: "Quản lý lịch ca, nhân sự & vận hành LinkQ ERP",
        icon: "/lug_phan_he/static/description/icon_hub_erp.png",
        fa: "fa-link",
        action: "lug_phan_he.action_phan_he_dashboard_linkq_nb",
        enabled: true,
    },
];

const CONFIG_ITEMS = [
    {
        code: "provider",
        name: "Nhà cung cấp",
        fa: "fa-building",
        action: "lug_phan_he.action_phan_he_provider",
        resModel: "phan.he.provider",
        type: "list",
    },
    {
        code: "store",
        name: "Cửa hàng",
        fa: "fa-shopping-bag",
        action: "lug_phan_he.action_phan_he_store",
        resModel: "phan.he.store",
        type: "list",
        context: { search_default_filter_active: 1 },
    },
    {
        code: "config",
        name: "Cấu hình chung",
        fa: "fa-cog",
        action: "lug_phan_he.action_phan_he_mien",
        resModel: "phan.he.mien",
        type: "list",
    },
    {
        code: "access",
        name: "Phân quyền",
        fa: "fa-shield",
        action: "lug_phan_he.action_phan_he_module_access",
        resModel: "phan.he.module.access",
        type: "list",
        domain: [["code", "in", ["internet", "camera", "camera_checklist", "server", "linkq_nb"]]],
        // Ma trận Nhóm quyền (giống app Dự án) thay cho danh sách nhóm theo dịch vụ
        component: "perm_rules",
    },
];

function readStoredWidth() {
    try {
        const n = Number(window.localStorage.getItem(SIDEBAR_WIDTH_KEY));
        if (Number.isFinite(n) && n > 0) {
            return Math.min(SIDEBAR_WIDTH_MAX, Math.max(SIDEBAR_WIDTH_MIN, Math.round(n)));
        }
    } catch (_e) {
        /* ignore */
    }
    return SIDEBAR_WIDTH_DEFAULT;
}

function readStoredCollapsed() {
    try {
        return window.localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "1";
    } catch (_e) {
        return false;
    }
}

export class PhanHeHub extends Component {
    static template = "lug_phan_he.PhanHeHub";
    static components = { View, PhanHePermRules };
    static props = { ...standardActionServiceProps, "*": true };

    canSee(code) {
        const right = this.state?.rights?.[code];
        return Boolean(right && right.view);
    }

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        useSubEnv({ config: getDefaultConfig() });
        this.configItems = CONFIG_ITEMS;
        this._resizeDrag = null;

        const isMobile = typeof window !== "undefined" && window.innerWidth <= MOBILE_BREAKPOINT;

        this.state = useState({
            query: "",
            activeNav: "home",
            isMobile,
            sidebarWidth: readStoredWidth(),
            sidebarCollapsed: readStoredCollapsed(),
            mobileMenuOpen: false,
            resizing: false,
            viewKey: 1,
            viewError: "",
            companyName: "",
            companyLogoUrl: "/lug_app_center/static/src/img/sataco_logo.png",
            kpi: { total: 0, active: 0, expiring: 0, suspend: 0 },
            apps: SERVICE_APPS.filter((app) => app.enabled),
            cards: SERVICE_APPS.filter((app) => app.enabled),
            rights: {},
            showConfig: false,
            visibleConfig: [],
        });

        onError((err) => {
            console.error("PhanHeHub embedded view error:", err);
            this.state.viewError = err?.message || String(err);
        });

        onWillStart(async () => {
            await Promise.all([this.loadRights(), this.loadHubSummary()]);
        });

        this._onWindowResize = () => {
            const mobile = window.innerWidth <= MOBILE_BREAKPOINT;
            if (mobile !== this.state.isMobile) {
                this.state.isMobile = mobile;
                if (!mobile) {
                    this.state.mobileMenuOpen = false;
                }
            }
        };

        onMounted(() => {
            window.addEventListener("resize", this._onWindowResize);
        });

        onWillUnmount(() => {
            window.removeEventListener("resize", this._onWindowResize);
            this._stopSidebarResize();
        });
    }

    async loadHubSummary() {
        try {
            const info = await this.orm.call("phan.he.module.access", "get_hub_summary", []);
            if (info) {
                this.state.companyName = info.company_name || "";
                if (info.company_logo_url) {
                    this.state.companyLogoUrl = info.company_logo_url;
                }
                if (info.kpi) {
                    this.state.kpi = info.kpi;
                }
            }
        } catch (error) {
            console.error("PhanHeHub loadHubSummary error:", error);
        }
    }

    async loadRights() {
        try {
            const rights = await this.orm.call(
                "phan.he.module.access",
                "get_user_module_rights",
                []
            );
            this.state.rights = rights && typeof rights === "object" && !Array.isArray(rights) ? rights : {};
            this.state.apps = SERVICE_APPS.filter((app) => {
                if (!app.enabled) {
                    return false;
                }
                const right = this.state.rights[app.rightCode || app.code];
                return Boolean(right && right.view);
            });
            this.state.cards = this.state.apps.slice();
            const anyAdmin = Object.values(this.state.rights).some(
                (row) => row && typeof row === "object" && row.admin
            );
            const hub = this.state.rights.hub_perm || {};
            // Phân quyền: chỉ Quản trị. Nhà cung cấp / Cửa hàng / Cấu hình chung: theo ma trận nhóm (nếu user thuộc nhóm).
            this.state.visibleConfig = this.configItems.filter((cfg) => {
                if (cfg.code === "access") {
                    return Boolean(hub.manage);
                }
                return hub.matrix ? Boolean(hub[cfg.code]) : anyAdmin || Boolean(hub.manage);
            });
            this.state.showConfig = this.state.visibleConfig.length > 0;
        } catch (error) {
            console.error(error);
            this.state.apps = [];
            this.state.cards = [];
        }
    }

    get topbarTitle() {
        if (this.state.activeNav === "home") {
            return { icon: "fa-th-large", label: "Tổng quan dịch vụ" };
        }
        const cfg = this.configItems.find((c) => c.code === this.state.activeNav);
        if (cfg) {
            return { icon: cfg.fa, label: cfg.name };
        }
        const app = (this.state.apps || []).find((a) => a.code === this.state.activeNav);
        if (app) {
            return { icon: app.fa || "fa-cube", label: app.name };
        }
        return { icon: "fa-th-large", label: "Quản lý dịch vụ" };
    }

    get sidebarClass() {
        const cls = ["o_phs_sidebar"];
        if (this.state.isMobile) {
            cls.push("is-mobile");
            if (this.state.mobileMenuOpen) {
                cls.push("is-open");
            }
        } else if (this.state.sidebarCollapsed) {
            cls.push("collapsed");
        }
        if (this.state.resizing) {
            cls.push("is-resizing");
        }
        return cls.join(" ");
    }

    get sidebarStyle() {
        if (this.state.isMobile) {
            return "";
        }
        const w = this.state.sidebarCollapsed ? 68 : this.state.sidebarWidth;
        return `width:${w}px;flex-basis:${w}px;`;
    }

    get activeConfigItem() {
        return this.configItems.find((c) => c.code === this.state.activeNav) || null;
    }

    get embeddedViewProps() {
        const cfg = this.activeConfigItem;
        if (!cfg || cfg.component) {
            return null;
        }
        return {
            resModel: cfg.resModel,
            type: cfg.type || "list",
            domain: cfg.domain || [],
            context: cfg.context || {},
            views: [
                [false, cfg.type || "list"],
                [false, "search"],
            ],
            display: { controlPanel: true },
            loadIrFilters: false,
            loadActionMenus: true,
            className: "o_phs_embedded_view",
        };
    }

    get filteredApps() {
        const q = (this.state.query || "").trim().toLowerCase();
        const apps = this.state.apps || [];
        if (!q) {
            return apps;
        }
        return apps.filter(
            (app) =>
                (app.name || "").toLowerCase().includes(q) ||
                (app.desc || "").toLowerCase().includes(q)
        );
    }

    onSearch(ev) {
        this.state.query = ev.target.value;
    }

    toggleSidebar() {
        if (this.state.isMobile) {
            this.state.mobileMenuOpen = !this.state.mobileMenuOpen;
            return;
        }
        this.state.sidebarCollapsed = !this.state.sidebarCollapsed;
        try {
            window.localStorage.setItem(SIDEBAR_COLLAPSED_KEY, this.state.sidebarCollapsed ? "1" : "0");
        } catch (_e) {
            /* ignore */
        }
    }

    closeMobileSidebar() {
        this.state.mobileMenuOpen = false;
    }

    onSidebarResizeStart(ev) {
        if (this.state.isMobile) {
            return;
        }
        ev.preventDefault();
        if (this.state.sidebarCollapsed) {
            this.state.sidebarCollapsed = false;
        }
        const startX = ev.clientX;
        const startWidth = this.state.sidebarWidth;
        this.state.resizing = true;
        const onMove = (e) => {
            this.state.sidebarWidth = Math.min(
                SIDEBAR_WIDTH_MAX,
                Math.max(SIDEBAR_WIDTH_MIN, Math.round(startWidth + (e.clientX - startX)))
            );
        };
        const onUp = () => {
            this._stopSidebarResize();
            try {
                window.localStorage.setItem(SIDEBAR_WIDTH_KEY, String(this.state.sidebarWidth));
            } catch (_e) {
                /* ignore */
            }
        };
        this._resizeDrag = { onMove, onUp };
        window.addEventListener("pointermove", onMove);
        window.addEventListener("pointerup", onUp, { once: true });
    }

    _stopSidebarResize() {
        if (this._resizeDrag) {
            window.removeEventListener("pointermove", this._resizeDrag.onMove);
            window.removeEventListener("pointerup", this._resizeDrag.onUp);
            this._resizeDrag = null;
        }
        this.state.resizing = false;
    }

    resetSidebarWidth() {
        this.state.sidebarWidth = SIDEBAR_WIDTH_DEFAULT;
        try {
            window.localStorage.setItem(SIDEBAR_WIDTH_KEY, String(SIDEBAR_WIDTH_DEFAULT));
        } catch (_e) {
            /* ignore */
        }
    }

    async goToAppCenter() {
        try {
            await this.action.doAction("lug_app_center.action_lug_app_center", {
                clearBreadcrumbs: true,
            });
        } catch (error) {
            console.error(error);
            window.location.href = "/odoo/app-center";
        }
    }

    setHome() {
        this.state.viewError = "";
        this.state.activeNav = "home";
        this.closeMobileSidebar();
    }

    onNavService(ev) {
        const code = ev.currentTarget.dataset.code;
        const app = (this.state.apps || []).find((item) => item.code === code);
        if (app) {
            this.closeMobileSidebar();
            this.openService(app);
        }
    }

    onNavConfig(ev) {
        const code = ev.currentTarget.dataset.code;
        const item = this.configItems.find((cfg) => cfg.code === code);
        if (item) {
            this.closeMobileSidebar();
            this.openConfig(item);
        }
    }

    async openConfig(item) {
        if (!item) {
            return;
        }
        this.state.viewError = "";
        this.state.activeNav = item.code;
        this.state.viewKey += 1;
    }

    async openService(app) {
        if (!app?.action) {
            return;
        }
        const right = this.state.rights[app.rightCode || app.code];
        if (right && !right.view) {
            this.notification.add("Bạn không có quyền xem phân hệ này.", { type: "warning" });
            return;
        }
        this.state.activeNav = app.code;
        try {
            await this.action.doAction(app.action);
        } catch (error) {
            console.error(error);
            this.notification.add(
                error?.data?.message || error?.message || "Không mở được dịch vụ.",
                { type: "danger" }
            );
        }
    }
}

registry.category("actions").add("phan_he_hub", PhanHeHub, { force: true });
