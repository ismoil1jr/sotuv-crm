// Qo'ng'iroq AI agent: AI mijozga o'zi qo'ng'iroq qiladi (OpenAI GPT-Live + Twilio SIP), admin jonli kuzatadi va
// eshitadi, tugagach yozuv, transkript, yig'ilgan manzil va natijani ko'radi, buyurtmani tasdiqlaydi (ai_qongiroq/api.py).
// Sinov uchun: «Brauzerdan sinash» — mikrofon orqali mijoz o'rnida gapirasiz (faqat OpenAI kaliti kerak),
// «Simulyatsiya» — kalitsiz soxta suhbat.

frappe.pages["ai-qongiroq-agent"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Qo‘ng‘iroq AI agent"), single_column: true });
	wrapper.aiq = new AIQongiroqAgent(page);
};

frappe.pages["ai-qongiroq-agent"].on_page_show = function (wrapper) {
	const open = frappe.utils.get_query_params().qongiroq;
	if (!wrapper.aiq) return;
	if (open) {
		wrapper.aiq.state.open = open;
		window.history.replaceState(null, "", window.location.pathname);
	}
	wrapper.aiq.load();
};

const AIQ_API = "sotuv_crm.ai_qongiroq.api.";
const AIQ_DT = "AI Qongiroq";
const AIQ_LIVE = ["Navbatda", "Jiringlamoqda", "Gaplashmoqda"];
const AIQ_HOLAT_CLS = { Navbatda: "gray", Jiringlamoqda: "orange", Gaplashmoqda: "blue", Tugadi: "green", "Javob bermadi": "yellow", Xato: "red" };
const AIQ_NATIJA_CLS = { Oladi: "green", Olmaydi: "red", Keyinroq: "blue", "Javob bermadi": "orange" };
const AIQ_VIEWS = [
	["jonli", "🔴 Jonli"],
	["tasdiq", "✅ Tasdiq kutmoqda"],
	["bugun", "Bugun"],
	["hammasi", "Hammasi"],
];
const AIQ_SABAB = {
	remote_hangup: "Mijoz go‘shakni qo‘ydi",
	close_requested: "Tugatildi",
	expired: "OpenAI vaqt chegarasi",
	content: "Xavfsizlik filtri to‘xtatdi",
	connection_lost: "Aloqa uzildi",
};
const AIQ_MANZIL = [
	["viloyat", "Viloyat"],
	["tuman", "Tuman / shahar"],
	["mahalla", "Mahalla"],
	["kocha", "Ko‘cha"],
	["uy", "Uy"],
	["xonadon", "Xonadon"],
	["moljal", "Mo‘ljal"],
];
const AIQ_ASBOB = {
	katalogdan_qidirish: "🔎 Katalogdan qidirdi",
	manzilni_saqlash: "📍 Manzilni saqladi",
	manzilni_tasdiqlash: "✅ Manzil tasdiqlandi",
	natijani_saqlash: "📝 Natijani yozdi",
	qongiroqni_tugatish: "📴 Qo‘ng‘iroqni tugatdi",
};
const aiq_esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
const aiq_pill = (text, cls) => (text ? `<span class="indicator-pill ${cls || "gray"}">${aiq_esc(__(text))}</span>` : "");
const aiq_mmss = (sec) => {
	sec = Math.max(0, Math.round(sec || 0));
	return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
};

class AIQongiroqAgent {
	constructor(page) {
		this.page = page;
		this.state = { view: "hammasi", q: "", open: null };
		this.cur = null;
		this.status = {};
		this.anchor = {};
		this.page.set_primary_action(__("Qo‘ng‘iroq qilish"), () => this.call_dialog(), "call");
		this.page.set_secondary_action(__("Yangilash"), () => this.load(), "refresh");
		this.page.add_inner_button(__("🎙 Brauzerdan sinash"), () => this.browser_dialog());
		this.page.add_inner_button(__("🧪 Simulyatsiya"), () => this.call_dialog(true));
		this.$body = $(`<div class="aiq"></div>`).appendTo(page.main);
		this.inject_style();
		this.render_shell();
		this.bind_realtime();
		this.timer = setInterval(() => this.update_timer(), 1000);
	}

	// ---------- ma'lumot ----------

	async load() {
		const [status, rows] = await Promise.all([
			frappe.xcall(AIQ_API + "holat"),
			frappe.xcall(AIQ_API + "royxat", { view: this.state.view, q: this.state.q || null }),
		]);
		this.status = status;
		this.rows = rows;
		if (status.admin && !this.settings_btn) this.settings_btn = this.page.add_inner_button(__("⚙ Sozlash"), () => this.settings_dialog());
		this.render_status();
		this.render_tabs();
		this.render_list();
		const open = this.state.open || (this.cur && this.cur.name);
		if (open) this.open(open, false);
		else if (!this.cur) this.render_empty_detail();
	}

	schedule_list() {
		clearTimeout(this.list_timer);
		this.list_timer = setTimeout(() => this.load_list(), 600);
	}

	async load_list() {
		const [status, rows] = await Promise.all([
			frappe.xcall(AIQ_API + "holat"),
			frappe.xcall(AIQ_API + "royxat", { view: this.state.view, q: this.state.q || null }),
		]);
		this.status = status;
		this.rows = rows;
		this.render_status();
		this.render_tabs();
		this.render_list();
	}

	async open(name, scroll = true) {
		this.state.open = null;
		const data = await frappe.xcall(AIQ_API + "qongiroq", { name });
		if (this.cur && this.cur.name !== name && this.listening) this.stop_listen();
		this.cur = data;
		this.subscribe(name);
		this.render_detail();
		this.$list.find(".aiq-item").removeClass("is-open").filter(`[data-name="${CSS.escape(name)}"]`).addClass("is-open");
		if (scroll && window.innerWidth < 900) this.$detail[0].scrollIntoView({ behavior: "smooth" });
	}

	subscribe(name) {
		if (this.subscribed === name) return;
		if (this.subscribed) frappe.realtime.doc_unsubscribe(AIQ_DT, this.subscribed);
		this.subscribed = name;
		// frappe doc_subscribe soniyasiga bittadan ortig'ini jim tashlab yuboradi — navbat bo'shaguncha kutamiz
		const go = () => {
			if (this.subscribed !== name) return;
			if (frappe.flags.doc_subscribe) return setTimeout(go, 1100);
			frappe.realtime.doc_subscribe(AIQ_DT, name);
		};
		go();
	}

	// ---------- realtime ----------

	bind_realtime() {
		frappe.realtime.doctype_subscribe(AIQ_DT);
		frappe.realtime.on("list_update", (d) => d && d.doctype === AIQ_DT && this.schedule_list());
		frappe.realtime.on("ai_qongiroq_holat", (d) => this.on_holat(d));
		frappe.realtime.on("ai_qongiroq_gap", (d) => this.on_gap(d));
		frappe.realtime.on("ai_qongiroq_asbob", (d) => this.on_asbob(d));
		frappe.realtime.on("ai_qongiroq_ovoz", (d) => this.play(d));
	}

	is_cur(d) {
		return d && this.cur && d.name === this.cur.name;
	}

	on_holat(d) {
		this.schedule_list();
		if (!this.is_cur(d)) return;
		if (d.tugadi) {
			if (this.listening) this.stop_listen();
			return this.open(d.name, false); // yozuv, narx, yakuniy holat
		}
		Object.assign(this.cur, d);
		if (d.javob_berdi) this.cur.javob_berdi = d.javob_berdi;
		this.render_head();
	}

	on_gap(d) {
		if (!this.is_cur(d)) return;
		const lines = this.cur.gaplar || (this.cur.gaplar = []);
		if (d.i > lines.length) return this.refresh_soon(); // oldingi gap(lar) tushib qolgan — to'liq qayta yuklanadi
		// Hodisa gapning to'liq matnini olib keladi — o'rtada ochilgan sahifada ham matn to'g'ri tiklanadi
		lines[d.i] = { kim: d.kim, matn: d.matn != null ? d.matn : ((lines[d.i] && lines[d.i].matn) || "") + (d.delta || "") };
		const $msgs = this.$detail.find(".aiq-msgs");
		$msgs.find(".aiq-empty").remove();
		let $line = $msgs.find(`[data-i="${d.i}"]`);
		if (!$line.length) $line = $(this.msg_html(lines[d.i], d.i)).appendTo($msgs);
		else $line.find(".aiq-msg-text").text(lines[d.i].matn);
		const el = $msgs[0];
		if (el.scrollHeight - el.scrollTop - el.clientHeight < 160) el.scrollTop = el.scrollHeight;
	}

	on_asbob(d) {
		if (!this.is_cur(d)) return;
		Object.assign(this.cur, d.maydonlar || {});
		(this.cur.jurnal || (this.cur.jurnal = [])).push({ asbob: d.asbob, args: d.args, natija: d.natija, ms: null });
		this.render_cards();
	}

	refresh_soon() {
		clearTimeout(this.refresh_timer);
		this.refresh_timer = setTimeout(() => this.cur && this.open(this.cur.name, false), 800);
	}

	// ---------- render ----------

	render_shell() {
		this.$body.html(`
			<div class="aiq-status"></div>
			<div class="aiq-top">
				<div class="aiq-tabs"></div>
				<input class="form-control aiq-search" type="search" placeholder="${__("Ism, telefon yoki raqam…")}">
			</div>
			<div class="aiq-grid">
				<div class="aiq-list"></div>
				<div class="aiq-detail"></div>
			</div>`);
		this.$status = this.$body.find(".aiq-status");
		this.$tabs = this.$body.find(".aiq-tabs");
		this.$list = this.$body.find(".aiq-list");
		this.$detail = this.$body.find(".aiq-detail");
		this.$body.find(".aiq-search").on("input", frappe.utils.debounce((e) => {
			this.state.q = e.target.value;
			this.load_list();
		}, 350));
		this.$tabs.on("click", "button", (e) => {
			this.state.view = $(e.currentTarget).data("view");
			this.load_list();
		});
		this.$list.on("click", ".aiq-item", (e) => this.open($(e.currentTarget).data("name")));
		this.$status.on("click", "[data-settings]", () => this.settings_dialog());
	}

	render_status() {
		const s = this.status;
		const today = s.bugun || {};
		const phone_ok = !(s.kamchiliklar || []).length;
		const browser_ok = !(s.brauzer_kamchiliklar || []).length;
		const fix = s.admin ? ` <a href="#" data-settings>${__("⚙ Sozlash")}</a>` : "";
		this.$status.html(`
			<div class="aiq-chips">
				<span class="aiq-chip ${browser_ok ? "ok" : "warn"}" title="${aiq_esc((s.brauzer_kamchiliklar || []).join("; "))}">
					🎙 ${__("Brauzer sinovi")}: ${browser_ok ? __("tayyor") : __("OpenAI kalit kerak")}</span>
				<span class="aiq-chip ${phone_ok && s.yoqilgan ? "ok" : "warn"}" title="${aiq_esc((s.kamchiliklar || []).join("; "))}">
					📞 ${__("Telefon")}: ${phone_ok ? (s.yoqilgan ? __("tayyor") : __("o‘chiq")) : __("sozlanmagan")}</span>
				<span class="aiq-chip">${s.rejim === "Ishchi" ? "🟢 " + __("Ishchi rejim") : "🧪 " + __("Sinov rejimi")}</span>
				<span class="aiq-chip">${__("Avtomatik")}: ${s.avto ? __("yoqilgan") : __("o‘chiq")}</span>
				<span class="aiq-chip aiq-chip-stat">${__("Bugun")}: <b>${today.soni || 0}</b> ${__("qo‘ng‘iroq")} · <b>${today.daqiqa || 0}</b> ${__("daq")} ·
					<b>$${(today.narx || 0).toFixed(2)}</b> · ${__("Oladi")}: <b>${today.oladi || 0}</b></span>
			</div>
			${!phone_ok && (s.kamchiliklar || []).length ? `<div class="aiq-hint text-muted small">📞 ${aiq_esc(s.kamchiliklar.join(" · "))}${fix}</div>` : ""}`);
	}

	render_tabs() {
		const counts = this.status.sonlar || {};
		this.$tabs.html(AIQ_VIEWS.map(([v, label]) => `
			<button class="${this.state.view === v ? "is-active" : ""}" data-view="${v}">${__(label)}${counts[v] ? ` <span>${counts[v]}</span>` : ""}</button>`).join(""));
	}

	render_list() {
		const rows = this.rows || [];
		if (!rows.length) {
			this.$list.html(`<div class="aiq-empty text-muted">${__("Qo‘ng‘iroq yo‘q.")}<br>${__("«🎙 Brauzerdan sinash» yoki «🧪 Simulyatsiya» bilan boshlang.")}</div>`);
			return;
		}
		const open = this.cur && this.cur.name;
		this.$list.html(rows.map((r) => {
			const live = AIQ_LIVE.includes(r.holat);
			const tags = [r.simulyatsiya ? "🧪" : "", r.brauzer ? "🎙" : "", r.avto ? "⚡" : ""].join("");
			return `<button class="aiq-item ${live ? "is-live" : ""} ${r.name === open ? "is-open" : ""}" data-name="${aiq_esc(r.name)}">
				<div class="aiq-item-top">
					<b>${live ? `<i class="aiq-dot"></i>` : ""}${aiq_esc(r.mijoz_ismi || r.telefon || r.name)}</b>
					<span class="text-muted small">${tags} ${aiq_esc(frappe.datetime.prettyDate(r.creation))}</span>
				</div>
				<div class="aiq-item-sub text-muted small">${aiq_esc(r.telefon || "")}${r.tovar_nomi ? " · " + aiq_esc(r.tovar_nomi) : ""}${r.davomiyligi ? " · " + aiq_mmss(r.davomiyligi) : ""}</div>
				<div class="aiq-item-pills">${aiq_pill(r.holat, AIQ_HOLAT_CLS[r.holat])} ${aiq_pill(r.natija, AIQ_NATIJA_CLS[r.natija])}
					${r.manzil_tasdiqlandi ? `<span class="small">📍✓</span>` : ""} ${r.tasdiqlandi ? `<span class="small">✅</span>` : ""}</div>
			</button>`;
		}).join(""));
	}

	render_empty_detail() {
		this.$detail.html(`<div class="aiq-card aiq-welcome">
			<h5>${__("Qo‘ng‘iroq AI agent")}</h5>
			<p>${__("AI murojaat qoldirgan mijozga qo‘ng‘iroq qiladi: qiziqishini aniqlaydi, tovar va sonini so‘raydi, yetkazish manzilini to‘liq yig‘ib, mijozga o‘qib tasdiqlatadi. Buyurtmani menejer bir tugma bilan tasdiqlaydi.")}</p>
			<ol>
				<li>${__("«⚙ Sozlash» → OpenAI API kalitini kiriting — «🎙 Brauzerdan sinash» darhol ishlaydi (mijoz o‘rnida o‘zingiz gapirasiz).")}</li>
				<li>${__("Haqiqiy telefon qo‘ng‘irog‘i uchun — Twilio SIP trunk (login, parol, raqam).")}</li>
				<li>${__("Kalitsiz ko‘rish uchun — «🧪 Simulyatsiya».")}</li>
			</ol>
		</div>`);
	}

	render_detail() {
		const d = this.cur;
		this.$detail.html(`
			<div class="aiq-head"></div>
			${d.xato ? `<div class="aiq-alert">⚠ ${aiq_esc(d.xato)}</div>` : ""}
			<div class="aiq-dgrid">
				<section class="aiq-card aiq-chat">
					<div class="aiq-card-title">${__("Suhbat")} <span class="text-muted small">${__("AI — chapda, mijoz — o‘ngda")}</span></div>
					<div class="aiq-msgs">${(d.gaplar || []).map((l, i) => this.msg_html(l, i)).join("") ||
						`<div class="aiq-empty text-muted">${AIQ_LIVE.includes(d.holat) ? __("Suhbat boshlanishini kuting…") : __("Transkript yo‘q")}</div>`}</div>
				</section>
				<div class="aiq-side"></div>
			</div>`);
		this.render_head();
		this.render_cards();
		const el = this.$detail.find(".aiq-msgs")[0];
		if (el) el.scrollTop = el.scrollHeight;
	}

	msg_html(line, i) {
		const ai = line.kim === "ai";
		return `<div class="aiq-msg ${ai ? "ai" : "mijoz"}" data-i="${i}">
			<div class="aiq-msg-who">${ai ? "🤖 AI" : "👤 " + __("Mijoz")}</div>
			<div class="aiq-msg-text">${aiq_esc(line.matn)}</div>
		</div>`;
	}

	render_head() {
		const d = this.cur;
		const live = AIQ_LIVE.includes(d.holat);
		const mine_browser = this.browser && this.browser.name === d.name;
		const tags = [d.simulyatsiya ? `<span class="aiq-tag">🧪 ${__("Simulyatsiya")}</span>` : "",
			d.brauzer ? `<span class="aiq-tag">🎙 ${__("Brauzer sinovi")}</span>` : "",
			d.avto ? `<span class="aiq-tag">⚡ ${__("Avtomatik")}</span>` : ""].join(" ");
		const lead = d.murojaat ? ` · <a href="${frappe.utils.get_form_link("Murojaat", d.murojaat)}">${aiq_esc(d.murojaat)}</a>${d.murojaat_holat ? " " + aiq_pill(d.murojaat_holat, "gray") : ""}` : "";
		const $h = this.$detail.find(".aiq-head");
		$h.html(`
			<div>
				<div class="aiq-title">${aiq_esc(d.mijoz_ismi || d.telefon || d.name)} ${tags}</div>
				<div class="text-muted small">${aiq_esc(d.telefon || "")}${lead} · <a href="${frappe.utils.get_form_link(AIQ_DT, d.name)}">${aiq_esc(d.name)}</a></div>
			</div>
			<div class="aiq-actions">
				${aiq_pill(d.holat, AIQ_HOLAT_CLS[d.holat])} ${aiq_pill(d.natija, AIQ_NATIJA_CLS[d.natija])}
				<span class="aiq-timer">${live ? "" : d.davomiyligi ? "⏱ " + aiq_mmss(d.davomiyligi) : ""}</span>
				${live && !d.brauzer ? `<button class="btn btn-xs btn-default" data-listen>${this.listening === d.name ? "🔇 " + __("Eshitishni to‘xtatish") : "🎧 " + __("Jonli eshitish")}</button>` : ""}
				${mine_browser ? `<span class="aiq-tag aiq-mic">🎙 ${__("Mikrofon yoqilgan")}</span>` : ""}
				${live && d.can_write ? `<button class="btn btn-xs btn-danger" data-stop>⏹ ${mine_browser ? __("Tugatish") : __("To‘xtatish")}</button>` : ""}
			</div>`);
		$h.find("[data-listen]").on("click", () => this.toggle_listen());
		$h.find("[data-stop]").on("click", () => this.stop_call());
		this.update_timer();
	}

	update_timer() {
		const d = this.cur;
		if (!d || !AIQ_LIVE.includes(d.holat)) return;
		const start = d.javob_berdi || d.boshlandi;
		if (!start) return;
		const sec = moment(frappe.datetime.now_datetime()).diff(moment(start), "seconds");
		const label = d.holat === "Gaplashmoqda" ? "🔴 " : d.holat === "Jiringlamoqda" ? "📳 " : "⏳ ";
		this.$detail.find(".aiq-timer").text(label + aiq_mmss(sec));
	}

	render_cards() {
		const d = this.cur;
		const $side = this.$detail.find(".aiq-side");
		const rows = AIQ_MANZIL.map(([f, label]) => `<div class="aiq-kv"><span>${__(label)}</span><b>${aiq_esc(d[f] || "—")}</b></div>`).join("");
		const manzil = `<section class="aiq-card">
			<div class="aiq-card-title">📍 ${__("Yetkazish manzili")}
				${d.toliq_manzil ? (d.manzil_tasdiqlandi ? `<span class="aiq-ok">✓ ${__("mijoz tasdiqladi")}</span>` : `<span class="aiq-wait">${__("tasdiqlanmagan")}</span>`) : ""}</div>
			${d.toliq_manzil ? `<div class="aiq-full">${aiq_esc(d.toliq_manzil)}</div>` : `<div class="text-muted small">${__("AI hali manzil yig‘magan")}</div>`}
			<div class="aiq-kvs">${rows}</div>
			${d.xarita ? `<a class="btn btn-xs btn-default" target="_blank" rel="noopener" href="${aiq_esc(d.xarita)}">🗺 ${__("Xaritada ochish")}</a>` : ""}
		</section>`;
		const can_confirm = d.natija === "Oladi" && !d.tasdiqlandi && d.can_write;
		const natija = `<section class="aiq-card">
			<div class="aiq-card-title">📝 ${__("Natija")} ${aiq_pill(d.natija, AIQ_NATIJA_CLS[d.natija])}</div>
			${d.tovar_nomi || d.tovar ? `<div class="aiq-kv"><span>${__("Tovar")}</span><b>${aiq_esc(d.tovar_nomi || d.tovar)} × ${aiq_esc(d.soni || 1)}</b></div>` : ""}
			${d.keyingi_qongiroq ? `<div class="aiq-kv"><span>${__("Qayta qo‘ng‘iroq")}</span><b>${aiq_esc(frappe.datetime.str_to_user(d.keyingi_qongiroq))}</b></div>` : ""}
			${d.xulosa ? `<div class="aiq-note">${aiq_esc(d.xulosa)}</div>` : ""}
			${d.izoh ? `<div class="aiq-note text-muted">${aiq_esc(d.izoh)}</div>` : ""}
			${!d.natija ? `<div class="text-muted small">${__("Natija hali yozilmagan")}</div>` : ""}
			${d.tasdiqlandi ? `<div class="aiq-ok">✅ ${__("Buyurtma tasdiqlangan")} — ${aiq_esc(d.tasdiqlagan || "")}</div>` : ""}
			${can_confirm ? `<button class="btn btn-sm btn-primary" data-confirm>✅ ${__("Buyurtmani tasdiqlash")}</button>` : ""}
		</section>`;
		const yozuv = `<section class="aiq-card">
			<div class="aiq-card-title">🎧 ${__("Yozuv")}</div>
			${d.yozuv ? `<audio controls preload="none" src="${aiq_esc(d.yozuv)}"></audio>
				<div class="text-muted small">${__("Chap quloq — mijoz, o‘ng quloq — AI")}${d.yozuv_manba ? " · " + aiq_esc(d.yozuv_manba) : ""}</div>`
				: `<div class="text-muted small">${AIQ_LIVE.includes(d.holat) ? __("Qo‘ng‘iroq tugagach paydo bo‘ladi") : __("Yozuv yo‘q")}</div>`}
		</section>`;
		const jurnal = (d.jurnal || []).filter((j) => j.asbob || j.xato);
		const journal = `<section class="aiq-card">
			<div class="aiq-card-title">🤖 ${__("AI harakatlari")}</div>
			${jurnal.length ? `<ul class="aiq-log">${jurnal.map((j) => `<li>
				${j.ms != null ? `<span class="text-muted">${aiq_mmss(j.ms / 1000)}</span> ` : ""}
				${j.asbob ? aiq_esc(__(AIQ_ASBOB[j.asbob] || j.asbob)) : "⚠ " + aiq_esc(j.xato)}
				<span class="text-muted small">${aiq_esc(this.log_text(j))}</span></li>`).join("")}</ul>`
				: `<div class="text-muted small">${__("Hali yo‘q")}</div>`}
		</section>`;
		const tech = `<section class="aiq-card aiq-tech">
			<div class="aiq-card-title">⚙ ${__("Texnik")}</div>
			<div class="aiq-kv"><span>${__("Tugash sababi")}</span><b>${aiq_esc(__(AIQ_SABAB[d.tugash_sababi] || d.tugash_sababi || "—"))}</b></div>
			<div class="aiq-kv"><span>${__("OpenAI vaqti")}</span><b>${d.openai_soniya ? aiq_mmss(d.openai_soniya) : "—"}</b></div>
			<div class="aiq-kv"><span>${__("Taxminiy narx")}</span><b>${d.narx ? "$" + Number(d.narx).toFixed(3) : "—"}</b></div>
			<div class="aiq-kv"><span>${__("Session")}</span><b class="small">${aiq_esc(d.session_id || "—")}</b></div>
		</section>`;
		$side.html(manzil + natija + yozuv + journal + tech);
		$side.find("[data-confirm]").on("click", () => this.confirm_dialog());
	}

	log_text(j) {
		const n = j.natija || {};
		if (j.xato) return j.matn || "";
		if (n.xato) return "⚠ " + n.xato;
		if (j.asbob === "manzilni_saqlash") return n.ok ? n.toliq || "" : (n.savollar || [])[0] || "";
		if (j.asbob === "katalogdan_qidirish") return (n.topildi || []).map((t) => `${t.nom} — ${t.narx}`).join("; ") || n.xabar || "";
		if (j.asbob === "natijani_saqlash") return [j.args && j.args.natija, n.eslatma].filter(Boolean).join(" · ");
		if (j.asbob === "qongiroqni_tugatish") return (j.args && j.args.sabab) || "";
		return "";
	}

	// ---------- amallar ----------

	call_dialog(sim = false) {
		const admin = this.status.admin;
		const d = new frappe.ui.Dialog({
			title: sim ? __("🧪 Simulyatsiya — soxta suhbat") : __("📞 AI qo‘ng‘iroq"),
			fields: [
				{ fieldtype: "HTML", options: `<p class="text-muted small">${sim
					? __("OpenAI va Twilio’siz: AI va mijoz suhbati real vaqtda o‘ynab beriladi (ovoz o‘rnida signal). Murojaatga yozilmaydi.")
					: __("AI mijozga hozir qo‘ng‘iroq qiladi. Sinov rejimida faqat ruxsat etilgan raqamlarga.")}</p>` },
				{ fieldname: "murojaat", fieldtype: "Link", options: "Murojaat", label: __("Murojaat"),
					description: __("Tanlansa — raqam, ism va tovar murojaatdan olinadi") },
				{ fieldname: "telefon", fieldtype: "Data", label: __("Yoki telefon raqami"), depends_on: "eval:!doc.murojaat" },
				{ fieldname: "ism", fieldtype: "Data", label: __("Mijoz ismi"), depends_on: "eval:!doc.murojaat" },
				...(admin ? [{ fieldname: "shop", fieldtype: "Link", options: "Shop", label: __("Do‘kon (katalog shundan)"), depends_on: "eval:!doc.murojaat" }] : []),
			],
			primary_action_label: sim ? __("Boshlash") : __("Qo‘ng‘iroq qilish"),
			primary_action: async (v) => {
				const name = await frappe.xcall(AIQ_API + "boshlash", { ...v, simulyatsiya: sim ? 1 : 0 });
				d.hide();
				this.state.open = name;
				this.state.view = "hammasi";
				this.load();
			},
		});
		d.show();
	}

	browser_dialog() {
		if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.RTCPeerConnection) {
			frappe.msgprint(__("Mikrofon faqat xavfsiz manzilda ishlaydi: sahifani <b>http://localhost:8003</b> yoki https orqali oching."));
			return;
		}
		if (this.browser) return frappe.msgprint(__("Brauzer sinovi allaqachon ketyapti"));
		const admin = this.status.admin;
		const d = new frappe.ui.Dialog({
			title: __("🎙 Brauzerdan sinash"),
			fields: [
				{ fieldtype: "HTML", options: `<p class="text-muted small">${__("Mikrofon orqali <b>mijoz o‘rnida</b> o‘zingiz gapirasiz: AI xuddi telefondagidek salom beradi, tovar va manzilni so‘raydi. Transkript, manzil, natija va yozuv shu sahifada chiqadi. Twilio kerak emas — faqat OpenAI kalit. Murojaatga yozilmaydi.")}</p>` },
				{ fieldname: "murojaat", fieldtype: "Link", options: "Murojaat", label: __("Murojaat (ixtiyoriy)"),
					description: __("Tanlansa — AI shu mijoz va tovar haqida gapiradi") },
				{ fieldname: "ism", fieldtype: "Data", label: __("Mijoz ismi"), depends_on: "eval:!doc.murojaat" },
				...(admin ? [{ fieldname: "shop", fieldtype: "Link", options: "Shop", label: __("Do‘kon (katalog shundan)"), depends_on: "eval:!doc.murojaat" }] : []),
			],
			primary_action_label: __("🎙 Boshlash"),
			primary_action: async (v) => {
				d.disable_primary_action();
				try {
					await this.start_browser(v);
					d.hide();
				} catch (e) {
					d.enable_primary_action();
					this.cleanup_browser();
					if (e && e.message) frappe.msgprint({ title: __("Sinov boshlanmadi"), message: aiq_esc(e.message), indicator: "red" });
				}
			},
		});
		d.show();
	}

	async start_browser(values) {
		const pc = new RTCPeerConnection();
		const audio = new Audio();
		audio.autoplay = true;
		pc.addEventListener("track", (e) => {
			audio.srcObject = new MediaStream([e.track]);
			audio.play().catch(() => frappe.show_alert({ message: __("Ovozni eshitish uchun sahifani bir marta bosing"), indicator: "orange" }));
		});
		const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
		this.browser = { pc, mic, audio, dc: null, name: null };
		mic.getAudioTracks().forEach((t) => pc.addTrack(t, mic));
		// Hodisalar kanali offer'dan oldin ochiladi (OpenAI talabi); suhbatni server sideband orqali kuzatadi
		const dc = pc.createDataChannel("oai-events");
		this.browser.dc = dc;
		dc.addEventListener("message", ({ data }) => {
			try {
				if (JSON.parse(data).type === "session.closed") this.cleanup_browser();
			} catch (e) {
				// JSON emas — e'tiborsiz
			}
		});
		await pc.setLocalDescription(await pc.createOffer());
		await new Promise((resolve) => {
			if (pc.iceGatheringState === "complete") return resolve();
			const t = setTimeout(resolve, 5000);
			pc.addEventListener("icegatheringstatechange", () => {
				if (pc.iceGatheringState === "complete") {
					clearTimeout(t);
					resolve();
				}
			});
		});
		const r = await frappe.xcall(AIQ_API + "brauzer_boshlash", { ...values, sdp: pc.localDescription.sdp });
		this.browser.name = r.name;
		await pc.setRemoteDescription({ type: "answer", sdp: r.sdp });
		pc.addEventListener("connectionstatechange", () => {
			if (["failed", "closed"].includes(pc.connectionState)) this.cleanup_browser();
		});
		this.state.open = r.name;
		this.state.view = "hammasi";
		this.load();
	}

	cleanup_browser() {
		const b = this.browser;
		if (!b) return;
		this.browser = null;
		clearTimeout(b.close_timer);
		b.mic && b.mic.getTracks().forEach((t) => t.stop());
		try {
			b.dc && b.dc.close();
			b.pc && b.pc.close();
		} catch (e) {
			// allaqachon yopilgan
		}
		if (b.audio) b.audio.srcObject = null;
		if (this.cur && this.cur.name === b.name) this.render_head();
	}

	async stop_call() {
		const d = this.cur;
		const b = this.browser;
		if (b && b.name === d.name && b.dc && b.dc.readyState === "open") {
			b.dc.send(JSON.stringify({ type: "session.close" }));
			b.close_timer = setTimeout(() => this.cleanup_browser(), 15000);
		}
		await frappe.xcall(AIQ_API + "toxtatish", { name: d.name });
		frappe.show_alert({ message: __("To‘xtatilmoqda…"), indicator: "orange" });
	}

	confirm_dialog() {
		const c = this.cur;
		const d = new frappe.ui.Dialog({
			title: __("✅ Buyurtmani tasdiqlash"),
			fields: [
				{ fieldtype: "HTML", options: `<p class="text-muted small">${c.simulyatsiya || c.brauzer
					? __("Sinov qo‘ng‘irog‘i: faqat shu yozuv belgilanadi, murojaatga yozilmaydi.")
					: __("Murojaat «Buyurtma berdi» bo‘ladi, tovar, soni va manzil murojaatga yoziladi.")}</p>` },
				{ fieldname: "tovar", fieldtype: "Link", options: "Item", label: __("Tovar"), default: c.tovar },
				{ fieldname: "soni", fieldtype: "Int", label: __("Soni"), default: c.soni || 1 },
				{ fieldname: "manzil", fieldtype: "Small Text", label: __("Yetkazish manzili"), default: c.toliq_manzil, reqd: 1 },
				{ fieldname: "izoh", fieldtype: "Small Text", label: __("Izoh (ixtiyoriy)") },
			],
			primary_action_label: __("Tasdiqlash"),
			primary_action: async (v) => {
				await frappe.xcall(AIQ_API + "tasdiqlash", { name: c.name, ...v });
				d.hide();
				frappe.show_alert({ message: __("Buyurtma tasdiqlandi"), indicator: "green" });
				this.open(c.name, false);
				this.load_list();
			},
		});
		d.show();
	}

	async settings_dialog() {
		const s = await frappe.xcall(AIQ_API + "sozlamalar");
		const save = async (v) => frappe.xcall(AIQ_API + "sozlamalarni_saqlash", { values: v });
		const d = new frappe.ui.Dialog({
			title: __("⚙ AI qo‘ng‘iroq — sozlash"),
			size: "large",
			fields: [
				{ fieldtype: "Section Break", label: __("1. OpenAI — brauzer sinovi uchun shuning o‘zi yetarli") },
				// length: OpenAI loyiha kalitlari (sk-proj-…) ~164 belgi — standart 140 kesib qo'yardi
				{ fieldname: "openai_api_kalit", fieldtype: "Password", label: __("OpenAI API kalit"), length: 500,
					description: s.openai_api_kalit_bor ? __("✓ Kalit saqlangan. O‘zgartirish uchun yangisini kiriting, aks holda bo‘sh qoldiring.")
						: __("platform.openai.com → API keys → Create new secret key (sk-…)") },
				{ fieldname: "live_model", fieldtype: "Data", label: __("Ovozli model"), default: s.live_model || "gpt-live-1" },
				{ fieldname: "ovoz", fieldtype: "Data", label: __("Ovoz"), default: s.ovoz || "marin" },
				{ fieldtype: "Column Break" },
				{ fieldname: "backend_model", fieldtype: "Data", label: __("Backend model (asboblar)"), default: s.backend_model || "gpt-6-luna" },
				{ fieldname: "store", fieldtype: "Check", label: __("Yozuvni OpenAI’da ham saqlash"), default: s.store },
				{ fieldname: "qoshimcha_korsatma", fieldtype: "Small Text", label: __("AI uchun qo‘shimcha ko‘rsatma"), default: s.qoshimcha_korsatma },
				{ fieldtype: "Section Break", label: __("2. Twilio — haqiqiy telefon qo‘ng‘irog‘i uchun"),
					description: __("Kerak: Upgrade qilingan Twilio akkaunt. Account SID va Auth Token’ni kiriting — SIP trunk, login-parol, O‘zbekistonga ruxsat va raqamni «⚡ Twilio’ni avtomatik sozlash» o‘zi qiladi.") },
				{ fieldname: "twilio_account_sid", fieldtype: "Data", label: __("Twilio Account SID"), default: s.twilio_account_sid,
					description: __("Twilio Console → Account Info → Account SID (AC…)") },
				{ fieldtype: "Column Break" },
				{ fieldname: "twilio_auth_token", fieldtype: "Password", label: __("Twilio Auth Token"), length: 500,
					description: s.twilio_auth_token_bor ? __("✓ Token saqlangan") : __("Twilio Console → Account Info → Auth Token") },
				{ fieldname: "twilio_btn", fieldtype: "Button", label: __("⚡ Twilio’ni avtomatik sozlash"),
					click: () => this.twilio_setup(d, save) },
				{ fieldtype: "Section Break", label: __("SIP trunk (avtomatik sozlash o‘zi to‘ldiradi)"), collapsible: 1, collapsible_depends_on: "eval:0" },
				{ fieldname: "sip_host", fieldtype: "Data", label: __("Termination SIP URI"), default: s.sip_host,
					description: __("Twilio → Elastic SIP Trunking → Termination, masalan pandoo.pstn.twilio.com (Secure Trunking yoqilgan)") },
				{ fieldname: "sip_port", fieldtype: "Int", label: __("Port"), default: s.sip_port || 5061 },
				{ fieldname: "chiquvchi_raqam", fieldtype: "Data", label: __("Chiquvchi raqam (caller ID)"), default: s.chiquvchi_raqam,
					description: __("Twilio’dagi raqam: +14155550100") },
				{ fieldtype: "Column Break" },
				{ fieldname: "sip_login", fieldtype: "Data", label: __("SIP login"), default: s.sip_login },
				{ fieldname: "sip_parol", fieldtype: "Password", label: __("SIP parol"), length: 500,
					description: s.sip_parol_bor ? __("✓ Parol saqlangan") : "" },
				{ fieldtype: "Section Break", label: __("3. Rejim") },
				{ fieldname: "yoqilgan", fieldtype: "Check", label: __("Telefon qo‘ng‘iroqlari yoqilgan"), default: s.yoqilgan },
				{ fieldname: "rejim", fieldtype: "Select", options: "Sinov\nIshchi", label: __("Rejim"), default: s.rejim || "Sinov" },
				{ fieldname: "sinov_raqamlar", fieldtype: "Small Text", label: __("Sinov raqamlari (har qatorda bittadan)"), default: s.sinov_raqamlar },
				{ fieldtype: "Column Break" },
				{ fieldname: "avto_qongiroq", fieldtype: "Check", label: __("Yangi murojaatga avtomatik qo‘ng‘iroq"), default: s.avto_qongiroq },
				{ fieldname: "maks_daqiqa", fieldtype: "Int", label: __("Maksimal davomiylik (daqiqa)"), default: s.maks_daqiqa || 8 },
			],
			primary_action_label: __("Saqlash"),
			primary_action: async (v) => {
				await save(v);
				d.hide();
				frappe.show_alert({ message: __("Saqlandi"), indicator: "green" });
				this.load_list();
			},
			secondary_action_label: __("Saqlash va kalitni tekshirish"),
			secondary_action: async () => {
				await save(d.get_values(true));
				d.set_value("openai_api_kalit", "");
				const r = await frappe.xcall(AIQ_API + "kalitni_tekshir");
				frappe.msgprint({ title: r.ok ? __("✅ Kalit ishlaydi") : __("❌ Kalit ishlamadi"),
					message: r.ok ? __("«{0}» modeliga ruxsat bor — «🎙 Brauzerdan sinash»ni bosing.", [aiq_esc(r.xabar)]) : aiq_esc(r.xabar),
					indicator: r.ok ? "green" : "red" });
				this.load_list();
			},
		});
		// Brauzer parol menejeri bu maydonlarga sayt login/parolini (Administrator + parol) o'zi yozib qo'ymasin:
		// Chrome parol maydonlarida autocomplete="off"ni e'tiborsiz qoldiradi, "new-password"ni esa hurmat qiladi
		for (const f of ["openai_api_kalit", "sip_parol", "twilio_auth_token"]) d.fields_dict[f].$input.attr("autocomplete", "new-password");
		d.fields_dict.sip_login.$input.attr("autocomplete", "off");
		d.show();
	}

	async twilio_setup(d, save, buy = 0) {
		const v = d.get_values(true);
		await save(v); // dialogdagi boshqa o'zgarishlar ham yo'qolmasin (token bo'sh bo'lsa — saqlangani qoladi)
		const r = (await frappe.call({
			method: AIQ_API + "twilio_sozlash",
			args: { account_sid: v.twilio_account_sid, auth_token: v.twilio_auth_token, raqam_sotib_ol: buy },
			freeze: true, freeze_message: __("Twilio sozlanmoqda…"),
		})).message;
		if (!r.ok && r.raqam_kerak) {
			return frappe.confirm(
				__("{0}<br><br>AQSh raqamini hozir sotib olaymi? Narxi ~$1.15/oy, Twilio balansingizdan yechiladi.", [aiq_esc(r.xabar)]),
				() => this.twilio_setup(d, save, 1));
		}
		if (!r.ok) {
			return frappe.msgprint({ title: __("❌ Twilio sozlanmadi"), message: aiq_esc(r.xabar), indicator: "red" });
		}
		d.hide();
		const li = (xs) => xs.map((x) => `<li>${aiq_esc(x)}</li>`).join("");
		frappe.msgprint({
			title: __("✅ Twilio sozlandi"), indicator: "green",
			message: `<ul>${li(r.qadamlar)}</ul>`
				+ (r.ogohlantirishlar.length ? `<p class="text-warning"><b>${__("Diqqat")}:</b></p><ul>${li(r.ogohlantirishlar)}</ul>` : "")
				+ `<p>${__("Endi «3. Rejim»da «Sinov raqamlari»ga o‘z raqamingizni yozing va «📞 Qo‘ng‘iroq qilish»ni bosing.")}</p>`,
		});
		this.load_list();
	}

	// ---------- jonli eshitish ----------

	toggle_listen() {
		if (this.listening) return this.stop_listen();
		const Ctx = window.AudioContext || window.webkitAudioContext;
		this.audio = this.audio || new Ctx();
		this.audio.resume();
		this.listening = this.cur.name;
		this.anchor = {};
		const ping = () => frappe.xcall(AIQ_API + "tinglash", { name: this.listening, on: 1 }).catch(() => {});
		ping();
		this.listen_timer = setInterval(ping, 5000);
		this.render_head();
	}

	stop_listen() {
		clearInterval(this.listen_timer);
		const name = this.listening;
		this.listening = null;
		if (name) frappe.xcall(AIQ_API + "tinglash", { name, on: 0 }).catch(() => {});
		if (this.cur) this.render_head();
	}

	play(packet) {
		if (!this.listening || !packet || packet.name !== this.listening || !this.audio) return;
		const ctx = this.audio;
		const rate = packet.sr || 8000;
		for (const side of ["mijoz", "ai"]) {
			for (const [pos, b64] of packet[side] || []) {
				const bin = atob(b64);
				const n = bin.length >> 1;
				if (!n) continue;
				const buf = ctx.createBuffer(1, n, rate);
				const ch = buf.getChannelData(0);
				for (let i = 0; i < n; i++) {
					let v = bin.charCodeAt(2 * i) | (bin.charCodeAt(2 * i + 1) << 8);
					if (v >= 32768) v -= 65536;
					ch[i] = v / 32768;
				}
				// Har tomon o'z vaqt chizig'i bo'yicha: kechiksa — qayta bog'lanadi (0.3 s bufer)
				let at = this.anchor[side] != null ? this.anchor[side] + pos / 1000 : null;
				if (at == null || at < ctx.currentTime) {
					this.anchor[side] = ctx.currentTime + 0.3 - pos / 1000;
					at = ctx.currentTime + 0.3;
				}
				const src = ctx.createBufferSource();
				src.buffer = buf;
				src.connect(ctx.destination);
				src.start(at);
			}
		}
	}

	inject_style() {
		if (document.getElementById("aiq-style")) return;
		$(`<style id="aiq-style">
			.aiq { padding: 4px 0 24px; }
			.aiq-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 6px; }
			.aiq-chip { font-size: 12px; padding: 3px 10px; border-radius: 999px; background: var(--control-bg); color: var(--text-color); }
			.aiq-chip.ok { background: color-mix(in srgb, var(--green-500) 14%, var(--card-bg)); }
			.aiq-chip.warn { background: color-mix(in srgb, var(--orange-500) 16%, var(--card-bg)); }
			.aiq-hint { margin-bottom: 8px; }
			.aiq-top { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; margin: 8px 0 12px; }
			.aiq-tabs { display: flex; flex-wrap: wrap; gap: 4px; }
			.aiq-tabs button { border: 1px solid var(--border-color); background: var(--card-bg); color: var(--text-color); border-radius: 8px; padding: 4px 10px; font-size: 13px; }
			.aiq-tabs button.is-active { background: var(--text-color); color: var(--card-bg); border-color: var(--text-color); }
			.aiq-tabs button span { opacity: .7; font-size: 11px; }
			.aiq-search { max-width: 260px; }
			.aiq-grid { display: grid; grid-template-columns: 300px minmax(0, 1fr); gap: 12px; align-items: start; }
			.aiq-list { display: flex; flex-direction: column; gap: 6px; max-height: calc(100vh - 230px); overflow-y: auto; }
			.aiq-item { text-align: left; border: 1px solid var(--border-color); background: var(--card-bg); color: var(--text-color); border-radius: 10px; padding: 8px 10px; }
			.aiq-item:hover { border-color: var(--gray-500); }
			.aiq-item.is-open { border-color: var(--primary); box-shadow: 0 0 0 1px var(--primary); }
			.aiq-item-top { display: flex; justify-content: space-between; gap: 6px; }
			.aiq-item-sub { margin: 2px 0 4px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
			.aiq-item-pills { display: flex; gap: 4px; align-items: center; flex-wrap: wrap; }
			.aiq-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: var(--red-500); margin-right: 6px; animation: aiq-pulse 1.2s infinite; }
			@keyframes aiq-pulse { 50% { opacity: .25; } }
			.aiq-empty { padding: 24px 12px; text-align: center; }
			.aiq-card { border: 1px solid var(--border-color); background: var(--card-bg); border-radius: 12px; padding: 12px 14px; margin-bottom: 12px; }
			.aiq-card-title { font-weight: 600; margin-bottom: 8px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
			.aiq-welcome ol { padding-left: 18px; margin: 0; }
			.aiq-welcome li { margin-bottom: 6px; }
			.aiq-head { display: flex; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
			.aiq-title { font-size: 18px; font-weight: 600; }
			.aiq-actions { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
			.aiq-timer { font-variant-numeric: tabular-nums; font-weight: 600; }
			.aiq-tag { font-size: 11px; padding: 2px 8px; border-radius: 999px; background: var(--control-bg); font-weight: 500; }
			.aiq-mic { background: color-mix(in srgb, var(--red-500) 16%, var(--card-bg)); }
			.aiq-alert { border-radius: 10px; padding: 8px 12px; margin-bottom: 10px; background: color-mix(in srgb, var(--red-500) 12%, var(--card-bg)); }
			.aiq-dgrid { display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr); gap: 12px; align-items: start; }
			.aiq-msgs { display: flex; flex-direction: column; gap: 8px; max-height: calc(100vh - 300px); min-height: 220px; overflow-y: auto; padding-right: 4px; }
			.aiq-msg { max-width: 85%; border-radius: 12px; padding: 6px 10px; }
			.aiq-msg.ai { align-self: flex-start; background: color-mix(in srgb, var(--blue-500) 12%, var(--card-bg)); }
			.aiq-msg.mijoz { align-self: flex-end; background: var(--control-bg); }
			.aiq-msg-who { font-size: 11px; opacity: .7; }
			.aiq-msg-text { white-space: pre-wrap; }
			.aiq-full { font-weight: 600; margin-bottom: 8px; }
			.aiq-kvs { margin-bottom: 8px; }
			.aiq-kv { display: flex; justify-content: space-between; gap: 10px; font-size: 13px; padding: 2px 0; }
			.aiq-kv span { color: var(--text-muted); }
			.aiq-kv b { text-align: right; font-weight: 500; overflow-wrap: anywhere; }
			.aiq-note { font-size: 13px; margin: 6px 0; white-space: pre-wrap; }
			.aiq-ok { color: var(--green-600); font-size: 12px; font-weight: 500; }
			.aiq-wait { color: var(--orange-600); font-size: 12px; font-weight: 500; }
			.aiq-card audio { width: 100%; }
			.aiq-log { list-style: none; padding: 0; margin: 0; font-size: 13px; }
			.aiq-log li { padding: 3px 0; border-bottom: 1px dashed var(--border-color); }
			.aiq-log li:last-child { border-bottom: 0; }
			@media (max-width: 1100px) { .aiq-dgrid { grid-template-columns: 1fr; } }
			@media (max-width: 860px) {
				.aiq-grid { grid-template-columns: 1fr; }
				.aiq-list { max-height: 320px; }
				.aiq-search { max-width: none; width: 100%; }
			}
		</style>`).appendTo(document.head);
	}
}
