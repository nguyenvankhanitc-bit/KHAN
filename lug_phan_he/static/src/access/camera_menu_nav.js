/** @odoo-module **/

export const CAMERA_NAV_TO_CODE = {
    overview: "overview_dashboard",
    manage: "group_manage_camera",
    list_all: "camera_active",
    list_active: "camera_active",
    list_suspend: "camera_suspend",
    list_liquidated: "camera_liquidation",
    store_declare: "camera_entry",
    payment: "group_cost_payment",
    payment_schedule: "payment_schedule",
    payment_confirm: "payment_confirm",
    payment_overdue: "payment_overdue",
    payment_forecast: "payment_forecast",
    cost_estimate: "cost_estimate",
    // Legacy aliases
    payment_track: "payment_confirm",
    payment_tracking: "payment_confirm",
    alert_due_soon: "payment_schedule",
    alert_overdue: "payment_overdue",
    expire_soon: "payment_schedule",
    expired: "payment_overdue",
    alerts: "group_cost_payment",
    group_alerts: "group_cost_payment",
    reports: "group_reports",
    report_month: "report_month",
    report_quarter: "report_quarter",
    report_year: "report_year",
    settings: "group_settings",
    settings_store: "setting_store",
    settings_area: "setting_area",
    settings_region: "setting_region",
    settings_provider: "setting_provider",
    settings_bank: "setting_bank",
};

export function cameraMenuCan(menus, code, op = "read") {
    if (!code) {
        return false;
    }
    const row = (menus || {})[code] || {};
    return Boolean(row[op]);
}

export function cameraNavCan(menus, navId, op = "read") {
    const code = CAMERA_NAV_TO_CODE[navId] || navId;
    return cameraMenuCan(menus, code, op);
}

export function filterCameraNavSections(sections, menus) {
    return (sections || [])
        .map((section) => {
            const children = (section.children || []).filter((child) =>
                cameraNavCan(menus, child.id)
            );
            if (!children.length) {
                return null;
            }
            return { ...section, children };
        })
        .filter(Boolean);
}

export function firstAllowedCameraNav(sections) {
    for (const section of sections || []) {
        const child = (section.children || [])[0];
        if (child) {
            return child;
        }
    }
    return null;
}
