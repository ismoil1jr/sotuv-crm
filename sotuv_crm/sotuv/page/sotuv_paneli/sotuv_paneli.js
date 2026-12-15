// Sotuv paneli: do'konning sotuv menejeri reklama / Instagram / qo'ng'iroqdan kelgan murojaatlar (sotuv/murojaat.py)
// bilan ishlaydi. Chapda ro'yxat, o'ngda karta: tovar, qo'ng'iroqlar (audio), natija yozish. «Oladi» — mijoz bilan
// kelishilgan narsa (tovar, soni, yetkazish manzili, izoh) murojaatning o'ziga yoziladi.

frappe.pages["sotuv-paneli"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Sotuv paneli"), single_column: true });
	wrapper.sotuv = new SotuvPaneli(page);
};

frappe.pages["sotuv-paneli"].on_page_show = function (wrapper) {
	// Telegram'dagi «Murojaatni ochish» tugmasi: /desk/sotuv/sotuv-paneli?murojaat=MRJ-... — shu murojaat ochiladi
	const lead = frappe.utils.get_query_params().murojaat;
	if (wrapper.sotuv && lead) {
		Object.assign(wrapper.sotuv.state, { view: "hammasi", q: "", dan: "", gacha: "", open: lead });
		window.history.replaceState(null, "", window.location.pathname);
	}
	wrapper.sotuv?.load();
};

const MP_RESULTS = ["Oladi", "Olmaydi", "Javob bermadi", "Keyinroq"];
const MP_RESULT_CLS = { Oladi: "green", Olmaydi: "red", "Javob bermadi": "orange", Keyinroq: "blue" };
// Murojaatlar (Instagram lead-forma, Google Sheets, qo'ng'iroq)
const MP_LEAD_VIEWS = [
	["yangi", "Yangi"],
	["bugun", "Bugun qayta qo‘ng‘iroq"],
	["jarayonda", "Jarayonda"],
	["hammasi", "Hammasi"],
	// Natija bo'yicha (rangli nuqta — ro'yxatdagi holat belgisi bilan bir xil)
	["oladi", "Oladi", "Oladi"],
	["keyinroq", "Keyinroq", "Keyinroq"],
	["javob_bermadi", "Javob bermadi", "Javob bermadi"],
	["olmaydi", "Olmaydi", "Olmaydi"],
	// Eski (marketplace) ma'lumot: liddan buyurtma yaratilgan — faqat bunday murojaat bo'lsa ko'rinadi
	["buyurtma_berdi", "Buyurtma berdi", "Buyurtma berdi"],
];
const MP_LEAD_CLS = { Yangi: "purple", Oladi: "green", Olmaydi: "red", "Javob bermadi": "orange", Keyinroq: "blue", "Buyurtma berdi": "green" };
const mp_lead_pill = (holat) => `<span class="indicator-pill ${MP_LEAD_CLS[holat] || "gray"}">${frappe.utils.escape_html(__(holat))}</span>`;
const mp_is_admin = () => frappe.user.has_role("System Manager") || frappe.user.has_role("Marketplace Manager");

class SotuvPaneli {
	constructor(page) {
		this.page = page;
		this.state = { view: "yangi", q: "", open: null, dan: "", gacha: "" };
		this.page.set_secondary_action(__("Yangilash"), () => this.load(), "refresh");
		// Mijoz reklama formasisiz, to'g'ridan-to'g'ri qo'ng'iroq qilsa — menejer murojaatni o'zi qo'shadi (sotuv/murojaat.add_lead)
		this.page.set_primary_action(__("Murojaat qo‘shish"), () => this.add_lead_dialog(), "add");
		this.$body = $(`<div class="mp-sp"></div>`).appendTo(page.main);
		this.inject_style();
	}

	async load() {
		if (!this.data) this.$body.html(`<div class="mp-sp__empty text-muted">${__("Yuklanmoqda…")}</div>`);
		this.data = await frappe.xcall("sotuv_crm.sotuv.murojaat.get_leads", {
			view: this.state.view, q: this.state.q || null,
			// Qaysi kundan qaysi kungacha kelganlari
			dan: this.state.dan || null, gacha: this.state.gacha || null,
		});
		this.render();
		if (this.state.open) this.open(this.state.open, false);
	}

	// Do'kon tovarlari (andozalar): «Murojaat qo'shish» va «Oladi» oynasi uchun — bir marta yuklanadi
	async lead_items() {
		if (!this._items) {
			try {
				this._items = await frappe.xcall("sotuv_crm.sotuv.murojaat.lead_items");
			} catch (e) {
				return [];
			}
		}
		return this._items;
	}

	render() {
		const esc = frappe.utils.escape_html;
		const { rows, counts } = this.data;
		const views = MP_LEAD_VIEWS.filter(([v]) => v !== "buyurtma_berdi" || counts[v]);
		this.$body.html(`
			<div class="mp-sp__top">
				<div class="mp-sp__tabs">${views.map(([v, l, holat], i) => `${holat && !views[i - 1][2] ? `<span class="mp-sp__tabs-sep"></span>` : ""}
					<button class="${this.state.view === v ? "is-active" : ""} ${v === "bugun" && counts.bugun ? "is-due" : ""}" data-view="${v}">
						${holat ? `<i class="mp-sp__dot" style="--c: var(--${MP_LEAD_CLS[holat]}-500)"></i>` : ""}${__(l)} <span>${counts[v] || 0}</span></button>`).join("")}
				</div>
				<input class="form-control mp-sp__search" type="search" placeholder="${__("Ism, telefon, kitob, tovar ID yoki kampaniya…")}" value="${esc(this.state.q)}">
			</div>
			<div class="mp-sp__dates small text-muted">📅 ${__("Kelgan sanasi")}:
				<input class="form-control input-sm" type="date" data-dan value="${esc(this.state.dan)}" title="${__("qaysi kundan")}"> —
				<input class="form-control input-sm" type="date" data-gacha value="${esc(this.state.gacha)}" title="${__("qaysi kungacha")}">
				${this.state.dan || this.state.gacha ? `<button class="btn btn-xs btn-default" data-dates-clear>✕ ${__("tozalash")}</button>` : ""}
			</div>
			${this.unknown_html(this.data.unknown_calls || [])}
			<div class="mp-sp__grid">
				<div class="mp-sp__list">${rows.length ? rows.map((r) => this.lead_row(r)).join("") : `<div class="mp-sp__empty text-muted">${__("Bu bo‘limda murojaat yo‘q")}</div>`}</div>
				<div class="mp-sp__card"><div class="mp-sp__empty text-muted">${__("Chapdan murojaatni tanlang")}</div></div>
			</div>`);
		this.bind();
	}

	lead_row(r) {
		const esc = frappe.utils.escape_html;
		const due = r.keyingi_qongiroq ? `<span class="mp-sp__due">⏰ ${frappe.datetime.str_to_user(r.keyingi_qongiroq)}</span>` : "";
		return `
			<div class="mp-sp__row mp-sp__row--${MP_LEAD_CLS[r.holat] || "gray"} ${this.state.open === r.name ? "is-open" : ""}" data-open="${esc(r.name)}">
				<div class="mp-sp__row-main">
					<b>${esc(r.mijoz_ismi || "—")}</b>
					<a class="mp-sp__tel" href="tel:${esc(r.telefon || "")}">${esc(r.telefon || "")}</a>
					<div class="text-muted small">${r.shahar ? `📍 ${esc(r.shahar)} · ` : ""}${esc(r.manba || "")}${r.kampaniya ? ` · ${esc(r.kampaniya)}` : ""} · ${esc(frappe.datetime.str_to_user(r.creation))}${r.calls ? ` · 📞 ${r.calls}` : ""}</div>
					${r.izoh ? `<div class="mp-sp__note-line small">💬 ${esc(r.izoh)}</div>` : ""}
				</div>
				<div class="mp-sp__row-side">
					${r.tovar_nomi ? `<b class="mp-sp__book">📘 ${esc(r.tovar_nomi)}${r.soni && r.holat === "Oladi" ? ` × ${cint(r.soni)}` : ""}</b>` : `<span class="text-muted small">${__("Tovar ko‘rsatilmagan")}</span>`}
					${r.tovar ? `<span class="mp-sp__tid" title="${__("Tovar ID (reklama)")}">${__("Tovar ID")}: ${esc(r.tid || r.tovar)}</span>` : ""}
					${mp_lead_pill(r.holat)}${due}
				</div>
			</div>`;
	}

	bind() {
		this.$body.find("[data-view]").on("click", (e) => {
			this.state.view = e.currentTarget.dataset.view;
			this.state.open = null;
			this.load();
		});
		this.$body.find("[data-dan], [data-gacha]").on("change", (e) => {
			this.state[e.currentTarget.hasAttribute("data-dan") ? "dan" : "gacha"] = e.currentTarget.value;
			this.state.open = null;
			this.load();
		});
		this.$body.find("[data-dates-clear]").on("click", () => { this.state.dan = this.state.gacha = ""; this.load(); });
		const $s = this.$body.find(".mp-sp__search");
		$s.on("input", frappe.utils.debounce(() => {
			this.state.q = $s.val();
			this.load().then(() => this.$body.find(".mp-sp__search").trigger("focus"));
		}, 350));
		this.$body.find("[data-open]").on("click", (e) => {
			if ($(e.target).closest("a").length) return; // telefon havolasi — qo'ng'iroq
			this.open(e.currentTarget.dataset.open);
		});
		this.$body.find("[data-unknown-add]").on("click", (e) => {
			const c = (this.data.unknown_calls || []).find((x) => x.name === e.currentTarget.dataset.unknownAdd);
			if (c) this.add_lead_dialog({ telefon: c.telefon || "", ism: c.kontakt_ism || "", qongiroq: c.name });
		});
		if (this.$body.find(".mp-sp__unknown").length) mp.voice_init(this.$body.find(".mp-sp__unknown"));
	}

	// Murojaatlarda yo'q raqam bilan qo'ng'iroqlar — faqat shu menejerniki, 24 soatdan keyin o'chadi
	unknown_html(calls) {
		if (!calls.length) return "";
		const esc = frappe.utils.escape_html;
		const rows = calls.map((c) => `
			<div class="mp-sp__unknown-row">
				<div>
					<b>${c.telefon ? `<a class="mp-sp__tel" href="tel:${esc(c.telefon)}">${esc(c.telefon)}</a>` : __("Raqam kelmagan")}</b>
					${c.kontakt_ism ? `<span class="text-muted"> · ${esc(c.kontakt_ism)}</span>` : ""}
					<div class="text-muted small">${c.yonalish === "Kiruvchi" ? "📥 " + __("Kiruvchi") : "📤 " + __("Chiquvchi")}
						· ${esc(frappe.datetime.str_to_user(c.boshlandi))}${c.davomiyligi ? ` · ${this.duration(c.davomiyligi)}` : ""}
						· ${__("o‘chadi")}: ${esc(frappe.datetime.str_to_user(c.ochadi))}</div>
					${c.yozuv ? mp.voice_note(c.yozuv, {}) : ""}
				</div>
				<button class="btn btn-xs btn-primary" data-unknown-add="${esc(c.name)}">➕ ${__("Murojaat qilish")}</button>
			</div>`).join("");
		return `<details class="mp-sp__unknown" open>
			<summary>📞 ${__("Ro‘yxatda yo‘q raqamlar")} <span class="badge">${calls.length}</span>
				<span class="text-muted small">— ${__("mijoz bo‘lsa «Murojaat qilish» bosing, aks holda 24 soatda o‘chadi. Faqat sizga ko‘rinadi.")}</span></summary>
			${rows}
		</details>`;
	}

	// Murojaatni qo'lda qo'shish: ism, telefon, manzil, tovar. Kelishuv (soni, manzil) — murojaat kartasidagi «Oladi» orqali
	async add_lead_dialog(prefill = {}) {
		let items = [];
		try {
			items = await this.lead_items();
		} catch (e) {
			items = [];
		}
		const labels = new Map(items.map((i) => [`${i.tid ? i.tid + " · " : ""}${i.item_name}`, i.name]));
		const d = new frappe.ui.Dialog({
			title: __("Murojaat qo‘shish"),
			fields: [
				{ fieldname: "telefon", label: __("Telefon raqami"), fieldtype: "Data", reqd: 1, default: prefill.telefon || "",
				  description: __("Masalan: 90 123 45 67") },
				{ fieldname: "ism", label: __("Ism familiya"), fieldtype: "Data", default: prefill.ism || "" },
				{ fieldname: "manzil", label: __("Manzil"), fieldtype: "Data", description: __("Shahar, tuman, ko‘cha — «Oladi»da yetkazish manzili bo‘ladi") },
				{ fieldname: "tovar", label: __("Qaysi tovar bo‘yicha"), fieldtype: "Select", options: ["", ...labels.keys()].join("\n") },
				{ fieldname: "izoh", label: __("Izoh"), fieldtype: "Small Text" },
			],
			primary_action_label: __("Saqlash"),
			primary_action: async (v) => {
				d.get_primary_btn().prop("disabled", true);
				try {
					const r = await frappe.xcall("sotuv_crm.sotuv.murojaat.add_lead", {
						telefon: v.telefon, ism: v.ism || null, manzil: v.manzil || null, izoh: v.izoh || null,
						tovar: labels.get(v.tovar) || null, qongiroq: prefill.qongiroq || null,
					});
					d.hide();
					frappe.show_alert({
						message: (r.existing ? __("Bu raqamdan murojaat bor edi — o‘sha ochildi") : __("Murojaat qo‘shildi"))
							+ (r.calls ? ` · ${__("qo‘ng‘iroqlar ulandi")}: ${r.calls}` : ""),
						indicator: "green",
					}, 6);
					Object.assign(this.state, { view: "hammasi", q: "", dan: "", gacha: "", open: r.name });
					this.load();
				} finally {
					d.get_primary_btn().prop("disabled", false);
				}
			},
		});
		d.show();
	}

	async open(name, scroll = true) {
		this.state.open = name;
		this.$body.find(".mp-sp__row").removeClass("is-open").filter(`[data-open="${CSS.escape(name)}"]`).addClass("is-open");
		const $card = this.$body.find(".mp-sp__card");
		$card.html(`<div class="mp-sp__empty text-muted">${__("Yuklanmoqda…")}</div>`);
		const [d, items] = await Promise.all([frappe.xcall("sotuv_crm.sotuv.murojaat.get_lead", { name }), this.lead_items()]);
		if (this.state.open !== name) return;
		this.lead = d;
		$card.html(this.lead_card(d, items));
		this.bind_lead_card($card, d);
		$card.find("[data-ai-confirm]").on("click", (e) => this.confirm_ai(e.currentTarget.dataset.aiConfirm, d, items));
		if (scroll && window.innerWidth < 900) $card.get(0).scrollIntoView({ behavior: "smooth", block: "start" });
	}

	// AI (sotuv/stt.py): qisqa tahlil ko'rinib turadi, to'liq transkript — bosilganda ochiladi
	ai_html(c) {
		const esc = frappe.utils.escape_html;
		if (c.ai_xulosa || c.transkript) {
			return `<div class="mp-sp__ai">
				${c.ai_xulosa ? `<div class="mp-sp__ai-sum"><span class="mp-sp__ai-tag">AI</span>${esc(c.ai_xulosa).replace(/\n/g, "<br>")}</div>` : ""}
				${c.transkript ? `<details><summary>${__("Transkript")}</summary><div class="mp-sp__ai-text">${esc(c.transkript).replace(/\n/g, "<br>")}</div></details>` : ""}
			</div>`;
		}
		if (c.holat === "Transkripsiya") return `<div class="text-muted small">${__("AI suhbatni matnga aylantirmoqda…")}</div>`;
		return "";
	}

	call_html(c) {
		const esc = frappe.utils.escape_html;
		return `
			<div class="mp-sp__call">
				<div class="small"><b>${c.yonalish === "Kiruvchi" ? "📥 " + __("Kiruvchi") : "📤 " + __("Chiquvchi")}</b>
					<span class="text-muted">· ${esc(frappe.datetime.str_to_user(c.boshlandi))}${c.telefon ? ` · ${esc(c.telefon)}` : ""}</span></div>
				${c.yozuv ? mp.voice_note(c.yozuv, { who: c.menejer_ismi || "" }) : `<span class="text-muted small">${__("Yozuv yo‘q")}</span>`}
				${this.ai_html(c)}
			</div>`;
	}

	// AI bilan suhbat: yozuv (ovozli xabar kabi), xulosa, kelishuv va «AI: … / Mijoz: …» suhbat. «Oladi» bo'lsa —
	// menejer shu yerdan tasdiqlaydi (ai_qongiroq.api.tasdiqlash)
	ai_call_html(c) {
		const esc = frappe.utils.escape_html;
		const norm = (x) => String(x || "").toLowerCase().replace(/[‘’ʻʼ`´']/g, "'").replace(/[^\p{L}\p{N}']+/gu, " ").trim();
		const sec = cint(c.davomiyligi);
		const vaqt = [frappe.datetime.str_to_user(c.boshlandi), sec ? `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}` : ""]
			.filter(Boolean).join(" · ");
		const natija = c.natija ? `<span class="indicator-pill ${MP_RESULT_CLS[c.natija] || "gray"}">${esc(__(c.natija))}</span>` : "";
		const xulosa = c.tahlil_xulosa || c.xulosa;
		const suhbat = c.tahlil_transkript || c.transkript;
		const oladi = c.natija === "Oladi";
		const farq = oladi && c.tahlil_manzil && c.toliq_manzil && norm(c.tahlil_manzil) !== norm(c.toliq_manzil);
		const deal = oladi
			? `<div class="small">🛒 ${esc(c.tovar_nomi || __("Tovar ko‘rsatilmagan"))}${c.soni ? ` × ${cint(c.soni)}` : ""}</div>
				${c.toliq_manzil ? `<div class="small">📍 ${esc(c.toliq_manzil)}</div>` : `<div class="small text-muted">📍 ${__("Manzil yig‘ilmagan")}</div>`}
				${farq ? `<div class="small mp-sp__warn">⚠️ ${__("Yozuv tahlilida manzil boshqacha eshitildi")}: «${esc(c.tahlil_manzil)}» — ${__("tekshiring")}</div>` : ""}`
			: "";
		const action = oladi
			? (cint(c.tasdiqlandi)
				? `<span class="indicator-pill green">✅ ${__("Buyurtma tasdiqlangan")}</span>`
				: `<button class="btn btn-xs btn-primary" data-ai-confirm="${esc(c.name)}">✅ ${__("Buyurtmani tasdiqlash")}</button>`)
			: "";
		return `
			<div class="mp-sp__call mp-sp__aicall">
				<div class="small"><b>🤖 ${__("AI qo‘ng‘iroq")}</b> ${natija}
					<span class="text-muted">· ${esc(vaqt)}${cint(c.brauzer) ? ` · ${__("brauzer sinovi")}` : ""}</span>
					<a class="small" href="/desk/ai-qongiroq/${encodeURIComponent(c.name)}" target="_blank" rel="noopener">${esc(c.name)} ↗</a></div>
				${c.yozuv ? mp.voice_note(c.yozuv, { who: __("AI suhbati") }) : ""}
				${xulosa ? `<div class="mp-sp__ai"><div class="mp-sp__ai-sum"><span class="mp-sp__ai-tag">AI</span>${esc(xulosa).replace(/\n/g, "<br>")}</div></div>`
					: (c.yozuv && c.tahlil_holat !== "Xato" ? `<div class="text-muted small">${__("AI suhbatni tahlil qilmoqda…")}</div>` : "")}
				${deal}
				${suhbat ? `<details><summary class="small">${__("Suhbat (AI va mijoz)")}</summary><div class="mp-sp__chat">${esc(suhbat)}</div></details>` : ""}
				${action}
			</div>`;
	}

	confirm_ai(name, d, items) {
		const c = (d.ai_calls || []).find((x) => x.name === name);
		if (!c) return;
		const dlg = new frappe.ui.Dialog({
			title: __("✅ Buyurtmani tasdiqlash"),
			fields: [
				{ fieldname: "tovar", fieldtype: "Select", label: __("Tovar"), default: c.tovar || "",
					options: [{ value: "", label: __("— tanlanmagan —") }, ...items.map((i) => ({ value: i.name, label: `${i.tid ? i.tid + " · " : ""}${i.item_name}` }))] },
				{ fieldname: "soni", fieldtype: "Int", label: __("Soni"), default: c.soni || 1 },
				{ fieldname: "manzil", fieldtype: "Small Text", label: __("Yetkazish manzili"), default: c.toliq_manzil || "", reqd: 1 },
				{ fieldname: "izoh", fieldtype: "Small Text", label: __("Izoh (ixtiyoriy)") },
			],
			primary_action_label: __("Tasdiqlash"),
			primary_action: async (v) => {
				dlg.get_primary_btn().prop("disabled", true);
				try {
					await frappe.xcall("sotuv_crm.ai_qongiroq.api.tasdiqlash", { name, tovar: v.tovar || null, soni: v.soni, manzil: v.manzil, izoh: v.izoh || null });
					dlg.hide();
					frappe.show_alert({ message: __("Buyurtma tasdiqlandi"), indicator: "green" }, 5);
					this.load(); // ro'yxat va ochiq karta (state.open) qayta yuklanadi
				} finally {
					dlg.get_primary_btn().prop("disabled", false);
				}
			},
		});
		dlg.show();
	}

	// Murojaat kartasi: kim, qaysi kitob bo'yicha, izohi; kelishuv; natija yozish; qo'ng'iroqlar
	lead_card(d, items) {
		const esc = frappe.utils.escape_html;
		const phone = esc(d.telefon || "");
		const item = d.item;
		const sms_text = item && item.url ? `${__("Assalomu alaykum! Siz so‘ragan kitob")}: ${item.item_name} — ${item.url}` : "";
		const logs = d.logs.length
			? d.logs.map((l) => `
				<div class="mp-sp__log">
					<span class="indicator-pill ${MP_RESULT_CLS[l.natija] || "gray"}">${esc(l.natija)}</span>
					<span class="small">${esc(l.kanal)} · ${esc(frappe.datetime.str_to_user(l.creation))} · ${esc(l.menejer_ismi || "")}${l.buyurtma ? ` · <span class="text-muted">${esc(l.buyurtma)}</span>` : ""}</span>
					${l.keyingi_qongiroq ? `<span class="small mp-sp__due">⏰ ${frappe.datetime.str_to_user(l.keyingi_qongiroq)}</span>` : ""}
					${l.izoh ? `<div class="small">${esc(l.izoh)}</div>` : ""}
				</div>`).join("")
			: `<div class="text-muted small">${__("Hali natija yozilmagan")}</div>`;
		const ai_calls = d.ai_calls || [];
		// AI suhbatlari natija yozishdan oldin: menejer avval eshitib/o'qiydi, keyin tasdiqlaydi yoki natija yozadi
		const ai_sec = ai_calls.length
			? `<div class="mp-sp__sec">🤖 ${__("AI suhbatlari")} <span class="text-muted">${ai_calls.length}</span></div>
				<div class="mp-sp__calls">${ai_calls.map((c) => this.ai_call_html(c)).join("")}</div>`
			: "";
		const calls = d.calls.length
			? d.calls.map((c) => this.call_html(c)).join("")
			: `<div class="text-muted small">${__("Bu mijoz bilan hali qo‘ng‘iroq yozuvi yo‘q. Telefondagi ilova yozuvni o‘zi yuboradi.")}</div>`;
		// Oldingi kelishuv («Oladi»): nechta va qayerga
		const deal = ["Oladi", "Buyurtma berdi"].includes(d.holat) && (d.soni || d.manzil)
			? `<div class="mp-sp__pin mp-sp__deal">
				<div class="mp-sp__pin-head"><b>🤝 ${__("Kelishuv")}</b>${d.buyurtma ? `<span class="small text-muted">${__("eski buyurtma")}: ${esc(d.buyurtma)}</span>` : ""}</div>
				<div class="mp-sp__pin-text">${esc(d.tovar_nomi || __("Tovar ko‘rsatilmagan"))}${d.soni ? ` × ${cint(d.soni)}` : ""}</div>
				${d.manzil ? `<div class="small">📍 ${esc(d.manzil)}</div>` : ""}
			</div>`
			: "";
		return `
			<div class="mp-sp__head">
				<div>
					<div class="mp-sp__name">${esc(d.mijoz_ismi || "—")}</div>
					${d.shahar ? `<div class="small text-muted">📍 ${esc(d.shahar)}</div>` : ""}
					<div class="mp-sp__contacts">
						<a class="btn btn-xs btn-default" href="tel:${phone}">📞 ${phone}</a>
						<a class="btn btn-xs btn-default" href="sms:${phone}${sms_text ? `?body=${encodeURIComponent(sms_text)}` : ""}">✉️ SMS${sms_text ? " + " + __("havola") : ""}</a>
					</div>
				</div>
				<div class="mp-sp__total">${mp_lead_pill(d.holat)}
					<div class="small text-muted">${esc(d.name)} · ${esc(d.manba || "")}${d.kampaniya ? ` · ${esc(d.kampaniya)}` : ""}</div>
					<div class="small text-muted">${esc(frappe.datetime.str_to_user(d.created))}</div></div>
			</div>
			<div class="mp-sp__sec">${__("Qaysi tovar bo‘yicha")}</div>
			${item ? `<div class="mp-sp__book-card">
					${item.image ? `<img src="${esc(item.image)}" alt="">` : ""}
					<div><b>${esc(item.item_name)}</b>
						<div class="mp-sp__tid">${__("Tovar ID")}: ${esc(item.tid || item.name)}</div>
						${item.price ? `<div>${this.money(item.price)}</div>` : ""}
						${item.url ? `<a class="small" href="${esc(item.url)}" target="_blank" rel="noopener">${__("Saytda ko‘rish")} ↗</a>` : ""}</div>
				</div>`
				: `<div class="small">${esc(d.tovar_nomi || __("Reklamada tovar ko‘rsatilmagan"))}</div>`}
			${d.izoh ? `<div class="mp-sp__pin"><div class="mp-sp__pin-head"><b>💬 ${__("Mijoz izohi")}</b></div><div class="mp-sp__pin-text">${esc(d.izoh)}</div></div>` : ""}
			${deal}

			${ai_sec}
			<div class="mp-sp__sec">${__("Natija yozish")}</div>
			<div class="mp-sp__form">
				<div class="mp-sp__seg" data-group="kanal">
					<button data-val="Qo‘ng‘iroq" class="is-active">📞 ${__("Qo‘ng‘iroq qilindi")}</button>
					<button data-val="SMS">✉️ ${__("SMS yozildi")}</button>
				</div>
				<div class="mp-sp__seg" data-group="natija">${MP_RESULTS.map((r) => `<button data-val="${r}" class="is-${MP_RESULT_CLS[r]}">${__(r)}</button>`).join("")}</div>
				${this.deal_html(d, items)}
				<label class="small text-muted">${__("Qayta qo‘ng‘iroq sanasi (shu kuni eslatiladi)")}
					<input class="form-control input-sm" type="date" data-next min="${frappe.datetime.get_today()}">
				</label>
				<textarea class="form-control" rows="2" data-izoh placeholder="${__("Izoh: nima dedi, qachon oladi…")}"></textarea>
				<button class="btn btn-primary btn-sm" data-save>${__("Saqlash")}</button>
			</div>
			<div class="mp-sp__sec">${__("Izohlar va natijalar tarixi")} <span class="text-muted">${d.logs.length || ""}</span></div>
			<div class="mp-sp__logs">${logs}</div>
			<div class="mp-sp__sec">${__("Qo‘ng‘iroqlar")} <span class="text-muted">${d.calls.length || ""}</span></div>
			<div class="mp-sp__calls">${calls}</div>`;
	}

	// «Oladi»: mijoz bilan nima kelishildi — tovar, soni, yetkazish manzili (izoh — pastdagi umumiy maydon).
	// Buyurtma yaratilmaydi: hammasi murojaatning o'ziga yoziladi (sotuv/murojaat.save_lead_result)
	deal_html(d, items) {
		const esc = frappe.utils.escape_html;
		const current = d.tovar || "";
		const known = items.some((i) => i.name === current);
		const options = [
			`<option value="">${__("— tovar tanlanmagan —")}</option>`,
			...(current && !known ? [`<option value="${esc(current)}" selected>${esc(d.tovar_nomi || current)}</option>`] : []),
			...items.map((i) => `<option value="${esc(i.name)}" ${i.name === current ? "selected" : ""}>${esc(`${i.tid ? i.tid + " · " : ""}${i.item_name}`)}</option>`),
		].join("");
		return `<div class="mp-sp__order" data-deal-box hidden>
			<div class="small text-muted">${__("Mijoz bilan kelishilgani — murojaatga yoziladi")}</div>
			<label class="small text-muted">${__("Tovar")}
				<select class="form-control input-sm" data-deal-tovar>${options}</select></label>
			<div class="mp-sp__deal-row">
				<span class="small text-muted">${__("Soni")}</span>
				<div class="mp-sp__stepper" title="${__("Soni")}">
					<button type="button" data-deal-minus aria-label="${__("Kamaytirish")}">−</button>
					<input class="form-control input-sm" type="number" min="1" max="999" value="${cint(d.soni) || 1}" data-deal-soni>
					<button type="button" data-deal-plus aria-label="${__("Ko‘paytirish")}">+</button>
				</div>
			</div>
			<label class="small text-muted">${__("Yetkazish manzili: shahar, ko‘cha, uy, mo‘ljal")}
				<textarea class="form-control" rows="2" data-deal-manzil>${esc(d.deal_address || "")}</textarea></label>
		</div>`;
	}

	bind_lead_card($card, d) {
		mp.voice_init($card);
		const pick = { kanal: "Qo‘ng‘iroq", natija: null };
		$card.find(".mp-sp__seg button").on("click", (e) => {
			const $b = $(e.currentTarget);
			const group = $b.closest(".mp-sp__seg").data("group");
			pick[group] = $b.data("val");
			$b.addClass("is-active").siblings().removeClass("is-active");
			if (group === "natija") $card.find("[data-deal-box]").prop("hidden", pick.natija !== "Oladi");
		});
		const $soni = $card.find("[data-deal-soni]");
		$card.find("[data-deal-minus], [data-deal-plus]").on("click", (e) => {
			const next = (parseInt($soni.val(), 10) || 1) + (e.currentTarget.hasAttribute("data-deal-plus") ? 1 : -1);
			$soni.val(Math.min(999, Math.max(1, next)));
		});
		$card.find("[data-save]").on("click", async (e) => {
			if (!pick.natija) return frappe.show_alert({ message: __("Natijani tanlang: Oladi, Olmaydi, Javob bermadi yoki Keyinroq"), indicator: "orange" });
			const deal = pick.natija === "Oladi"
				? {
					tovar: $card.find("[data-deal-tovar]").val() || null,
					soni: Math.min(999, Math.max(1, parseInt($soni.val(), 10) || 1)),
					manzil: ($card.find("[data-deal-manzil]").val() || "").trim() || null,
				}
				: {};
			e.currentTarget.disabled = true;
			try {
				await frappe.xcall("sotuv_crm.sotuv.murojaat.save_lead_result", {
					name: d.name, kanal: pick.kanal, natija: pick.natija,
					izoh: $card.find("[data-izoh]").val() || null,
					keyingi_qongiroq: $card.find("[data-next]").val() || null,
					...deal,
				});
				frappe.show_alert({ message: pick.natija === "Oladi" ? __("Saqlandi — kelishuv murojaatga yozildi") : __("Saqlandi"), indicator: "green" });
				await this.load();
			} finally {
				e.currentTarget.disabled = false;
			}
		});
	}

	money(x) {
		return `${format_number(x || 0, null, 0)} so‘m`;
	}

	duration(sec) {
		sec = cint(sec);
		return sec >= 60 ? `${Math.floor(sec / 60)} daq ${sec % 60} s` : `${sec} s`;
	}

	inject_style() {
		if (document.getElementById("mp-sp-style")) return;
		$(`<style id="mp-sp-style">
			.mp-sp { padding: 4px var(--padding-md, 15px) 40px; }
			.mp-sp__dates { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: -4px 0 8px; }
			.mp-sp__unknown { margin: 0 0 10px; padding: 8px 12px; border: 1px solid var(--orange-200, #fed7aa); border-radius: var(--border-radius-md);
				background: var(--orange-50, #fff7ed); }
			.mp-sp__unknown summary { cursor: pointer; font-weight: 600; }
			.mp-sp__unknown-row { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 8px 0;
				border-top: 1px solid var(--orange-100, #ffedd5); }
			.mp-sp__unknown-row:first-of-type { border-top: 0; }
			.mp-sp__unknown-row .btn { flex: none; }
			.mp-sp__dates input { width: 150px; }
			.mp-sp__stepper { display: inline-flex; align-items: center; flex: none; border: 1px solid var(--border-color); border-radius: 8px; overflow: hidden; background: var(--card-bg); }
			.mp-sp__stepper button { width: 30px; height: 30px; border: 0; background: var(--subtle-fg); color: var(--text-color); font-size: 17px; line-height: 1; cursor: pointer; }
			.mp-sp__stepper button:hover { background: var(--border-color); }
			.mp-sp__stepper input { width: 44px; height: 30px; padding: 0; border: 0; border-radius: 0; text-align: center; -moz-appearance: textfield; }
			.mp-sp__stepper input::-webkit-outer-spin-button, .mp-sp__stepper input::-webkit-inner-spin-button { -webkit-appearance: none; margin: 0; }
			.mp-sp__book { color: var(--heading-color); font-size: var(--text-sm); max-width: 220px; overflow: hidden; text-overflow: ellipsis; }
			.mp-sp__tid { font-family: var(--font-stack-monospace, monospace); font-size: 11px; color: var(--text-muted); max-width: 220px; overflow: hidden; text-overflow: ellipsis; user-select: all; }
			.mp-sp__book-card { display: flex; gap: 10px; align-items: center; padding: 8px; border: 1px solid var(--border-color); border-radius: var(--border-radius-md); }
			.mp-sp__book-card img { width: 52px; height: 52px; object-fit: cover; border-radius: 6px; }
			.mp-sp__top { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between; margin-bottom: 6px; }
			.mp-sp__tabs { display: flex; flex-wrap: wrap; gap: 6px; }
			.mp-sp__tabs button { border: 1px solid var(--border-color); background: var(--card-bg); border-radius: 16px; padding: 5px 12px; font-size: var(--text-sm); color: var(--text-muted); }
			.mp-sp__tabs button span { margin-left: 4px; font-weight: 600; }
			.mp-sp__tabs-sep { width: 1px; align-self: stretch; margin: 4px 2px; background: var(--border-color); }
			.mp-sp__dot { display: inline-block; width: 8px; height: 8px; margin-right: 6px; border-radius: 50%; background: var(--c); vertical-align: 1px; }
			.mp-sp__tabs button.is-active { background: var(--text-color); border-color: var(--text-color); color: var(--fg-color, var(--card-bg)); }
			.mp-sp__tabs button.is-due:not(.is-active) { border-color: var(--orange-500, #f97316); color: var(--orange-600, #ea580c); }
			.mp-sp__search { max-width: 300px; }
			.mp-sp__shop { margin-bottom: 10px; }
			.mp-sp__grid { display: grid; grid-template-columns: minmax(0, 5fr) minmax(0, 6fr); gap: 14px; align-items: start; }
			.mp-sp__list, .mp-sp__card { border: 1px solid var(--border-color); border-radius: var(--border-radius-lg); background: var(--card-bg); }
			.mp-sp__list { max-height: calc(100vh - 220px); overflow: auto; }
			.mp-sp__card { padding: 14px 16px; position: sticky; top: 70px; max-height: calc(100vh - 90px); overflow: auto; }
			.mp-sp__empty { padding: 40px 10px; text-align: center; }
			.mp-sp__row { display: flex; gap: 10px; justify-content: space-between; padding: 10px 14px; border-top: 1px solid var(--border-color); cursor: pointer; }
			.mp-sp__row:first-child { border-top: 0; }
			.mp-sp__row:hover { background: var(--subtle-fg); }
			.mp-sp__row.is-open { background: var(--bg-blue); }
			.mp-sp__row { border-left: 4px solid transparent; }
			.mp-sp__row--purple { border-left-color: var(--purple-500, #8b5cf6); }
			.mp-sp__row--orange { border-left-color: var(--orange-500, #f97316); }
			.mp-sp__row--blue { border-left-color: var(--blue-500, #3b82f6); }
			.mp-sp__row--green { border-left-color: var(--green-500, #22c55e); }
			.mp-sp__row--red { border-left-color: var(--red-500, #ef4444); opacity: .75; }
			.mp-sp__row .indicator-pill { font-size: 11px; padding: 1px 6px; }
			.mp-sp__shop { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
			.mp-sp__row-main { min-width: 0; display: grid; gap: 1px; }
			.mp-sp__row-main b { color: var(--heading-color); }
			.mp-sp__tel { font-size: var(--text-sm); justify-self: start; }
			.mp-sp__row-side { display: grid; justify-items: end; align-content: start; gap: 4px; white-space: nowrap; }
			.mp-sp__due { color: var(--orange-600, #ea580c); font-size: var(--text-xs); }
			.mp-sp__head { display: flex; gap: 10px; justify-content: space-between; align-items: flex-start; }
			.mp-sp__name { font-size: var(--text-xl); font-weight: 700; color: var(--heading-color); }
			.mp-sp__contacts { display: flex; gap: 6px; margin-top: 4px; }
			.mp-sp__total { text-align: right; } .mp-sp__total b { font-size: var(--text-lg); }
			.mp-sp__conf { margin-top: 4px; color: var(--text-muted); }
			.mp-sp__conf.is-ok { color: var(--green-600, #16a34a); }
			.mp-sp__pin { margin-top: 12px; padding: 10px 12px; border-radius: var(--border-radius-md); background: var(--bg-yellow, #fef9c3);
				border-left: 4px solid var(--yellow-500, #eab308); display: grid; gap: 4px; }
			.mp-sp__pin-head { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
			.mp-sp__pin-text { white-space: pre-wrap; color: var(--heading-color); }
			.mp-sp__note-line { color: var(--text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
			.mp-sp__log > div { white-space: pre-wrap; }
			.mp-sp__sec { margin: 16px 0 6px; font-size: var(--text-xs); font-weight: 600; text-transform: uppercase; color: var(--text-muted); letter-spacing: .04em; }
			.mp-sp__form { display: grid; gap: 8px; padding: 10px; border-radius: var(--border-radius-md); background: var(--subtle-fg); }
			.mp-sp__seg { display: flex; flex-wrap: wrap; gap: 6px; }
			.mp-sp__seg button { border: 1px solid var(--border-color); background: var(--card-bg); border-radius: 8px; padding: 6px 10px; font-size: var(--text-sm); }
			.mp-sp__seg button.is-active { border-color: var(--primary); box-shadow: 0 0 0 1px var(--primary); font-weight: 600; }
			.mp-sp__seg button.is-green.is-active { background: var(--bg-green); } .mp-sp__seg button.is-red.is-active { background: var(--bg-red); }
			.mp-sp__seg button.is-orange.is-active { background: var(--bg-orange); } .mp-sp__seg button.is-blue.is-active { background: var(--bg-blue); }
			.mp-sp__form input[type=date] { max-width: 200px; margin-top: 2px; }
			.mp-sp__order { display: grid; gap: 8px; padding: 10px; border: 1px solid var(--green-300, #86efac); border-radius: var(--border-radius-md); background: var(--card-bg); }
			.mp-sp__call { padding: 6px 0; border-top: 1px solid var(--border-color); display: grid; gap: 4px; }
			.mp-sp__call:first-child { border-top: 0; }
			.mp-sp__call .btn { justify-self: start; }
			.mp-sp__ai { display: grid; gap: 4px; padding: 8px 10px; border-radius: var(--border-radius-md); background: var(--subtle-fg); font-size: var(--text-sm); }
			.mp-sp__ai-sum { line-height: 1.5; }
			.mp-sp__ai-tag { display: inline-block; margin-right: 6px; padding: 0 6px; border-radius: 4px; background: var(--blue-100, #dbeafe);
				color: var(--blue-700, #1d4ed8); font-size: var(--text-xs); font-weight: 600; }
			.mp-sp__ai summary { cursor: pointer; color: var(--text-muted); font-size: var(--text-xs); }
			.mp-sp__chat { margin-top: 4px; max-height: 320px; overflow-y: auto; white-space: pre-wrap; padding: 8px 10px;
				border-radius: var(--border-radius-md); background: var(--control-bg); color: var(--text-color); font-size: var(--text-sm); }
			.mp-sp__warn { color: var(--text-on-orange, #b45309); }
			.mp-sp__ai-text { margin-top: 4px; max-height: 260px; overflow-y: auto; white-space: normal; color: var(--text-color); }
			.mp-sp__log { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; padding: 6px 0; border-top: 1px solid var(--border-color); }
			.mp-sp__log:first-child { border-top: 0; } .mp-sp__log > div { flex-basis: 100%; }
			.mp-sp__deal { background: var(--bg-green); border-left-color: var(--green-500, #22c55e); }
			.mp-sp__deal-row { display: flex; gap: 10px; align-items: center; }
			.mp-sp__order select { margin-top: 2px; }
			@media (max-width: 900px) {
				.mp-sp__grid { grid-template-columns: 1fr; }
				.mp-sp__list { max-height: 50vh; }
				.mp-sp__card { position: static; max-height: none; }
				.mp-sp__search { max-width: none; flex: 1 1 100%; }
			}
		</style>`).appendTo(document.head);
	}
}
