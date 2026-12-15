// Qo'ng'iroq AI agent: AI mijozga o'zi qo'ng'iroq qiladi (OpenAI GPT-Live + Twilio SIP), admin jonli kuzatadi va
// eshitadi, tugagach yozuv, transkript, yig'ilgan manzil va natijani ko'radi, buyurtmani tasdiqlaydi (ai_qongiroq/api.py).
// Sinov uchun: «Brauzerdan sinash» — mikrofon orqali mijoz o'rnida gapirasiz (faqat OpenAI kaliti kerak),
// «Gemini bilan sinash» — xuddi shunday, lekin AI — Google Gemini Live (o'zbekcha sifatini taqqoslash uchun),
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
// Qo'ng'iroqdan keyingi tahlil manzili jonli yig'ilgan manzildan farq qilsa — o'sha matn (aks holda "")
function aiq_manzil_farq(d) {
	const norm = (x) => String(x || "").toLowerCase().replace(/[‘’ʻʼ`´']/g, "'").replace(/[^\p{L}\p{N}']+/gu, " ").trim();
	if (d.natija !== "Oladi" || !d.tahlil_manzil || !d.toliq_manzil) return "";
	return norm(d.tahlil_manzil) === norm(d.toliq_manzil) ? "" : d.tahlil_manzil;
}
const aiq_esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));

// Mikrofon jim bo'lsa ogohlantirish: daraja AIQ_JIM_DB dan past bo'lib AIQ_JIM_MS davom etsa, sahifada banner chiqadi
// (matn faqat textContent bilan), ovoz paydo bo'lsa yashirinadi. Qaytaradi: to'xtatish funksiyasi.
const AIQ_JIM_DB = -60;
const AIQ_JIM_MS = 5000;
const AIQ_JIM_MATN = "Mikrofondan ovoz kelmayapti — Ubuntu Sozlamalar → Ovoz → Kirish bo‘limida boshqa mikrofonni tanlang";

function aiq_mic_watch(ctx, source) {
	const analyser = ctx.createAnalyser();
	analyser.fftSize = 2048;
	source.connect(analyser);
	const buf = new Float32Array(analyser.fftSize);
	let banner = null;
	let quiet_since = performance.now();
	const show = (on) => {
		if (on && !banner) {
			banner = document.createElement("div");
			banner.className = "aiq-mic-warning alert alert-warning";
			banner.setAttribute("role", "alert");
			banner.style.cssText = "position:fixed;top:70px;left:50%;transform:translateX(-50%);z-index:2000;max-width:90%;box-shadow:0 2px 8px rgba(0,0,0,.2)";
			banner.textContent = "⚠ " + __(AIQ_JIM_MATN);
			document.body.appendChild(banner);
		} else if (!on && banner) {
			banner.remove();
			banner = null;
		}
	};
	const timer = setInterval(() => {
		analyser.getFloatTimeDomainData(buf);
		let sum = 0;
		for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
		const db = 20 * Math.log10(Math.sqrt(sum / buf.length) || 1e-9);
		if (db > AIQ_JIM_DB) {
			quiet_since = performance.now();
			show(false);
		} else if (performance.now() - quiet_since >= AIQ_JIM_MS) {
			show(true);
		}
	}, 250);
	return () => {
		clearInterval(timer);
		show(false);
		try {
			source.disconnect(analyser);
		} catch (e) {
			// allaqachon uzilgan
		}
	};
}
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
		this.page.add_inner_button(__("🎙 Gemini bilan sinash"), () => this.browser_dialog("gemini"));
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
		frappe.realtime.on("ai_qongiroq_tahlil", (d) => this.is_cur(d) && this.open(d.name, false)); // Gemini tahlili tayyor
		frappe.realtime.on("ai_qongiroq_gap", (d) => this.on_gap(d));
		frappe.realtime.on("ai_qongiroq_asbob", (d) => this.on_asbob(d));
		frappe.realtime.on("ai_qongiroq_ovoz", (d) => this.play(d));
	}

	is_cur(d) {
		return d && this.cur && d.name === this.cur.name;
	}

	on_holat(d) {
		this.schedule_list();
		// Gemini sinovi boshqa joydan to'xtatildi («To'xtatish» boshqa oynada) — mikrofon va aloqa shu yerda yopiladi
		if (d && d.tugadi && this.gemini && this.gemini.name === d.name) this.gemini.stop(null, null, true);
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
		if (d.kim === "mijoz") $msgs.find(".aiq-pending[data-final]").first().remove(); // «✍️ …» o'rniga haqiqiy qator
		let $line = $msgs.find(`[data-i="${d.i}"]`);
		if (!$line.length) $line = $(this.msg_html(lines[d.i], d.i)).appendTo($msgs);
		else $line.find(".aiq-msg-text").text(lines[d.i].matn);
		const el = $msgs[0];
		if (el.scrollHeight - el.scrollTop - el.clientHeight < 160) el.scrollTop = el.scrollHeight;
	}

	// «Aniq eshitish»: mijoz gapi yozilguncha «✍️ …» pufagi (matn faqat textContent bilan)
	pending_bubble(name) {
		const $msgs = this.is_cur({ name }) ? this.$detail.find(".aiq-msgs") : $();
		if (!$msgs.length) return { update() {}, done() {}, remove() {} };
		$msgs.find(".aiq-empty").remove();
		const el = document.createElement("div");
		el.className = "aiq-msg mijoz aiq-pending";
		const who = document.createElement("div");
		who.className = "aiq-msg-who";
		who.textContent = "👤 " + __("Mijoz");
		const text = document.createElement("div");
		text.className = "aiq-msg-text";
		text.textContent = "✍️ …";
		el.append(who, text);
		$msgs.append(el);
		$msgs[0].scrollTop = $msgs[0].scrollHeight;
		return {
			update: (t) => {
				text.textContent = "✍️ " + t + " …";
				$msgs[0].scrollTop = $msgs[0].scrollHeight;
			},
			done: (t) => {
				text.textContent = t;
				el.setAttribute("data-final", "1");
				setTimeout(() => el.remove(), 5000);
			},
			remove: () => el.remove(),
		};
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
		const gemini_ok = !(s.gemini_kamchiliklar || []).length;
		const fix = s.admin ? ` <a href="#" data-settings>${__("⚙ Sozlash")}</a>` : "";
		this.$status.html(`
			<div class="aiq-chips">
				<span class="aiq-chip ${browser_ok ? "ok" : "warn"}" title="${aiq_esc((s.brauzer_kamchiliklar || []).join("; "))}">
					🎙 ${__("Brauzer sinovi")}: ${browser_ok ? __("tayyor") : __("OpenAI kalit kerak")}</span>
				<span class="aiq-chip ${gemini_ok ? "ok" : "warn"}" title="${aiq_esc((s.gemini_kamchiliklar || []).join("; "))}">
					🎙 ${__("Gemini sinovi")}: ${gemini_ok ? __("tayyor") : __("Gemini kalit kerak")}</span>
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
			const tags = [r.simulyatsiya ? "🧪" : "", r.brauzer ? "🎙" : "", r.provayder === "Gemini" ? "G" : "", r.avto ? "⚡" : ""].join("");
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
				<li>${__("O‘zbekcha sifatini taqqoslash uchun — «⚙ Sozlash» → Gemini API kaliti va «🎙 Gemini bilan sinash».")}</li>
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
		const mine_browser = (this.browser && this.browser.name === d.name) || (this.gemini && this.gemini.name === d.name);
		const tags = [d.simulyatsiya ? `<span class="aiq-tag">🧪 ${__("Simulyatsiya")}</span>` : "",
			d.brauzer ? `<span class="aiq-tag">🎙 ${__("Brauzer sinovi")}${d.provayder === "Gemini" ? " · Gemini" : ""}</span>` : "",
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
			${d.yozuv ? `${mp.voice_note(d.yozuv, { date: d.boshlandi ? frappe.datetime.str_to_user(d.boshlandi) : "" })}
				<div class="text-muted small">${__("Chap quloq — mijoz, o‘ng quloq — AI")}${d.yozuv_manba ? " · " + aiq_esc(d.yozuv_manba) : ""}</div>`
				: `<div class="text-muted small">${AIQ_LIVE.includes(d.holat) ? __("Qo‘ng‘iroq tugagach paydo bo‘ladi") : __("Yozuv yo‘q")}</div>`}
		</section>`;
		// Gemini tahlili: qobiq — shu yerda, matnlar fill_tahlil'da textContent bilan (innerHTML'ga ma'lumot qo'yilmaydi)
		const tahlil = d.tahlil_holat ? `<section class="aiq-card aiq-tahlil">
			<div class="aiq-card-title">✨ ${__("Gemini xulosasi")} ${aiq_pill(d.tahlil_holat, { Tayyor: "green", Navbatda: "orange", Xato: "red" }[d.tahlil_holat])}</div>
			<div class="aiq-note aiq-tahlil-xulosa"></div>
			<div class="aiq-tahlil-manzil"></div>
			<div class="text-muted small" style="margin-top:8px">${__("Transkript (nutq → matn)")}</div>
			<div class="like-disabled-input aiq-tahlil-gaplar" style="white-space:pre-wrap;height:auto;min-height:0;max-height:none;line-height:1.5;padding:8px 10px"></div>
		</section>` : "";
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
			${d.provayder === "Gemini"
				? `<div class="aiq-kv"><span>${__("Gemini tokenlari (kirish / chiqish)")}</span><b>${d.backend_kirish_token || 0} / ${d.backend_chiqish_token || 0}</b></div>`
				: `<div class="aiq-kv"><span>${__("OpenAI vaqti")}</span><b>${d.openai_soniya ? aiq_mmss(d.openai_soniya) : "—"}</b></div>`}
			<div class="aiq-kv"><span>${__("Taxminiy narx")}</span><b>${d.narx ? "$" + Number(d.narx).toFixed(3) : "—"}</b></div>
			<div class="aiq-kv"><span>${__("Session")}</span><b class="small">${aiq_esc(d.session_id || "—")}</b></div>
		</section>`;
		$side.html(manzil + natija + tahlil + yozuv + journal + tech);
		mp.voice_init($side);
		this.fill_tahlil($side, d);
		$side.find("[data-confirm]").on("click", () => this.confirm_dialog());
	}

	fill_tahlil($side, d) {
		const $card = $side.find(".aiq-tahlil");
		if (!$card.length) return;
		if (d.tahlil_holat === "Navbatda") {
			$card.find(".aiq-tahlil-xulosa").addClass("text-muted").text(__("Gemini tahlil qilmoqda…"));
		} else if (d.tahlil_holat === "Xato") {
			$card.find(".aiq-tahlil-xulosa").addClass("text-muted").text(d.tahlil_xato || __("Tahlil xatosi"));
		} else {
			$card.find(".aiq-tahlil-xulosa").text(d.tahlil_xulosa || "");
		}
		// Oddiy matn — «AI: …» / «Mijoz: …» qatorlari kulrang qutida (Telefon Qongiroq transkripti kabi)
		const matn = (d.tahlil_transkript || "").split("\n").map((l) => l.trim()).filter(Boolean).join("\n");
		const $gaplar = $card.find(".aiq-tahlil-gaplar");
		matn ? $gaplar.text(matn) : $gaplar.prev().addBack().remove();
		const farq = aiq_manzil_farq(d);
		if (farq) {
			$card.find(".aiq-tahlil-manzil").addClass("aiq-wait small").css({ display: "block", marginTop: "6px" })
				.text(__("⚠️ Tahlilda manzil boshqacha eshitildi: {0}. Menejer tekshirsin.", [farq]));
		}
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

	browser_dialog(kind = "openai") {
		const gemini = kind === "gemini";
		const needs = gemini ? window.WebSocket && window.AudioWorkletNode : window.RTCPeerConnection;
		if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !needs) {
			frappe.msgprint(__("Mikrofon faqat xavfsiz manzilda ishlaydi: sahifani <b>http://localhost:8003</b> yoki https orqali oching."));
			return;
		}
		if (this.browser || this.gemini) return frappe.msgprint(__("Brauzer sinovi allaqachon ketyapti"));
		const admin = this.status.admin;
		const d = new frappe.ui.Dialog({
			title: gemini ? __("🎙 Gemini bilan sinash") : __("🎙 Brauzerdan sinash"),
			fields: [
				{ fieldtype: "HTML", options: `<p class="text-muted small">${gemini
					? __("Mikrofon orqali <b>mijoz o‘rnida</b> o‘zingiz gapirasiz, AI — <b>Google Gemini Live</b>: xuddi OpenAI sinovidagi ko‘rsatma va asboblar bilan salom beradi, tovar va manzilni so‘raydi. O‘zbekcha sifatini OpenAI bilan taqqoslash uchun. Faqat Gemini API kaliti kerak, murojaatga yozilmaydi.")
					: __("Mikrofon orqali <b>mijoz o‘rnida</b> o‘zingiz gapirasiz: AI xuddi telefondagidek salom beradi, tovar va manzilni so‘raydi. Transkript, manzil, natija va yozuv shu sahifada chiqadi. Twilio kerak emas — faqat OpenAI kalit. Murojaatga yozilmaydi.")}</p>
					<p class="small">🎧 ${__("Quloqchin bilan sinang: karnaydan chiqqan AI ovozi mikrofonga tushsa, AI o‘z gapini bo‘lib qo‘yishi mumkin.")}</p>` },
				{ fieldname: "murojaat", fieldtype: "Link", options: "Murojaat", label: __("Murojaat (ixtiyoriy)"),
					description: __("Tanlansa — AI shu mijoz va tovar haqida gapiradi") },
				{ fieldname: "ism", fieldtype: "Data", label: __("Mijoz ismi"), depends_on: "eval:!doc.murojaat" },
			],
			primary_action_label: __("🎙 Boshlash"),
			primary_action: async (v) => {
				d.disable_primary_action();
				try {
					await (gemini ? this.start_gemini(v) : this.start_browser(v));
					d.hide();
				} catch (e) {
					d.enable_primary_action();
					if (gemini) this.gemini && this.gemini.stop(null, null, true); // xato xabarini frappe.xcall o'zi ko'rsatadi
					else this.cleanup_browser();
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
		try {
			const Ctx = window.AudioContext || window.webkitAudioContext;
			const wctx = new Ctx();
			this.browser.watch_ctx = wctx;
			this.browser.unwatch = aiq_mic_watch(wctx, wctx.createMediaStreamSource(mic));
		} catch (e) {
			// ogohlantirish ixtiyoriy — sinovga xalaqit bermasin
		}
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
		b.unwatch && b.unwatch();
		b.watch_ctx && b.watch_ctx.close().catch(() => {});
		try {
			b.dc && b.dc.close();
			b.pc && b.pc.close();
		} catch (e) {
			// allaqachon yopilgan
		}
		if (b.audio) b.audio.srcObject = null;
		if (this.cur && this.cur.name === b.name) this.render_head();
	}

	async start_gemini(values) {
		// AudioContext — bosish bilan bir zumda (keyin await'lardan so'ng brauzer ovozni bloklashi mumkin)
		const g = new AIQGemini(this);
		this.gemini = g;
		await g.open_audio();
		const r = await frappe.xcall(AIQ_API + "gemini_boshlash", values);
		g.connect(r);
		this.state.open = r.name;
		this.state.view = "hammasi";
		this.load();
	}

	async stop_call() {
		const d = this.cur;
		if (this.gemini && this.gemini.name === d.name) return this.gemini.stop("Admin to‘xtatdi");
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
				{ fieldtype: "Section Break", label: __("Gemini — o‘zbekcha sifatini taqqoslash uchun (ixtiyoriy)"), collapsible: 1,
					collapsible_depends_on: "eval:0", description: __("«🎙 Gemini bilan sinash» uchun. Kalit: aistudio.google.com → API Keys (Gemini hisobidagi kredit ishlatiladi).") },
				{ fieldname: "gemini_api_kalit", fieldtype: "Password", label: __("Gemini API kalit"), length: 500,
					description: s.gemini_api_kalit_bor ? __("✓ Kalit saqlangan. O‘zgartirish uchun yangisini kiriting, aks holda bo‘sh qoldiring.")
						: __("aistudio.google.com → API Keys → Create API key (AIza…)") },
				{ fieldtype: "Column Break" },
				{ fieldname: "gemini_model", fieldtype: "Data", label: __("Gemini modeli"), default: s.gemini_model || "gemini-3.8-live" },
				{ fieldname: "gemini_ovoz", fieldtype: "Data", label: __("Gemini ovozi"), default: s.gemini_ovoz || "Kore",
					description: __("Ayol: Kore, Aoede, Leda, Zephyr · Erkak: Puck, Charon, Orus, Fenrir") },
				{ fieldname: "gemini_eshitish", fieldtype: "Select", label: __("Gemini eshitishi"),
					options: ["Aniq (o‘zbekcha — Gemini Flash yozib beradi)", "Tez (Gemini Live o‘zi eshitadi)"].join("\n"),
					default: (s.gemini_eshitish || "").startsWith("Tez") ? "Tez (Gemini Live o‘zi eshitadi)" : "Aniq (o‘zbekcha — Gemini Flash yozib beradi)",
					description: __("Aniq: gapni Gemini Flash yozadi — o‘zbekchani to‘g‘ri tushunadi, javob ~1–2 soniya sekinroq. Tez: Gemini Live o‘zi eshitadi, o‘zbekchani buzib eshitishi mumkin.") },
				{ fieldname: "gemini_stt_model", fieldtype: "Data", label: __("Gemini eshitish modeli"), default: s.gemini_stt_model || "gemini-3.1-flash-lite",
					description: __("«Aniq» rejimda gapni yozadigan model (oqimli eshitish ishlamay qolsa shu ishlatiladi)") },
				{ fieldname: "gemini_oqim_model", fieldtype: "Data", label: __("Oqimli eshitish modeli"), default: s.gemini_oqim_model || "",
					description: __("Bo‘sh = gemini-3.5-transcribe-live (mikrofonni jonli yozadi). «off» = o‘chirish") },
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
				d.set_value("gemini_api_kalit", "");
				const r = await frappe.xcall(AIQ_API + "kalitni_tekshir");
				frappe.msgprint({ title: r.ok ? __("✅ Kalit ishlaydi") : __("❌ Kalit ishlamadi"),
					message: r.ok ? __("«{0}» modeliga ruxsat bor — «🎙 Brauzerdan sinash»ni bosing.", [aiq_esc(r.xabar)]) : aiq_esc(r.xabar),
					indicator: r.ok ? "green" : "red" });
				this.load_list();
			},
		});
		// Brauzer parol menejeri bu maydonlarga sayt login/parolini (Administrator + parol) o'zi yozib qo'ymasin:
		// Chrome parol maydonlarida autocomplete="off"ni e'tiborsiz qoldiradi, "new-password"ni esa hurmat qiladi
		const parollar = ["openai_api_kalit", "sip_parol", "twilio_auth_token", "gemini_api_kalit"];
		for (const f of parollar) d.fields_dict[f].$input.attr("autocomplete", "new-password");
		for (const f of ["sip_login", "twilio_account_sid"]) d.fields_dict[f].$input.attr("autocomplete", "off");
		// Firefox baribir to'ldiradi (2026-12-14: SID/token va SIP login/parolga Administrator + parol yozilgan edi) —
		// foydalanuvchi o'zi yozmagan qiymatlarni ochilgandan keyin tozalaymiz
		const yozdi = new Set();
		for (const f of [...parollar, "sip_login", "twilio_account_sid"]) {
			d.fields_dict[f].$input.on("keydown paste drop", () => yozdi.add(f));
		}
		const tozala = () => {
			for (const f of parollar) if (!yozdi.has(f) && d.get_value(f)) d.set_value(f, "");
			const login = (frappe.session.user || "").toLowerCase();
			for (const f of ["sip_login", "twilio_account_sid"]) {
				const v = (d.get_value(f) || "").trim().toLowerCase();
				if (!yozdi.has(f) && v && (v === login || v === "administrator")) d.set_value(f, s[f] || "");
			}
		};
		d.show();
		for (const ms of [300, 1000, 2500]) setTimeout(tozala, ms);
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

// ---------- Gemini Live bilan brauzer sinovi ----------
// Brauzer Gemini'ga o'zi ulanadi (bir martalik token — API kalit brauzerga chiqmaydi, ko'rsatma va asboblar tokenga
// qulflangan). Mikrofon 16 kHz PCM16 bo'lib boradi, AI ovozi 24 kHz PCM16 bo'lib keladi. Asboblar, transkript va
// yakun serverga yuboriladi (api.gemini_*) — sahifa ularni OpenAI sinovidagi realtime hodisalar bilan ko'rsatadi.

const AIQ_PCM_RATE = 16000;
// Mikrofon: qurilma chastotasidan (44.1/48 kHz) 16 kHz ga o'rtacha olib kamaytiriladi, ~40 ms bo'laklar
const AIQ_WORKLET = `
class AiqPcm16 extends AudioWorkletProcessor {
	constructor(options) {
		super();
		this.ratio = sampleRate / options.processorOptions.rate;
		this.size = Math.round(options.processorOptions.rate * 0.04);
		this.buf = new Int16Array(this.size);
		this.n = 0; this.pos = 0; this.acc = 0; this.cnt = 0;
	}
	process(inputs) {
		const ch = inputs[0] && inputs[0][0];
		if (!ch) return true;
		for (let i = 0; i < ch.length; i++) {
			this.acc += ch[i]; this.cnt++; this.pos += 1;
			if (this.pos >= this.ratio) {
				this.pos -= this.ratio;
				const v = Math.max(-1, Math.min(1, this.acc / this.cnt));
				this.buf[this.n++] = v < 0 ? v * 0x8000 : v * 0x7fff;
				this.acc = 0; this.cnt = 0;
				if (this.n === this.size) {
					this.port.postMessage(this.buf.buffer, [this.buf.buffer]);
					this.buf = new Int16Array(this.size); this.n = 0;
				}
			}
		}
		return true;
	}
}
registerProcessor("aiq-pcm16", AiqPcm16);`;

const aiq_b64 = (buffer) => {
	const bytes = new Uint8Array(buffer);
	let s = "";
	for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
	return btoa(s);
};

// «Aniq eshitish»: mikrofon gapi brauzerda kesiladi (energiya bo'yicha VAD, moslashuvchan shovqin darajasi) va Gemini
// Flash'ga yoziladi. Parametrlar: ~150 ms gap boshlanishi, ~700 ms jimlikdan keyin tugash, <300 ms tashlanadi, ≤15 s;
// AI gapirayotganda (karnay oqishi) boshlanish uchun ancha kuchli daraja kerak — tasdiqlansa AI ovozi darhol to'xtatiladi.
const AIQ_VAD = {
	start_ms: 150, end_ms: 700, min_ms: 300, max_ms: 15000, pre_ms: 300,
	margin_db: 10, margin_play_db: 22, end_margin_db: 5, abs_min_db: -52, abs_play_db: -32,
};

class AiqVad {
	constructor(opts) {
		this.o = Object.assign({}, AIQ_VAD, opts || {});
		this.floor = null;
		this.reset();
	}

	reset() {
		this.speaking = false;
		this.pre = [];
		this.pre_ms = 0;
		this.buf = [];
		this.total_ms = 0;
		this.speech_ms = 0;
		this.above = 0;
		this.quiet = 0;
		this.barge = false;
	}

	static db(samples) {
		let sum = 0;
		for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
		return 20 * Math.log10(Math.sqrt(sum / (samples.length || 1)) / 32768 || 1e-5);
	}

	// samples — Int16Array (~40 ms, 16 kHz); playing — AI ovozi hozir ijro etilyaptimi. Qaytaradi: hodisalar ro'yxati
	feed(samples, playing) {
		const o = this.o;
		const ms = (samples.length / AIQ_PCM_RATE) * 1000;
		const db = AiqVad.db(samples);
		if (this.floor === null) this.floor = Math.max(-80, db);
		const t_start = playing ? Math.max(this.floor + o.margin_play_db, o.abs_play_db) : Math.max(this.floor + o.margin_db, o.abs_min_db);
		const t_end = Math.max(this.floor + o.end_margin_db, o.abs_min_db - 4);
		const out = [];
		if (!this.speaking) {
			this.pre.push(samples);
			this.pre_ms += ms;
			while (this.pre_ms - (this.pre[0].length / AIQ_PCM_RATE) * 1000 >= o.pre_ms + o.start_ms) {
				this.pre_ms -= (this.pre.shift().length / AIQ_PCM_RATE) * 1000;
			}
			if (db > t_start) {
				this.above += ms;
			} else {
				this.above = 0;
				// shovqin darajasi: pasaysa tez, ko'tarilsa sekin ergashadi
				this.floor = db < this.floor ? this.floor * 0.7 + db * 0.3 : this.floor * 0.98 + db * 0.02;
			}
			if (this.above >= o.start_ms) {
				this.speaking = true;
				this.barge = !!playing;
				this.buf = this.pre;
				this.total_ms = this.pre_ms;
				this.speech_ms = this.above;
				this.quiet = 0;
				this.pre = [];
				out.push({ type: "start", barge: this.barge });
			}
			return out;
		}
		this.buf.push(samples);
		this.total_ms += ms;
		if (db > t_end) {
			this.quiet = 0;
			this.speech_ms += ms;
		} else {
			this.quiet += ms;
		}
		if (this.quiet >= o.end_ms || this.total_ms >= o.max_ms) {
			if (this.speech_ms >= o.min_ms) {
				const n = this.buf.reduce((a, b) => a + b.length, 0);
				const all = new Int16Array(n);
				let at = 0;
				for (const b of this.buf) {
					all.set(b, at);
					at += b.length;
				}
				out.push({ type: "utterance", samples: all, ms: this.total_ms, barge: this.barge });
			} else {
				out.push({ type: "drop" });
			}
			this.reset();
		}
		return out;
	}
}

// AI gapi xayrlashuv bilan tugadimi (asbobni chaqirishni unutgan bo'lsa — zaxira). So'roq bilan tugasa — yo'q.
const AIQ_XAYR = /(rahmat|xayr|sog['‘’`ʻʼ]?\s?bo['‘’`ʻʼ]?ling|yaxshi\s+(kun|qoling|dam|tun)|ko['‘’`ʻʼ]?rishguncha|до свидания|спасибо|всего доброго)/i;
const AIQ_XAYR_KUT = 4000; // AI ovozi tugagach mijoz gapirmasa, shuncha ms dan keyin uziladi
function aiq_farewell(text) {
	const t = String(text || "").trim();
	if (!t || /[?？]\s*["»”]?$/.test(t)) return false;
	return AIQ_XAYR.test(t.slice(-70));
}

// 16 kHz mono PCM16 -> WAV (ArrayBuffer)
function aiq_wav(samples) {
	const out = new Uint8Array(44 + samples.length * 2);
	const v = new DataView(out.buffer);
	const str = (at, t) => [...t].forEach((c, i) => v.setUint8(at + i, c.charCodeAt(0)));
	str(0, "RIFF");
	v.setUint32(4, 36 + samples.length * 2, true);
	str(8, "WAVEfmt ");
	v.setUint32(16, 16, true);
	v.setUint16(20, 1, true);
	v.setUint16(22, 1, true);
	v.setUint32(24, AIQ_PCM_RATE, true);
	v.setUint32(28, AIQ_PCM_RATE * 2, true);
	v.setUint16(32, 2, true);
	v.setUint16(34, 16, true);
	str(36, "data");
	v.setUint32(40, samples.length * 2, true);
	out.set(new Uint8Array(samples.buffer, samples.byteOffset, samples.byteLength), 44);
	return out.buffer;
}

class AIQGemini {
	constructor(agent) {
		this.agent = agent;
		this.name = null;
		this.ready = this.closed = this.ending = false;
		this.queue = [];
		this.chain = Promise.resolve(); // serverga so'rovlar ketma-ket: transkript -> asbob -> yakun tartibi saqlanadi
		this.usage = { kirish: 0, chiqish: 0 };
		this.turn = { kirish: 0, chiqish: 0 };
		this.sources = new Set();
		this.play_at = 0;
		this.last_audio = 0;
		this.timers = [];
		this.aniq = false;
		this.vad = new AiqVad();
		this.stt_chain = Promise.resolve(); // gaplar tartib bilan yoziladi va Live'ga shu tartibda boradi
		this.stream = null; // «Aniq» oqimli eshitish: ikkinchi WebSocket (transkripsiya modeli); None/uzilgan bo'lsa — gapni kesib yozish
		this.barge_at = 0;
		this.hold_audio = false; // bo'lish (barge-in) dan keyin eski javobning qolgan ovozi ijro etilmasin
		this.ai_turns = 0; // tugagan AI navbatlari (birinchisi — salom, xayrlashuv emas)
		this.ai_buf = this.ai_prev = ""; // AI'ning joriy/oxirgi gapi — yozishga kontekst (oxirgi savol)
		const Ctx = window.AudioContext || window.webkitAudioContext;
		this.ctx = new Ctx(); // qurilma chastotasi — AI ovozi sifatini pasaytirmaslik uchun
		this.ctx.resume();
	}

	async open_audio() {
		this.mic = await navigator.mediaDevices.getUserMedia({
			audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
		});
		const ctx = this.ctx;
		const url = URL.createObjectURL(new Blob([AIQ_WORKLET], { type: "application/javascript" }));
		await ctx.audioWorklet.addModule(url);
		URL.revokeObjectURL(url);
		this.src = ctx.createMediaStreamSource(this.mic);
		this.node = new AudioWorkletNode(ctx, "aiq-pcm16", { processorOptions: { rate: AIQ_PCM_RATE } });
		this.node.port.onmessage = (e) => this.send_audio(e.data);
		const mute = ctx.createGain();
		mute.gain.value = 0;
		this.src.connect(this.node).connect(mute).connect(ctx.destination);
		this.unwatch = aiq_mic_watch(ctx, this.src);
		this.out = ctx.createGain();
		this.out.connect(ctx.destination);
		// Yozuv: chap — mijoz (mikrofon), o'ng — AI (OpenAI sinovidagidek)
		const merger = ctx.createChannelMerger(2);
		this.src.connect(merger, 0, 0);
		this.out.connect(merger, 0, 1);
		const dest = ctx.createMediaStreamDestination();
		merger.connect(dest);
		const type = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"].find(
			(t) => window.MediaRecorder && MediaRecorder.isTypeSupported(t));
		if (type) {
			this.rec_ext = type.split("/")[1].split(";")[0];
			this.rec_chunks = [];
			this.rec = new MediaRecorder(dest.stream, { mimeType: type });
			this.rec.ondataavailable = (e) => e.data && e.data.size && this.rec_chunks.push(e.data);
		}
	}

	connect(r) {
		this.r = r;
		this.name = r.name;
		this.aniq = r.eshitish !== "tez"; // server sozlamadan tanlaydi; setup ham shunga qulflangan
		this.on_hide = () => this.beacon();
		window.addEventListener("pagehide", this.on_hide);
		// Token "auth_tokens/…" — Google namunalaridagidek o'zgarishsiz qo'yiladi
		this.ws = new WebSocket(`${r.url}?access_token=${r.token}`);
		this.ws.binaryType = "arraybuffer";
		this.ws.onopen = () => this.ws.send(JSON.stringify({ setup: r.setup }));
		this.ws.onmessage = (e) => this.on_message(e.data);
		this.ws.onclose = (e) => this.on_close(e);
		this.timers.push(setTimeout(() => !this.ready && this.stop(null, __("Gemini 20 soniyada javob bermadi")), 20000));
		if (this.aniq) this.open_stream(r);
	}

	call(method, args) {
		const p = this.chain.then(() => frappe.xcall(AIQ_API + method, args));
		this.chain = p.catch(() => {});
		return p;
	}

	send(msg) {
		if (!this.closed && this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(msg));
	}

	send_text(text) {
		this.send({ clientContent: { turns: [{ role: "user", parts: [{ text }] }], turnComplete: true } });
	}

	// ---------- «Aniq eshitish»: gapni kesish -> Gemini Flash yozadi -> Live'ga matn ----------

	playing() {
		return this.sources.size > 0 || this.play_at > this.ctx.currentTime;
	}

	// ---------- «Aniq»: oqimli eshitish (gemini-3.5-transcribe-live) ----------
	// Mikrofon 16 kHz PCM uzluksiz transkripsiya sessiyasiga ketadi: qisman matn (interimInputTranscription) mijoz
	// pufagida jonli ko'rinadi, yakuniy matn (inputTranscription + generationComplete) Live'ga clientContent bilan boradi.
	// Sessiya ochilmasa yoki uzilsa — shu qo'ng'iroqning qolgan qismi gapni kesib yozish (gemini_eshit) bilan davom etadi.

	stream_active() {
		const st = this.stream;
		return !!(st && st.ready && !st.failed);
	}

	open_stream(r) {
		const o = r.oqim;
		if (!o) return r.oqim_xato ? this.stream_notice(r.oqim_xato) : undefined;
		const st = (this.stream = { ready: false, failed: false, closing: false, turn: null, start: null, end_at: 0, timers: [] });
		try {
			st.ws = new WebSocket(`${o.url}?access_token=${o.token}`);
		} catch (e) {
			return this.stream_fail(__("ulanib bo‘lmadi"));
		}
		st.ws.binaryType = "arraybuffer";
		st.ws.onopen = () => st.ws.send(JSON.stringify({ setup: o.setup }));
		st.ws.onmessage = (e) => this.on_stream_message(e.data);
		st.ws.onerror = () => this.stream_fail(__("aloqa xatosi"));
		st.ws.onclose = (e) => {
			if (!st.closing) this.stream_fail([e.code, e.reason].filter(Boolean).join(": ") || __("aloqa yopildi"));
		};
		st.timers.push(setTimeout(() => !st.ready && this.stream_fail(__("javob bermadi")), 8000));
	}

	stream_notice(msg) {
		frappe.show_alert({ message: aiq_esc(msg), indicator: "orange" }, 8);
	}

	stream_fail(why) {
		const st = this.stream;
		if (!st || st.failed || this.closed) return;
		st.failed = true;
		st.closing = true;
		st.timers.forEach((t) => clearTimeout(t));
		if (st.turn && st.turn.bubble) st.turn.bubble.remove();
		st.turn = null;
		this.hold_audio = false;
		try {
			st.ws.close(1000);
		} catch (e) {
			// allaqachon yopilgan
		}
		if (window.console) console.debug("oqimli eshitish uzildi:", why);
		this.stream_notice(__("Oqimli eshitish uzildi — gap kesib yoziladi ({0})", [why]));
	}

	stream_close() {
		const st = this.stream;
		if (!st) return;
		st.closing = true;
		st.timers.forEach((t) => clearTimeout(t));
		try {
			st.ws.close(1000);
		} catch (e) {
			// allaqachon yopilgan
		}
	}

	stream_send(buffer) {
		const st = this.stream;
		if (st.ws.readyState !== WebSocket.OPEN) return;
		st.ws.send(JSON.stringify({ realtimeInput: { audio: { data: aiq_b64(buffer), mimeType: `audio/pcm;rate=${AIQ_PCM_RATE}` } } }));
	}

	on_stream_message(data) {
		const st = this.stream;
		if (!st || st.failed || this.closed) return;
		let m;
		try {
			m = JSON.parse(typeof data === "string" ? data : new TextDecoder().decode(data));
		} catch (e) {
			return;
		}
		if (m.setupComplete) {
			st.ready = true;
			return;
		}
		if (m.goAway) return this.stream_fail(__("sessiya tugayapti"));
		const va = m.voiceActivity;
		if (va && va.type === "ACTIVITY_START" && !st.turn) {
			st.start = { at: performance.now(), playing: this.playing() };
		} else if (va && va.type === "ACTIVITY_END") {
			st.end_at = performance.now();
		}
		const sc = m.serverContent || {};
		const interim = sc.interimInputTranscription && sc.interimInputTranscription.text;
		const final = sc.inputTranscription && sc.inputTranscription.text;
		if (interim && String(interim).trim()) this.turn_text(String(interim).trim(), false);
		if (final && String(final).trim()) {
			this.turn_text(String(final).trim(), true);
			clearTimeout(st.fin_timer); // generationComplete odatda birga keladi; kelmasa ham tur yopiladi
			st.fin_timer = setTimeout(() => this.turn_finish(), 700);
		}
		if (sc.generationComplete) this.turn_finish();
	}

	// Tur matni birinchi qisman/yakuniy matn kelganda ochiladi (qisqa shovqin «ACTIVITY_START/END» matnsiz o'tadi)
	turn_text(text, is_final) {
		const st = this.stream;
		if (!st.turn) {
			const s = st.start || { at: performance.now(), playing: false };
			const leak = s.playing || this.playing(); // AI ovozi ijro etilayotganda boshlangan «gap» — karnay oqishi bo'lishi mumkin
			st.turn = { t0: s.at, leak, interim: "", final: "", bubble: null, ms: Math.max(0, Math.round(s.at - (this.t0 || s.at))) };
			st.start = null;
			if (!leak) this.cancel_bye();
		}
		const t = st.turn;
		if (is_final) t.final = t.final ? `${t.final} ${text}` : text;
		else t.interim = text;
		if (!t.leak && !is_final) {
			if (!t.bubble) t.bubble = this.agent.pending_bubble(this.name);
			t.bubble.update(text);
		}
	}

	turn_finish() {
		const st = this.stream;
		clearTimeout(st.fin_timer);
		const t = st.turn;
		st.turn = null;
		if (!t) return;
		const done = (matn) => {
			this.hold_audio = false;
			clearTimeout(this.hold_timer);
			if (!matn) return t.bubble && t.bubble.remove();
			this.cancel_bye();
			if (!t.bubble) t.bubble = this.agent.pending_bubble(this.name);
			t.bubble.done(matn);
			this.gap("mijoz", matn + " ", t.ms);
			this.send_text(matn);
			this.flush();
		};
		// Qisman matn yakuniydan to'liqroq bo'lsa (yakuniy faqat oxirini bergan) — qisman olinadi
		let matn = t.final;
		if (t.interim && matn && t.interim.length > matn.length && t.interim.toLowerCase().endsWith(matn.toLowerCase())) matn = t.interim;
		if (!matn) matn = "";
		const barge = this.barge_at > 0 && this.barge_at > t.t0 - 3000; // gap paytida mijoz AI ni bo'lgan (client VAD tasdiqlagan)
		if (t.leak && !barge) return done(""); // AI o'z ovozini eshitib qolgan — Live'ga yuborilmaydi
		if (window.console) console.debug(`oqimli eshitish: gap tugagach ${Math.round(performance.now() - (st.end_at || performance.now()))} ms: ${matn}`);
		done(matn);
	}

	vad_feed(buffer) {
		if (this.closed || this.ending) return;
		for (const ev of this.vad.feed(new Int16Array(buffer), this.playing())) {
			if (ev.type === "start") {
				this.cancel_bye();
				this.speech_t = performance.now() - (this.t0 || performance.now());
				if (ev.barge) {
					this.stop_playback(); // mijoz AI gapini bo'ldi — navbat ham, ijro ham darhol to'xtaydi
					this.hold_audio = true;
					this.barge_at = performance.now();
					clearTimeout(this.hold_timer);
					this.hold_timer = setTimeout(() => (this.hold_audio = false), 8000); // oqimli rejimda tur matnsiz tugashi mumkin
				}
			} else if (ev.type === "utterance" && !this.stream_active()) {
				this.on_utterance(ev); // oqimli eshitish ishlayotganda gapni transkripsiya sessiyasi yozadi
			}
		}
	}

	on_utterance(ev) {
		const wav = aiq_wav(ev.samples);
		const bubble = this.agent.pending_bubble(this.name);
		const savol = (this.ai_buf || this.ai_prev || "").slice(-400);
		const ms = Math.max(0, Math.round(this.speech_t || 0));
		this.stt_chain = this.stt_chain.then(() => this.transcribe(wav, savol, bubble, ms)).catch(() => bubble.remove());
	}

	async transcribe(wav, savol, bubble, ms) {
		const t0 = performance.now();
		let r;
		try {
			r = await frappe.xcall(AIQ_API + "gemini_eshit", { name: this.name, audio: aiq_b64(wav), savol });
		} catch (e) {
			r = { matn: "", xato: __("Gapni matnga aylantirib bo‘lmadi") };
		}
		if (this.closed) return bubble.remove();
		if (r.xato && performance.now() - (this.err_at || -1e5) > 10000) {
			this.err_at = performance.now();
			frappe.show_alert({ message: aiq_esc(r.xato), indicator: "red" }, 8);
		}
		const matn = String(r.matn || "").trim();
		this.hold_audio = false;
		if (!matn) return bubble.remove(); // shovqin yoki xato — Live'ga hech narsa yuborilmaydi
		this.cancel_bye();
		bubble.done(matn); // haqiqiy qator serverdan kelgach (realtime) o'zi o'chadi
		this.gap("mijoz", matn + " ", ms);
		this.send_text(matn);
		this.flush();
		if (window.console) console.debug(`aniq eshitish: ${Math.round(performance.now() - t0)} ms (server ${r.ms} ms, ${r.model})`);
	}

	send_audio(buffer) {
		if (this.ready && this.aniq) {
			if (this.stream_active()) this.stream_send(buffer); // «Aniq»: audio faqat transkripsiya sessiyasiga ketadi, Live'ga emas
			return this.vad_feed(buffer);
		}
		if (this.ready) this.send({ realtimeInput: { audio: { data: aiq_b64(buffer), mimeType: `audio/pcm;rate=${AIQ_PCM_RATE}` } } });
	}

	on_message(data) {
		let m;
		try {
			m = JSON.parse(typeof data === "string" ? data : new TextDecoder().decode(data));
		} catch (e) {
			return;
		}
		if (m.usageMetadata) this.on_usage(m.usageMetadata);
		if (m.setupComplete) this.on_ready();
		if (m.serverContent) this.on_content(m.serverContent);
		if (m.toolCall) this.on_tool(m.toolCall);
	}

	on_ready() {
		if (this.ready) return;
		this.ready = true;
		this.t0 = performance.now();
		this.call("gemini_ulandi", { name: this.name }).catch(() => {});
		if (this.rec) this.rec.start(1000);
		this.send_text(this.r.salom); // AI birinchi gapirsin (Live API foydalanuvchi kirishini kutadi)
		this.timers.push(setInterval(() => this.flush(), 1000));
		this.timers.push(setTimeout(() => this.time_up(), (this.r.maks_soniya || 480) * 1000));
	}

	on_content(sc) {
		if (sc.interrupted) {
			this.cancel_bye();
			this.stop_playback(); // mijoz gapni bo'ldi — navbatdagi ovoz tashlanadi
			this.ai_prev = this.ai_buf || this.ai_prev;
			this.ai_buf = "";
		}
		for (const p of (sc.modelTurn && sc.modelTurn.parts) || []) {
			const d = p.inlineData;
			if (d && d.data && /^audio\/pcm/.test(d.mimeType || "audio/pcm")) {
				const rate = Number(((d.mimeType || "").match(/rate=(\d+)/) || [])[1]) || 24000;
				this.play(d.data, rate);
			}
		}
		if (sc.inputTranscription && sc.inputTranscription.text) this.gap("mijoz", sc.inputTranscription.text);
		if (sc.outputTranscription && sc.outputTranscription.text) {
			this.gap("ai", sc.outputTranscription.text);
			this.ai_buf += sc.outputTranscription.text;
		}
		if (sc.inputTranscription && sc.inputTranscription.text) this.cancel_bye(); // «Tez» rejim: mijoz gapira boshladi
		if (sc.turnComplete) {
			const turn = this.ai_buf;
			this.ai_prev = this.ai_buf || this.ai_prev;
			this.ai_buf = "";
			this.ai_turns += 1;
			if (this.ai_turns > 1 && aiq_farewell(turn)) this.arm_bye();
			this.commit_usage();
			if (this.ending) this.end_after_audio();
		}
	}

	play(b64, rate) {
		if (this.hold_audio) return;
		this.cancel_bye(); // AI yana gapiryapti — xayrlashuv emas edi
		const ctx = this.ctx;
		const bin = atob(b64);
		const n = bin.length >> 1;
		if (!n) return;
		const buf = ctx.createBuffer(1, n, rate);
		const ch = buf.getChannelData(0);
		for (let i = 0; i < n; i++) {
			let v = bin.charCodeAt(2 * i) | (bin.charCodeAt(2 * i + 1) << 8);
			if (v >= 32768) v -= 65536;
			ch[i] = v / 32768;
		}
		const src = ctx.createBufferSource();
		src.buffer = buf;
		src.connect(this.out);
		const at = Math.max(ctx.currentTime + 0.05, this.play_at);
		src.start(at);
		this.play_at = at + buf.duration;
		this.last_audio = performance.now();
		this.sources.add(src);
		src.onended = () => this.sources.delete(src);
	}

	stop_playback() {
		for (const s of this.sources) {
			try {
				s.stop();
			} catch (e) {
				// allaqachon tugagan
			}
		}
		this.sources.clear();
		this.play_at = 0;
	}

	gap(kim, matn, ms) {
		this.queue.push({ kim, matn, ms: ms != null ? ms : Math.round(performance.now() - (this.t0 || performance.now())) });
	}

	flush() {
		if (!this.queue.length || !this.name) return this.chain;
		const bolaklar = this.queue.splice(0);
		return this.call("gemini_gaplar", { name: this.name, bolaklar }).catch(() => {});
	}

	async on_tool(tc) {
		const responses = [];
		this.flush(); // mijozning so'nggi gapi asbobdan oldin yozilsin
		for (const fc of tc.functionCalls || []) {
			let res;
			try {
				res = await this.call("gemini_asbob", { name: this.name, nom: fc.name, args: fc.args || {} });
			} catch (e) {
				res = { natija: { xato: "Server xatosi — mijozga «Menejerimiz aniqlab beradi» deng" } };
			}
			if (res.tugatish) {
				this.ending = true;
				this.end_sabab = String((fc.args && fc.args.sabab) || "").trim().slice(0, 140) || null; // asbobdagi sabab
				this.cancel_bye();
			}
			responses.push({ id: fc.id, name: fc.name, response: res.natija || {} });
		}
		this.send({ toolResponse: { functionResponses: responses } });
		if (this.ending) this.end_after_audio();
	}

	on_usage(u) {
		// Bir tur ichida bir necha marta kelishi mumkin — turdagi eng kattasi olinadi, tur tugaganda qo'shiladi (taxminiy)
		this.turn.kirish = Math.max(this.turn.kirish, u.promptTokenCount || 0);
		this.turn.chiqish = Math.max(this.turn.chiqish, (u.responseTokenCount || 0) + (u.thoughtsTokenCount || 0));
	}

	commit_usage() {
		this.usage.kirish += this.turn.kirish;
		this.usage.chiqish += this.turn.chiqish;
		this.turn = { kirish: 0, chiqish: 0 };
	}

	// Zaxira: model qongiroqni_tugatish'ni chaqirmay xayrlashsa — AI ovozi tugab, ~4 s mijoz gapirmasa o'zimiz uzamiz
	arm_bye() {
		if (this.ending || this.closed) return;
		this.cancel_bye();
		this.bye = { quiet_at: null, deadline: performance.now() + 40000 };
		const tick = () => {
			const b = this.bye;
			if (!b || this.closed || this.ending) return;
			const done = this.play_at <= this.ctx.currentTime && performance.now() - this.last_audio > 300;
			if (done && b.quiet_at === null) b.quiet_at = performance.now();
			if (b.quiet_at !== null && performance.now() - b.quiet_at >= AIQ_XAYR_KUT) {
				this.bye = null;
				return this.stop("AI xayrlashdi (avto)");
			}
			if (performance.now() > b.deadline) return (this.bye = null);
			b.timer = setTimeout(tick, 250);
		};
		this.bye.timer = setTimeout(tick, 250);
	}

	cancel_bye() {
		if (!this.bye) return;
		clearTimeout(this.bye.timer);
		this.bye = null;
	}

	end_after_audio() {
		// AI xayrlashuvini aytib bo'lgach (ovoz tugab, 1.5 s jimlik) uziladi; ko'pi bilan 12 soniya kutiladi
		if (this.end_check) return;
		const deadline = performance.now() + 12000;
		const check = () => {
			const quiet = this.play_at <= this.ctx.currentTime && performance.now() - this.last_audio > 1500;
			if (quiet || performance.now() > deadline) this.stop(this.end_sabab || "AI tugatdi");
			else this.end_check = setTimeout(check, 300);
		};
		this.end_check = setTimeout(check, 1000);
	}

	time_up() {
		if (this.closed || this.ending) return;
		this.send_text(this.r.vaqt_tugadi);
		this.timers.push(setTimeout(() => this.stop("Vaqt chegarasi"), 20000));
	}

	on_close(e) {
		if (this.closed) return;
		const why = [e.code, e.reason].filter(Boolean).join(": ");
		if (!this.ready) return this.stop(null, __("Gemini ulanmadi ({0})", [why || "aloqa yopildi"]));
		this.stop("connection_lost", e.code === 1000 ? null : __("Gemini aloqasi uzildi ({0})", [why]));
	}

	recording() {
		const rec = this.rec;
		if (!rec || rec.state === "inactive") return Promise.resolve(null);
		return new Promise((resolve) => {
			rec.onstop = () => {
				const blob = new Blob(this.rec_chunks, { type: rec.mimeType });
				if (!blob.size) return resolve(null);
				const reader = new FileReader();
				reader.onload = () => resolve(String(reader.result).split(",")[1] || null);
				reader.onerror = () => resolve(null);
				reader.readAsDataURL(blob);
			};
			rec.stop();
		});
	}

	release() {
		this.timers.forEach((t) => clearTimeout(t) || clearInterval(t));
		clearTimeout(this.end_check);
		clearTimeout(this.hold_timer);
		this.stream_close();
		this.cancel_bye();
		window.removeEventListener("pagehide", this.on_hide);
		try {
			this.ws && this.ws.close(1000);
		} catch (e) {
			// allaqachon yopilgan
		}
		this.mic && this.mic.getTracks().forEach((t) => t.stop());
		this.unwatch && this.unwatch();
		this.stop_playback();
	}

	async stop(sabab, xato = null, quiet = false) {
		// quiet: server allaqachon yakunlagan (boshqa oynadan to'xtatildi) yoki sinov umuman boshlanmadi
		if (this.closed) return;
		this.closed = true;
		this.release();
		if (this.agent.gemini === this) this.agent.gemini = null;
		if (this.agent.cur && this.agent.cur.name === this.name) this.agent.render_head();
		if (xato && !this.ready) frappe.msgprint({ title: __("Gemini sinovi boshlanmadi"), message: aiq_esc(xato), indicator: "red" });
		if (this.name && !quiet) {
			const yozuv = await this.recording();
			this.flush();
			this.commit_usage();
			await this.call("gemini_tugadi", {
				name: this.name, sabab, xato, kirish_token: this.usage.kirish, chiqish_token: this.usage.chiqish,
				yozuv, yozuv_ext: this.rec_ext,
			}).catch(() => {});
		}
		this.ctx.close().catch(() => {});
	}

	beacon() {
		// Sahifa yopildi: yozuvsiz yakun (keepalive so'rov sahifa yopilgandan keyin ham yetib boradi)
		if (this.closed || !this.name) return;
		this.closed = true;
		this.release();
		fetch(`/api/method/${AIQ_API}gemini_tugadi`, {
			method: "POST", keepalive: true, credentials: "same-origin",
			headers: { "Content-Type": "application/json", "X-Frappe-CSRF-Token": frappe.csrf_token },
			body: JSON.stringify({ name: this.name, sabab: "Sahifa yopildi", kirish_token: this.usage.kirish, chiqish_token: this.usage.chiqish }),
		}).catch(() => {});
	}
}
