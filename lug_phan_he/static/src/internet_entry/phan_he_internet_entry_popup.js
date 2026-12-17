/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

const PAYMENT_TYPES = [
    { value: "monthly", label: "Trả sau hàng tháng" },
    { value: "prepaid_6", label: "Trả trước / 6 tháng" },
    { value: "prepaid_12", label: "Trả trước / 12 tháng" },
];

const OPS_STATUS = [
    { value: "active", label: "Đang hoạt động" },
    { value: "suspend", label: "Tạm ngưng" },
    { value: "liquidated", label: "Thanh lý" },
];

// Dung lượng chọn sẵn cho dòng Switch PoE & Ổ cứng
const ACCESSORY_CAPACITIES = ["1TB", "2TB", "3TB", "4TB", "6TB", "8TB"];

const ACCESSORY_DEVICE_TYPES = [
    { value: "switch_poe", label: "Switch PoE" },
    { value: "hdd", label: "Ổ cứng" },
];

function formatDisplayDate(date) {
    return `${String(date.getDate()).padStart(2, "0")}/${String(date.getMonth() + 1).padStart(2, "0")}/${date.getFullYear()}`;
}

function isoToDisplay(value) {
    const match = String(value || "").trim().match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!match) {
        return String(value || "").trim();
    }
    return `${match[3]}/${match[2]}/${match[1]}`;
}

/** Nhận dd/mm/yyyy hoặc yyyy-mm-dd. Trả về yyyy-mm-dd, hoặc null nếu không hợp lệ. */
function parseDisplayDate(value) {
    const raw = String(value || "").trim();
    if (!raw) {
        return null;
    }
    let day;
    let month;
    let year;
    let match = raw.match(/^(\d{1,2})[/.\\-](\d{1,2})[/.\\-](\d{4})$/);
    if (match) {
        day = Number(match[1]);
        month = Number(match[2]);
        year = Number(match[3]);
    } else {
        match = raw.match(/^(\d{4})-(\d{2})-(\d{2})$/);
        if (!match) {
            return null;
        }
        year = Number(match[1]);
        month = Number(match[2]);
        day = Number(match[3]);
    }
    if (month < 1 || month > 12 || day < 1 || day > 31 || year < 1900 || year > 2100) {
        return null;
    }
    const date = new Date(year, month - 1, day);
    if (date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) {
        return null;
    }
    return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

function formatAmountDots(value) {
    const digits = String(value ?? "").replace(/\D+/g, "");
    if (!digits) {
        return "";
    }
    const num = Number(digits);
    if (!Number.isFinite(num) || num === 0) {
        return "";
    }
    return new Intl.NumberFormat("vi-VN").format(num);
}

function parseAmountDots(value) {
    const digits = String(value ?? "").replace(/\D+/g, "");
    return digits ? Number(digits) : 0;
}

function emptyForm() {
    const today = new Date();
    const end = new Date(today);
    end.setFullYear(end.getFullYear() + 1);
    return {
        store_id: "",
        provider_id: "",
        provider_text: "",
        code: "",
        customer_code: "",
        bandwidth: "",
        contract_amount: "",
        next_payment_amount: "",
        payment_type: "prepaid_12",
        date_start: formatDisplayDate(today),
        date_end: formatDisplayDate(end),
        ops_status: "active",
        usage_address: "",
        bank_account_holder: "",
        bank_account_number: "",
        bank_display: "",
        note: "",
        invoice_file: null,
        invoice_filename: "",
        invoice_cleared: false,
        // Camera fields
        camera_location_code: "",
        camera_count: "5",
        camera_retention_days: "30",
        camera_domain: "",
        camera_ip: "",
        camera_port: "37788",
        camera_username: "admin",
        camera_password: "",
        camera_attendance_ip: "",
        camera_modem_user: "admin",
        camera_modem_password: "",
        camera_brand: "Hikvision",
        camera_amount: "",
        camera_purchase_year: "",
        camera_purchase_date: "",
        camera_online: true,
    };
}

function fileToBase64(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => {
            const result = String(reader.result || "");
            resolve(result.includes(",") ? result.split(",")[1] : result);
        };
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(file);
    });
}

export class PhanHeInternetEntryPopup extends Component {
    static template = "lug_phan_he.PhanHeInternetEntryPopup";
    static props = {
        resId: { type: [Number, Boolean], optional: true },
        serviceTypeCode: { type: String, optional: true },
        createMenuCode: { type: String, optional: true },
        onClose: Function,
        onSaved: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.paymentTypes = PAYMENT_TYPES;
        this.opsStatuses = OPS_STATUS;
        this.accessoryDeviceTypes = ACCESSORY_DEVICE_TYPES;
        this.state = useState({
            loading: true,
            saving: false,
            stores: [],
            storeOpen: false,
            storeQ: "",
            storeHi: 0,
            providers: [],
            serviceTypeId: false,
            form: emptyForm(),
            mienLabel: "",
            showCamPass: false,
            showModemPass: false,
            channels: [],
            accessories: [],
            removedChannelIds: [],
        });
        this._chSeq = 1;
        onWillStart(async () => {
            await this.loadMeta();
            if (this.props.resId) {
                await this.loadRecord(this.props.resId);
            }
            this.state.loading = false;
        });
    }

    get serviceTypeCode() {
        return (this.props.serviceTypeCode || "internet").toLowerCase();
    }

    get isCamera() {
        return this.serviceTypeCode === "camera";
    }

    get serviceLabel() {
        return this.isCamera ? "Camera" : "Internet";
    }

    get isEdit() {
        return Boolean(this.props.resId);
    }

    get title() {
        if (this.isCamera) {
            return this.isEdit ? "CHỈNH SỬA THÔNG TIN CAMERA" : "THÊM MỚI CAMERA";
        }
        return this.isEdit ? "CHỈNH SỬA HỢP ĐỒNG" : "THÊM HỢP ĐỒNG MỚI";
    }

    get selectedStoreName() {
        const store = this.state.stores.find((s) => String(s.id) === String(this.state.form.store_id));
        return store?.name || "";
    }

    get cameraHeaderTitle() {
        const name = this.selectedStoreName;
        return name ? `Quản Lý Hệ Thống Camera - ${name}` : "Quản Lý Hệ Thống Camera";
    }

    // ---- Ô nhập tên cửa hàng (gõ để tìm) ----
    _fold(text) {
        return (text || "")
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "")
            .replace(/đ/g, "d")
            .replace(/Đ/g, "D")
            .toLowerCase()
            .trim();
    }

    get storeInputValue() {
        return this.state.storeOpen ? this.state.storeQ : this.selectedStoreName;
    }

    get storeMatches() {
        const q = this._fold(this.state.storeQ);
        const list = q
            ? this.state.stores.filter((s) => this._fold(s.name).includes(q) || this._fold(s.code).includes(q))
            : this.state.stores;
        return list.slice(0, 100);
    }

    storeOptClass(s, index) {
        let cls = "lq-cam-store-opt";
        if (index === this.state.storeHi) {
            cls += " is-hi";
        }
        if (String(s.id) === String(this.state.form.store_id)) {
            cls += " is-sel";
        }
        return cls;
    }

    onStoreFocus(ev) {
        this.state.storeQ = "";
        this.state.storeHi = 0;
        this.state.storeOpen = true;
        ev.target.value = "";
    }

    onStoreInput(ev) {
        this.state.storeQ = ev.target.value;
        this.state.storeHi = 0;
        this.state.storeOpen = true;
    }

    onStoreKey(ev) {
        const list = this.storeMatches;
        if (ev.key === "ArrowDown") {
            ev.preventDefault();
            this.state.storeHi = Math.min(this.state.storeHi + 1, Math.max(list.length - 1, 0));
        } else if (ev.key === "ArrowUp") {
            ev.preventDefault();
            this.state.storeHi = Math.max(this.state.storeHi - 1, 0);
        } else if (ev.key === "Enter") {
            ev.preventDefault();
            if (list[this.state.storeHi]) {
                this.pickStore(list[this.state.storeHi]);
                ev.target.blur();
            }
        } else if (ev.key === "Escape") {
            ev.preventDefault();
            ev.stopPropagation();
            this.state.storeOpen = false;
            ev.target.blur();
        }
    }

    onStoreBlur() {
        if (!this.state.storeOpen) {
            return;
        }
        // Gõ đúng tên một cửa hàng rồi rời ô: tự chọn cửa hàng đó
        const q = this._fold(this.state.storeQ);
        if (q) {
            const exact = this.state.stores.find((s) => this._fold(s.name) === q);
            if (exact) {
                this.pickStore(exact);
            }
        }
        this.state.storeOpen = false;
    }

    pickStore(store) {
        this.state.storeOpen = false;
        this.state.storeQ = "";
        this.onStoreChange({ target: { value: String(store.id) } });
    }

    clearStore() {
        this.state.form.store_id = "";
        this.state.form.camera_location_code = "";
        this.state.mienLabel = "";
    }

    toggleCameraOnlineBadge() {
        const next = !this.state.form.camera_online;
        this.state.form.camera_online = next;
        this.state.form.ops_status = next ? "active" : "suspend";
    }

    accessoryTypeLabel(val) {
        const hit = ACCESSORY_DEVICE_TYPES.find((item) => item.value === val);
        return hit ? hit.label : "Switch PoE";
    }

    onAddChannel() {
        const idx = this.state.channels.length + 1;
        const code = `CH${String(idx).padStart(2, "0")}`;
        this.state.channels = [
            ...this.state.channels,
            {
                _key: `new_${this._chSeq++}`,
                id: false,
                channel_code: code,
                device_type: "camera",
                location: "",
                ip_address: "",
                port: "80",
                username: this.state.form.camera_username || "admin",
                password: this.state.form.camera_password || "",
                warranty_months: "",
                online: true,
                _editing: true,
                _showPass: false,
            },
        ];
    }

    onAddAccessory() {
        this.state.accessories = [
            ...this.state.accessories,
            {
                _key: `acc_${this._chSeq++}`,
                id: false,
                device_type: "switch_poe",
                quantity: "1",
                capacity: "",
                warranty_months: "",
                _editing: true,
            },
        ];
    }

    /** Danh sách dung lượng; giá trị cũ không nằm trong danh sách (vd. "8 Port") vẫn được giữ để không mất dữ liệu. */
    capacityOptions(acc) {
        const cur = (acc?.capacity || "").trim();
        return cur && !ACCESSORY_CAPACITIES.includes(cur) ? [cur, ...ACCESSORY_CAPACITIES] : ACCESSORY_CAPACITIES;
    }

    onAccessoryField(key, field, ev) {
        const item = this.state.accessories.find((a) => a._key === key);
        if (item) {
            item[field] = ev.target.value;
        }
    }

    toggleEditAccessory(key) {
        const item = this.state.accessories.find((a) => a._key === key);
        if (item) {
            item._editing = !item._editing;
        }
    }

    onRemoveAccessory(key) {
        const target = this.state.accessories.find((a) => a._key === key);
        if (!target) {
            return;
        }
        if (target.id) {
            this.state.removedChannelIds = [...this.state.removedChannelIds, target.id];
        }
        this.state.accessories = this.state.accessories.filter((a) => a._key !== key);
    }

    onChannelField(key, field, ev) {
        const ch = this.state.channels.find((c) => c._key === key);
        if (ch) {
            ch[field] = ev.target.value;
        }
    }

    toggleEditChannel(key) {
        const ch = this.state.channels.find((c) => c._key === key);
        if (ch) {
            ch._editing = !ch._editing;
        }
    }

    toggleChannelPass(key) {
        const ch = this.state.channels.find((c) => c._key === key);
        if (ch) {
            ch._showPass = !ch._showPass;
        }
    }

    toggleChannelOnline(key) {
        const ch = this.state.channels.find((c) => c._key === key);
        if (ch) {
            ch.online = !ch.online;
        }
    }

    onRemoveChannel(key) {
        const target = this.state.channels.find((c) => c._key === key);
        if (!target) {
            return;
        }
        if (target.id) {
            this.state.removedChannelIds = [...this.state.removedChannelIds, target.id];
        }
        this.state.channels = this.state.channels.filter((c) => c._key !== key);
    }

    get cameraBrands() {
        return [
            "Hikvision",
            "Dahua",
            "KBVision",
            "Ezviz",
            "Imou",
            "TP-Link",
            "Vantech",
            "Khác",
        ];
    }

    toggleShowCamPass() {
        this.state.showCamPass = !this.state.showCamPass;
    }

    toggleShowModemPass() {
        this.state.showModemPass = !this.state.showModemPass;
    }

    onToggleCameraOnline(ev) {
        this.state.form.camera_online = Boolean(ev.target.checked);
    }

    async loadMeta() {
        const [stores, providers, types] = await Promise.all([
            this.orm.searchRead(
                "phan.he.store",
                [["active", "=", true]],
                ["id", "name", "code", "mien", "mien_id", "address"],
                { order: "name", limit: 500 }
            ),
            this.orm.searchRead(
                "phan.he.provider",
                [["active", "=", true]],
                ["id", "name"],
                { order: "name", limit: 200 }
            ),
            this.orm.searchRead(
                "phan.he.service.type",
                [["code", "=", this.serviceTypeCode]],
                ["id"],
                { limit: 1 }
            ),
        ]);
        this.state.stores = stores || [];
        this.state.providers = providers || [];
        this.state.serviceTypeId = types?.[0]?.id || false;
    }

    async loadRecord(resId) {
        const rows = await this.orm.searchRead(
            "phan.he.service",
            [["id", "=", resId]],
            [
                "store_id",
                "provider_id",
                "customer_code",
                "bandwidth",
                "contract_amount",
                "next_payment_amount",
                "payment_type",
                "date_start",
                "date_end",
                "ops_status",
                "usage_address",
                "bank_account_holder",
                "bank_account_number",
                "bank_display",
                "note",
                "code",
                "invoice_filename",
                "camera_location_code",
                "camera_count",
                "camera_retention_days",
                "camera_domain",
                "camera_ip",
                "camera_port",
                "camera_username",
                "camera_password",
                "camera_password_locked",
                "camera_attendance_ip",
                "camera_modem_user",
                "camera_modem_password",
                "camera_brand",
                "camera_amount",
                "camera_purchase_year",
                "camera_online",
            ],
            { limit: 1 }
        );
        const rec = rows?.[0];
        if (!rec) {
            return;
        }
        this.state.form = {
            store_id: rec.store_id?.[0] ? String(rec.store_id[0]) : "",
            provider_id: rec.provider_id?.[0] ? String(rec.provider_id[0]) : "",
            provider_text: rec.provider_id?.[1] || "",
            code: rec.code || "",
            customer_code: rec.customer_code || "",
            bandwidth: rec.bandwidth || "",
            contract_amount: rec.contract_amount != null ? String(rec.contract_amount) : "",
            next_payment_amount: rec.next_payment_amount != null ? String(rec.next_payment_amount) : "",
            payment_type: rec.payment_type || "prepaid_12",
            date_start: isoToDisplay(rec.date_start),
            date_end: isoToDisplay(rec.date_end),
            ops_status: rec.ops_status || "active",
            usage_address: rec.usage_address || "",
            bank_account_holder: rec.bank_account_holder || "",
            bank_account_number: rec.bank_account_number || "",
            bank_display: rec.bank_display || "",
            note: rec.note || "",
            invoice_file: null,
            invoice_filename: rec.invoice_filename || "",
            invoice_cleared: false,
            camera_location_code: rec.camera_location_code || "",
            camera_count: rec.camera_count != null ? String(rec.camera_count) : "",
            camera_retention_days: rec.camera_retention_days != null ? String(rec.camera_retention_days) : "",
            camera_domain: rec.camera_domain || "",
            camera_ip: rec.camera_ip || "",
            camera_port: rec.camera_port != null ? String(rec.camera_port) : "",
            camera_username: rec.camera_username || "",
            camera_password: rec.camera_password || "",
            camera_password_locked: Boolean(rec.camera_password_locked),
            camera_attendance_ip: rec.camera_attendance_ip || "",
            camera_modem_user: rec.camera_modem_user || "",
            camera_modem_password: rec.camera_modem_password || "",
            camera_brand: rec.camera_brand || "",
            camera_amount: rec.camera_amount ? formatAmountDots(Math.round(rec.camera_amount)) : "",
            camera_purchase_year: rec.camera_purchase_year ? String(rec.camera_purchase_year) : "",
            camera_purchase_date: rec.date_start ? isoToDisplay(rec.date_start) : (rec.camera_purchase_year ? `01/01/${rec.camera_purchase_year}` : ""),
            camera_online: rec.camera_online !== false,
        };
        this.syncMienFromStore();
        if (this.isCamera) {
            try {
                const chRows = await this.orm.searchRead(
                    "phan.he.camera.channel",
                    [["service_id", "=", resId]],
                    ["id", "sequence", "channel_code", "device_type", "location", "ip_address", "port", "username", "password", "quantity", "capacity", "warranty_months", "online"],
                    { order: "sequence, id" }
                );
                const cams = [];
                const accs = [];
                for (const c of chRows || []) {
                    if (c.device_type === "switch_poe" || c.device_type === "hdd") {
                        accs.push({
                            _key: `db_${c.id}`,
                            id: c.id,
                            device_type: c.device_type,
                            quantity: c.quantity != null ? String(c.quantity) : "1",
                            capacity: c.capacity || "",
                            warranty_months: c.warranty_months ? String(c.warranty_months) : "",
                            _editing: false,
                        });
                    } else {
                        cams.push({
                            _key: `db_${c.id}`,
                            id: c.id,
                            channel_code: c.channel_code || "",
                            device_type: "camera",
                            location: c.location || "",
                            ip_address: c.ip_address || "",
                            port: c.port != null ? String(c.port) : "80",
                            username: c.username || "",
                            password: c.password || "",
                            warranty_months: c.warranty_months ? String(c.warranty_months) : "",
                            online: c.online !== false,
                            _editing: false,
                            _showPass: false,
                        });
                    }
                }
                this.state.channels = cams;
                this.state.accessories = accs;
                this.state.removedChannelIds = [];
            } catch {
                this.state.channels = [];
                this.state.accessories = [];
                this.state.removedChannelIds = [];
            }
        }
    }

    syncMienFromStore() {
        const store = this.state.stores.find((s) => String(s.id) === String(this.state.form.store_id));
        const mienMap = {
            Nam: "Miền Nam",
            "ĐTT": "Miền ĐTT",
            "Bắc": "Miền Bắc",
            VP: "Văn phòng",
        };
        this.state.mienLabel = store?.mien_id?.[1] || mienMap[store?.mien] || store?.mien || "";
        if (store?.address && !this.state.form.usage_address) {
            this.state.form.usage_address = store.address;
        }
    }

    onStoreChange(ev) {
        this.state.form.store_id = ev.target.value;
        this.syncMienFromStore();
        const store = this.state.stores.find((s) => String(s.id) === String(this.state.form.store_id));
        if (store?.address) {
            this.state.form.usage_address = store.address;
        }
        if (this.isCamera && store?.code) {
            this.state.form.camera_location_code = store.code;
        }
    }

    onField(field, ev) {
        this.state.form[field] = ev.target.value;
    }

    onCameraAmountInput(ev) {
        const formatted = formatAmountDots(ev.target.value);
        this.state.form.camera_amount = formatted;
        ev.target.value = formatted;
    }

    async onInvoiceChange(ev) {
        const file = ev.target.files?.[0];
        ev.target.value = "";
        if (!file) {
            return;
        }
        try {
            const data = await fileToBase64(file);
            this.state.form.invoice_file = data;
            this.state.form.invoice_filename = file.name;
            this.state.form.invoice_cleared = false;
        } catch {
            this.notification.add("Không đọc được file đính kèm.", { type: "danger" });
        }
    }

    clearInvoice() {
        this.state.form.invoice_file = null;
        this.state.form.invoice_filename = "";
        this.state.form.invoice_cleared = true;
    }

    validate() {
        const f = this.state.form;
        if (this.isCamera) {
            if (!f.store_id) {
                return "Vui lòng chọn Tên cửa hàng.";
            }
            if (f.camera_port !== "" && (Number.isNaN(Number(f.camera_port)) || Number(f.camera_port) <= 0)) {
                return "Cổng kết nối (Port) không hợp lệ.";
            }
            if ((f.camera_purchase_date || "").trim() && !parseDisplayDate(f.camera_purchase_date)) {
                return "Năm mua phải theo định dạng dd/mm/yyyy (VD: 15/03/2026).";
            }
            if (!this.state.serviceTypeId && !this.isEdit) {
                return "Chưa cấu hình loại dịch vụ Camera.";
            }
            return null;
        }
        if (!f.store_id) {
            return "Vui lòng chọn cửa hàng.";
        }
        if (!f.provider_id) {
            return "Vui lòng chọn nhà cung cấp.";
        }
        const startIso = parseDisplayDate(f.date_start);
        const endIso = parseDisplayDate(f.date_end);
        if (!startIso || !endIso) {
            return "Nhập ngày bắt đầu và kết thúc theo dạng dd/mm/yyyy. Ví dụ: 05/10/2026.";
        }
        if (endIso < startIso) {
            return "Ngày kết thúc phải sau hoặc bằng ngày bắt đầu.";
        }
        if (!f.usage_address?.trim()) {
            return "Vui lòng nhập địa chỉ lắp đặt.";
        }
        if (f.contract_amount === "" || Number.isNaN(Number(f.contract_amount))) {
            return "Vui lòng nhập cước tháng.";
        }
        if (f.next_payment_amount === "" || Number.isNaN(Number(f.next_payment_amount))) {
            return "Vui lòng nhập số tiền thanh toán.";
        }
        if (!f.bank_account_holder?.trim() || !f.bank_account_number?.trim() || !f.bank_display?.trim()) {
            return "Vui lòng nhập đủ thông tin thanh toán (tài khoản / ngân hàng).";
        }
        if (!this.state.serviceTypeId && !this.isEdit) {
            return `Chưa cấu hình loại dịch vụ ${this.serviceLabel}.`;
        }
        return null;
    }

    buildVals() {
        const f = this.state.form;
        const ops = f.ops_status || "active";
        const closing = ops === "liquidated" || ops === "cancel";
        const channelCommands = this.isCamera
            ? [
                ...this.state.removedChannelIds.map((id) => [2, id, 0]),
                ...this.state.channels.map((ch, idx) => {
                    const payload = {
                        sequence: (idx + 1) * 10,
                        channel_code: (ch.channel_code || "").trim() || `CH${String(idx + 1).padStart(2, "0")}`,
                        device_type: "camera",
                        location: (ch.location || "").trim() || false,
                        ip_address: (ch.ip_address || "").trim() || false,
                        port: Number(ch.port || 80),
                        username: (ch.username || "").trim() || false,
                        password: (ch.password || "").trim() || false,
                        warranty_months: ch.warranty_months ? Number(ch.warranty_months) : 0,
                        online: Boolean(ch.online),
                    };
                    return ch.id ? [1, ch.id, payload] : [0, 0, payload];
                }),
                ...this.state.accessories.map((acc, idx) => {
                    const payload = {
                        sequence: 1000 + (idx + 1) * 10,
                        channel_code: acc.device_type === "hdd" ? `HDD${idx + 1}` : `POE${idx + 1}`,
                        device_type: acc.device_type || "switch_poe",
                        quantity: acc.quantity ? Number(acc.quantity) : 1,
                        capacity: (acc.capacity || "").trim() || false,
                        warranty_months: acc.warranty_months ? Number(acc.warranty_months) : 0,
                    };
                    return acc.id ? [1, acc.id, payload] : [0, 0, payload];
                }),
            ]
            : [];
        const purchaseIso = this.isCamera ? parseDisplayDate(f.camera_purchase_date) : null;
        const vals = this.isCamera
            ? {
                store_id: Number(f.store_id),
                camera_location_code: (f.camera_location_code || "").trim() || false,
                camera_count: this.state.channels.length,
                camera_retention_days: Number(f.camera_retention_days || 0),
                camera_domain: (f.camera_domain || "").trim() || false,
                camera_ip: (f.camera_ip || "").trim() || false,
                camera_port: Number(f.camera_port || 0),
                camera_username: (f.camera_username || "").trim() || false,
                ...(f.camera_password_locked ? {} : { camera_password: (f.camera_password || "").trim() || false }),
                camera_attendance_ip: (f.camera_attendance_ip || "").trim() || false,
                camera_modem_user: (f.camera_modem_user || "").trim() || false,
                camera_modem_password: (f.camera_modem_password || "").trim() || false,
                camera_brand: (f.camera_brand || "").trim() || false,
                camera_amount: parseAmountDots(f.camera_amount),
                date_start: purchaseIso || false,
                camera_purchase_year: purchaseIso ? Number(purchaseIso.slice(0, 4)) : 0,
                provider_text: (f.provider_text || "").trim() || false,
                camera_online: Boolean(f.camera_online),
                camera_channel_ids: channelCommands,
                contract_amount: 0,
                ops_status: ops,
                state: ops,
                usage_address: f.usage_address || false,
                note: f.note || false,
            }
            : {
                store_id: Number(f.store_id),
                provider_id: Number(f.provider_id),
                code: (f.code || "").trim() || false,
                customer_code: f.customer_code || false,
                bandwidth: f.bandwidth || false,
                contract_amount: Number(f.contract_amount || 0),
                next_payment_amount: Number(f.next_payment_amount || 0),
                payment_type: f.payment_type || "prepaid_12",
                date_start: parseDisplayDate(f.date_start) || false,
                date_end: parseDisplayDate(f.date_end) || false,
                ops_status: ops,
                state: ops,
                usage_address: f.usage_address || false,
                bank_account_holder: f.bank_account_holder || false,
                bank_account_number: f.bank_account_number || false,
                bank_display: f.bank_display || false,
                note: f.note || false,
            };
        // Sửa → Thanh lý: bỏ field trống khỏi vals để không xóa NCC / ngày bắt đầu / kết thúc.
        if (closing && this.isEdit) {
            for (const key of [
                "provider_id",
                "date_start",
                "date_end",
                "bandwidth",
                "customer_code",
                "usage_address",
                "package_name",
                "code",
            ]) {
                if (!vals[key]) {
                    delete vals[key];
                }
            }
            if (!Number(f.contract_amount || 0)) {
                delete vals.contract_amount;
            }
            if (!Number(f.next_payment_amount || 0)) {
                delete vals.next_payment_amount;
            }
        }
        if (!this.isEdit && this.state.serviceTypeId) {
            vals.service_type_id = this.state.serviceTypeId;
        }
        if (f.invoice_file) {
            vals.invoice_file = f.invoice_file;
            vals.invoice_filename = f.invoice_filename || (this.isCamera ? "hop_dong" : "hoa_don");
        } else if (f.invoice_cleared && this.isEdit) {
            vals.invoice_file = false;
            vals.invoice_filename = false;
        }
        return vals;
    }

    async onSave(keepOpen = false) {
        if (this.state.saving) {
            return;
        }
        const err = this.validate();
        if (err) {
            this.notification.add(err, { type: "warning" });
            return;
        }
        this.state.saving = true;
        try {
            const vals = this.buildVals();
            let resId = this.props.resId || false;
            if (this.isEdit) {
                await this.orm.write("phan.he.service", [resId], vals);
            } else {
                const createCtx = {
                    phan_he_service_type_code: this.serviceTypeCode,
                    default_ops_status: "active",
                    default_state: "active",
                };
                if (this.isCamera) {
                    createCtx.phan_he_camera_menu = this.props.createMenuCode || "camera_active";
                } else {
                    createCtx.phan_he_internet_menu = this.props.createMenuCode || "internet_active";
                }
                resId = await this.orm.create("phan.he.service", [vals], { context: createCtx });
                if (Array.isArray(resId)) {
                    resId = resId[0];
                }
            }
            this.notification.add(
                this.isEdit
                    ? (this.isCamera ? "Đã cập nhật thông tin Camera." : "Đã cập nhật hợp đồng.")
                    : (this.isCamera ? "Đã lưu thông tin Camera." : "Đã lưu hợp đồng mới."),
                { type: "success" }
            );
            if (keepOpen && !this.isEdit) {
                this.state.form = emptyForm();
                this.state.mienLabel = "";
                this.state.showCamPass = false;
                this.state.showModemPass = false;
                this.state.channels = [];
                this.state.accessories = [];
                this.state.removedChannelIds = [];
                return;
            }
            this.props.onSaved?.(resId);
            this.props.onClose();
        } catch (error) {
            this.notification.add(
                error?.data?.message || error?.message || "Không lưu được dữ liệu.",
                { type: "danger" }
            );
        } finally {
            this.state.saving = false;
        }
    }

    onSaveAndNew() {
        return this.onSave(true);
    }

    onCancel() {
        this.props.onClose();
    }

    onOverlayClick() {
        if (!this.state.saving) {
            this.props.onClose();
        }
    }
}
