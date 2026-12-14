// Tovar formasi (CRM): Instagram reklama formasi uchun «SMM havolasi» — murojaat shu tovar bo'yicha tushadi
// (sotuv/murojaat.py: smm_link, reset_smm_key). Eski marketplace'dagi item_seller.js'ning CRM'ga kerakli qismi.
(() => {
	frappe.ui.form.on("Item", {
		setup(frm) {
			// AI mijozga narxni aytishi uchun narx bo'lishi shart (serverda majburiy emas: boshqa yo'llar bilan ham tovar yaratiladi)
			frm.set_df_property("standard_rate", "reqd", 1);
		},
		refresh(frm) {
			sheets_eslatma(frm);
			ai_rasm_tugma(frm);
			if (!frm.is_new() && !frm.doc.variant_of && frm.doc.shop
				&& (frappe.user.has_role("Shop Seller") || frappe.user.has_role("System Manager") || frappe.user.has_role("Marketplace Manager"))) {
				frm.add_custom_button("📣 SMM havolasi", () => show_smm_link(frm));
			}
		},
	});

	// Saqlangan tovarda: Tovar ID va uni Google Sheets'ga qayerga yozish kerakligi
	function sheets_eslatma(frm) {
		if (frm.is_new() || !frm.doc.mp_tovar_id) return;
		const id = frappe.utils.escape_html(String(frm.doc.mp_tovar_id));
		frm.set_intro(
			`Tovar ID: <b>${id}</b> — Google Sheets’dagi <b>tovar_id</b> ustuniga (yoki varaq nomiga) shu raqamni yozing: ` +
			`target murojaatlari shu tovarga tushadi. <a href="#" class="mp-nusxa">Nusxalash</a>`,
			"blue"
		);
		frm.layout.wrapper.find(".mp-nusxa").off("click").on("click", (e) => {
			e.preventDefault();
			frappe.utils.copy_to_clipboard(String(frm.doc.mp_tovar_id));
		});
	}

	// AI sotuvchi kartochkasi: rasmlarni Gemini'ga ko'rsatish (sotuv/tovar_ai.py). Natija tayyor bo'lganda forma o'zi yangilanadi
	function ai_rasm_tugma(frm) {
		if (frm.is_new() || frm.doc.variant_of || !frappe.model.can_write("Item")) return;
		const holat = frm.doc.ai_rasm_holat;
		if (holat) {
			frm.dashboard.set_headline_alert(
				holat === "Navbatda" ? "AI rasmni ko‘rmoqda…" : holat === "Tayyor" ? "AI rasmni ko‘rdi" : `AI rasmni ko‘ra olmadi: ${frappe.utils.escape_html(frm.doc.ai_rasm_xato || "")}`,
				holat === "Xato" ? "red" : holat === "Tayyor" ? "green" : "orange"
			);
		}
		frm.add_custom_button("Rasmlarni AI’ga ko‘rsatish", async () => {
			if (frm.is_dirty()) await frm.save();
			await frappe.xcall("sotuv_crm.sotuv.tovar_ai.rasmlarni_korsat", { item: frm.doc.name });
			frappe.show_alert({ message: "Rasmlar AI’ga yuborildi — bir necha soniyada tavsif chiqadi", indicator: "blue" });
			frm.reload_doc();
		}, "AI sotuvchi");
		if (!frm.__tovar_ai_realtime) {
			frm.__tovar_ai_realtime = true;
			frappe.realtime.on("tovar_ai_holat", (data) => {
				if (cur_frm && cur_frm.doctype === "Item" && cur_frm.doc.name === data.name && !cur_frm.is_dirty()) cur_frm.reload_doc();
			});
		}
	}

	// SMM: Instagram lead-formasi (Instant Form) → Make → murojaat.qabul. Dialog Make'dagi HTTP modul sozlamalarini
	// qatorma-qator beradi; kalit havolada emas, sarlavhada (murojaat.smm_link)
	async function show_smm_link(frm) {
		const r = await frappe.xcall("sotuv_crm.sotuv.murojaat.smm_link", { item: frm.doc.name });
		const d = new frappe.ui.Dialog({
			title: `SMM havolasi: ${r.item_name || frm.doc.item_name}`,
			size: "large",
			fields: [{ fieldtype: "HTML", fieldname: "body" }],
		});
		render_smm(d, r, frm);
		d.show();
	}

	function render_smm(d, r, frm) {
		const esc = frappe.utils.escape_html;
		// Faqat ism va telefon (CEO): qaysi tovar — URL'da. Make'da qiymatlar 1-moduldan (Watch Leads) tanlab qo'yiladi
		const body = JSON.stringify({ ism: "{{Full name}}", telefon: "{{Phone number}}" }, null, 2);
		const local = /\/\/(localhost|127\.|10\.|192\.168\.)/.test(r.url);
		const curl = `curl -X POST '${r.url}' -H '${r.header}: ${r.kalit}' -H 'Content-Type: application/json' -d '{"ism":"Ali","telefon":"+998901234567"}'`;
		const row = (label, value, copy, extra = "") => `
			<tr><td class="text-muted" style="width:150px;vertical-align:middle">${label}</td>
				<td style="vertical-align:middle"><div style="display:flex;gap:6px;align-items:center">
					<code style="flex:1;word-break:break-all;font-size:12px" ${extra}>${esc(value)}</code>
					${copy ? `<button class="btn btn-default btn-xs" data-copy="${esc(copy)}">Nusxalash</button>` : ""}
				</div></td></tr>`;
		d.fields_dict.body.$wrapper.html(`
			<p>Instagram reklamasidagi forma (<b>Instant Form</b>) to'ldirilganda murojaat <b>shu tovar bo'yicha</b> Sotuv panelining
				«Murojaatlar» bo'limiga tushadi. Har bir tovar (reklama) — o'z havolasi.</p>
			${local ? `<div class="alert alert-warning small">Bu manzil hozir faqat shu kompyuterda ishlaydi — Instagram va Make unga yeta olmaydi.
				Serverdagi saytdan (domen bilan) qayta oching.</div>` : ""}
			<p class="small"><b>Make.com:</b> 1-modul — <b>Facebook Lead Ads → Watch Leads</b> (sahifa va formani tanlang),
				2-modul — <b>HTTP → Make a request</b>, sozlamalari:</p>
			<table class="table table-bordered table-sm small" style="margin-bottom:8px">
				${row("URL", r.url, r.url)}
				${row("Method", "POST")}
				${row("Header: Name", r.header, r.header)}
				${row("Header: Value", "•".repeat(12), r.kalit, "data-key")}
				${row("Body type", "Raw · JSON (application/json)")}
			</table>
			<div style="display:flex;justify-content:space-between;align-items:center">
				<span class="small"><b>Request content</b> — qiymatlarni 1-moduldan tanlab qo'ying:</span>
				<button class="btn btn-default btn-xs" data-copy="${esc(body)}">Nusxalash</button>
			</div>
			<pre style="font-size:12px;margin-top:4px">${esc(body)}</pre>
			<p class="text-muted small">Faqat 2 ta maydon: <code>ism</code> va <code>telefon</code> (majburiy faqat telefon). Qaysi tovar ekani URL'da —
				tanada shart emas. Bir xil mijoz 10 daqiqa ichida qayta yuborilsa, ikkinchi marta yozilmaydi.</p>
			<p class="text-muted small"><b>Tekshirish:</b> Meta'ning «Lead Ads Testing Tool»ida sinov lead yuboring — murojaat «Murojaatlar»da chiqadi,
				Make'dagi javobda esa <code>tovar_nomi</code> ko'rinadi.</p>
			<details class="small text-muted"><summary>Dasturchi uchun sinov (curl)</summary>
				<pre style="font-size:11px;white-space:pre-wrap;word-break:break-all;margin-top:6px">${esc(curl)}</pre></details>
			<div class="alert alert-warning small" style="margin-top:12px;display:flex;gap:10px;align-items:center;justify-content:space-between">
				<span>Kalit — do'kon paroli kabi: faqat Make'ga qo'ying, chat va hujjatlarga yozmang. Begona qo'lga o'tgan bo'lsa — yangilang.</span>
				<button class="btn btn-default btn-xs" data-reset>Kalitni yangilash</button>
			</div>`);
		const $w = d.fields_dict.body.$wrapper;
		$w.find("[data-copy]").on("click", (e) => frappe.utils.copy_to_clipboard($(e.currentTarget).attr("data-copy")));
		// Kalit ekranda ochiq turmasin: bosilsa ko'rinadi
		$w.find("[data-key]").css("cursor", "pointer").attr("title", "Ko'rsatish").one("click", (e) => $(e.currentTarget).text(r.kalit));
		$w.find("[data-reset]").on("click", () =>
			frappe.confirm("Eski kalit darhol ishlamay qoladi — Make'dagi Header: Value'ni yangisiga almashtirish kerak. Davom etilsinmi?", async () => {
				const fresh = await frappe.xcall("sotuv_crm.sotuv.murojaat.reset_smm_key", { item: frm.doc.name });
				render_smm(d, fresh, frm);
				frappe.show_alert({ message: "Yangi kalit yaratildi — Make'ga qo'ying", indicator: "green" });
			})
		);
	}
})();
