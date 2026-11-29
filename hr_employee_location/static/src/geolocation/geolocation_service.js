/** @odoo-module **/

import { registry } from "@web/core/registry";
import { rpc } from "@web/core/network/rpc";
import { user } from "@web/core/user";

// Xóa device_id tự sinh cũ trong localStorage nếu có
try {
    localStorage.removeItem("odoo_device_id");
} catch (_e) {}

function getDeviceInfo() {
    const ua = typeof navigator !== "undefined" ? navigator.userAgent || "" : "";
    let deviceType = "computer";
    let osName = "Windows";
    let browserName = "Trình duyệt";

    // 1. Phân loại OS & Device Type
    if (/android/i.test(ua)) {
        osName = "Android";
        deviceType = /mobile/i.test(ua) ? "mobile" : "tablet";
    } else if (/iphone/i.test(ua)) {
        osName = "iPhone";
        deviceType = "mobile";
    } else if (/ipad/i.test(ua) || (/macintosh/i.test(ua) && typeof navigator !== "undefined" && navigator.maxTouchPoints > 1)) {
        osName = "iPad";
        deviceType = "tablet";
    } else if (/win/i.test(ua)) {
        osName = "Windows";
        deviceType = "computer";
    } else if (/mac/i.test(ua)) {
        osName = "macOS";
        deviceType = "computer";
    } else if (/linux/i.test(ua)) {
        osName = "Linux";
        deviceType = "computer";
    }

    // 2. Phân loại Browser
    if (/edg/i.test(ua)) {
        browserName = "Edge";
    } else if (/opr\//i.test(ua)) {
        browserName = "Opera";
    } else if (/chrome|crios/i.test(ua)) {
        browserName = "Chrome";
    } else if (/firefox|fxios/i.test(ua)) {
        browserName = "Firefox";
    } else if (/safari/i.test(ua)) {
        browserName = "Safari";
    }

    return {
        deviceName: `${osName} (${browserName})`,
        deviceType: deviceType,
    };
}

export const geolocationService = {
    start() {
        // mốc gửi tín hiệu lưu riêng theo user (đăng nhập user khác trên cùng tab vẫn gửi ngay)
        const STORAGE_KEY = `odoo_last_gps_sync_${user.userId || 0}`;
        const SYNC_INTERVAL_MS = 5 * 60 * 1000; // 5 phút throttle
        const RESUME_MIN_GAP_MS = 60 * 1000; // mở lại app: tối đa 1 lần / phút
        // Đánh dấu thiết bị đã được hỏi quyền định vị (lưu lâu dài theo trình duyệt)
        const ASKED_KEY = "hr_employee_location_gps_asked";

        const alreadyAsked = () => {
            try {
                return localStorage.getItem(ASKED_KEY) === "1";
            } catch (_e) {
                return false;
            }
        };

        // Trả về "granted" | "denied" | "prompt" | "unknown"
        const getPermissionState = async () => {
            try {
                if (navigator.permissions && navigator.permissions.query) {
                    const status = await navigator.permissions.query({ name: "geolocation" });
                    return status.state;
                }
            } catch (_e) {}
            return "unknown";
        };

        const queryAndSyncLocation = (minGapMs = SYNC_INTERVAL_MS) => {
            if (!user.userId) {
                return;
            }

            const lastSync = parseInt(sessionStorage.getItem(STORAGE_KEY) || "0", 10);
            const now = Date.now();
            if (now - lastSync < minGapMs) {
                return; // Chưa đến chu kỳ gửi tín hiệu
            }

            const info = getDeviceInfo();

            const sendPayload = async (coords = null) => {
                try {
                    const payload = {
                        device_name: info.deviceName,
                        device_type: info.deviceType,
                    };
                    if (coords) {
                        payload.latitude = coords.latitude;
                        payload.longitude = coords.longitude;
                        payload.accuracy = coords.accuracy;
                    }
                    await rpc("/hr_employee_location/update_position", payload);
                    sessionStorage.setItem(STORAGE_KEY, String(Date.now()));
                } catch (err) {
                    console.warn("[GeolocationService] Background sync failed:", err);
                }
            };

            if (!navigator.geolocation) {
                sendPayload(null);
                return;
            }

            const requestPosition = () => {
                try {
                    localStorage.setItem(ASKED_KEY, "1");
                } catch (_e) {}
                navigator.geolocation.getCurrentPosition(
                    (position) => sendPayload(position.coords),
                    () => sendPayload(null), // Nếu từ chối cấp quyền GPS hoặc timeout, vẫn đồng bộ thông tin thiết bị
                    {
                        // GPS chính xác cao: dùng 4G (không có wifi) vẫn lấy được vị trí chuẩn để nhận diện cửa hàng
                        enableHighAccuracy: true,
                        timeout: 15000,
                        maximumAge: 60000,
                    }
                );
            };

            getPermissionState().then((state) => {
                if (state === "granted") {
                    // Đã cấp quyền vĩnh viễn: lấy vị trí, trình duyệt không hiện hộp thoại
                    requestPosition();
                } else if (state === "denied") {
                    sendPayload(null);
                } else if (state === "prompt" && alreadyAsked()) {
                    // Thiết bị này đã được hỏi 1 lần rồi -> không tự bật hộp thoại nữa
                    sendPayload(null);
                } else {
                    // Lần đầu trên thiết bị (hoặc trình duyệt không hỗ trợ Permissions API)
                    requestPosition();
                }
            });
        };

        // Kích hoạt khi tải trang và sau khi login (đăng nhập lại: gửi ngay, tối đa 1 lần mỗi phút -> tự Check in)
        setTimeout(() => queryAndSyncLocation(RESUME_MIN_GAP_MS), 2000);

        // Odoo đang mở: gửi tín hiệu định kỳ 5 phút (để tự Check in / Check out theo wifi cửa hàng)
        setInterval(() => {
            if (document.visibilityState === "visible") {
                queryAndSyncLocation();
            }
        }, SYNC_INTERVAL_MS);

        // Mở lại app / chuyển lại tab Odoo: gửi ngay (tối đa 1 lần mỗi phút)
        document.addEventListener("visibilitychange", () => {
            if (document.visibilityState === "visible") {
                queryAndSyncLocation(RESUME_MIN_GAP_MS);
            }
        });

        return {
            syncNow: () => queryAndSyncLocation(0),
            getDeviceInfo,
        };
    },
};

registry.category("services").add("hr_employee_geolocation", geolocationService);
