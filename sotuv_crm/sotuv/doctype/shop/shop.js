// Copyright (c) 2026, ismoil and contributors
// For license information, please see license.txt

frappe.ui.form.on("Shop", {
	setup(frm) {
		// Instagram formasi faqat shu do'kon tovariga bog'lanadi (variant emas — rang/o'lchamni menejer so'raydi)
		frm.set_query("tovar", "meta_forms", () => ({
			filters: { shop: frm.doc.name, disabled: 0, variant_of: ["is", "not set"] },
		}));
	},
	refresh(frm) {
		if (frm.is_new()) return;

		frm.add_custom_button(__("Murojaatlar"), () => frappe.set_route("List", "Murojaat", { shop: frm.doc.name }), __("Ko'rish"));
		frm.add_custom_button(__("Tovarlar"), () => frappe.set_route("List", "Item", { shop: frm.doc.name }), __("Ko'rish"));

		// Admin: shu do'kon bilan Sotuv paneli / Sotuv nazorati (faqat shu sessiyada; sotuv/api.set_view_shop)
		if (frappe.user.has_role("System Manager") || frappe.user.has_role("Marketplace Manager")) {
			frm.add_custom_button(__("Sotuv paneli (shu do'kon)"), () =>
				frappe
					.xcall("sotuv_crm.sotuv.api.set_view_shop", { shop: frm.doc.name })
					.then(() => (window.location.href = "/desk/sotuv-paneli"))
			);
		}

		sotuv_meta_buttons(frm);
	},
});

// ---------------- Instagram lead-formalari (sotuv/meta.py) ----------------

function sotuv_meta_buttons(frm) {
	const admin = frappe.user.has_role("System Manager") || frappe.user.has_role("Marketplace Manager");
	const group = __("Instagram forma");
	const connected = !!frm.doc.meta_page_id;
	if (admin || frappe.user.has_role("Shop Seller")) {
		frm.add_custom_button(__("Google Sheets orqali"), () => sotuv_sheets(frm), group);
	}
	if (admin) {
		frm.add_custom_button(connected ? __("Boshqa sahifani ulash") : __("Meta'ga ulash"), () => sotuv_meta_connect(frm), group);
	}
	if (connected) {
		frm.add_custom_button(__("Formalarni yangilash"), () =>
			frappe.call({
				method: "sotuv_crm.sotuv.meta.refresh_forms",
				args: { shop: frm.doc.name },
				freeze: true,
				freeze_message: __("Meta'dan formalar olinmoqda…"),
			}).then((r) => {
				frappe.show_alert({ message: __("Formalar: {0}, yangi murojaat: {1}", [r.message.forms, r.message.saved]), indicator: "green" });
				frm.reload_doc();
			}), group);
		if (admin) {
			frm.add_custom_button(__("Uzish"), () =>
				frappe.confirm(__("«{0}» sahifasi uzilsinmi? Shu sahifa formalaridan murojaat kelmay qoladi.", [frm.doc.meta_page_name]), () =>
					frappe.call({ method: "sotuv_crm.sotuv.meta.disconnect", args: { shop: frm.doc.name }, freeze: true }).then(() => frm.reload_doc())
				), group);
		}
	}
}

// Meta Instant Form → Google Sheets (Meta'ning o'z integratsiyasi) → jadvaldagi Apps Script → murojaat.qabul.
// Meta developer akkaunti kerak emas; kodda do'kon kaliti bor, ekranda yashirilgan (murojaat.sheets_setup)
async function sotuv_sheets(frm) {
	const r = await frappe.xcall("sotuv_crm.sotuv.murojaat.sheets_setup", { shop: frm.doc.name });
	const esc = frappe.utils.escape_html;
	const shown = r.script.replace(/(const KALIT = ")[^"]+/, "$1••••••••••••");
	const items = r.items.length
		? r.items.map((i) => `<tr><td style="width:90px"><b>${i.id}</b></td><td>${esc(i.name)}`
			+ (i.published ? "" : ` <span class="text-muted">— ${__("katalogda yashirin")}</span>`)
			+ (i.soon ? ` <span class="text-muted">— ${__("tez kunda")}</span>` : "") + "</td></tr>").join("")
		: `<tr><td class="text-muted">${__("Do'konda hali tovar yo'q")}</td></tr>`;
	const d = new frappe.ui.Dialog({
		title: __("Instagram forma → Google Sheets → Murojaatlar"),
		size: "large",
		fields: [{ fieldtype: "HTML", fieldname: "body" }],
	});
	d.fields_dict.body.$wrapper.html(`
		${r.local ? `<div class="alert alert-warning small">${__("Bu nusxa lokal: Google unga yeta olmaydi. Kodni ochiq (https) serverdagi saytdan oling.")}</div>` : ""}
		<ol style="padding-left:18px;line-height:1.75;margin-bottom:14px">
			<li><b>Meta Business Suite</b> → ${__("Barcha vositalar")} → <b>Instant Forms</b> (Мгновенные формы) → <b>CRM setup</b> → <b>Google Sheets</b> → ${__("Google akkaunt bilan kiring.")}</li>
			<li><b>New integration</b>: ${__("bitta jadvalni tanlang, har bir formani o'z varag'iga ulang.")}
				<b>${__("Varaq nomini Tovar ID bilan boshlang")}</b>: «1 Audio kitob». ${__("Forma nomi «1 …» bilan boshlansa ham bo'ladi.")}</li>
			<li>${__("Jadvalda")}: <b>${__("Kengaytmalar → Apps Script")}</b> → ${__("pastdagi kodni qo'ying")} → ${__("Saqlash")} → <b>sozlash</b> → <b>Run</b> → ${__("ruxsat bering.")}
				<div class="text-muted small">${__("Google «tasdiqlanmagan ilova» desa: Advanced (Дополнительно) → Go to … → Allow. Bu sizning o'z skriptingiz.")}</div></li>
			<li>${__("Meta'da «Send test lead» bosing: «magazinlar.uz» varag'ida «o'tkazildi: Telefon raqami…» chiqadi — sinov lid shunday bo'ladi. Haqiqiy murojaat 1 daqiqada Sotuv paneli → Murojaatlar'ga tushadi.")}</li>
		</ol>
		<div style="font-weight:600;margin-bottom:6px">${__("Tovar ID'lar")}</div>
		<table class="table table-bordered table-sm small" style="margin-bottom:6px">${items}</table>
		<p class="text-muted small">${__("ID tovar formasida («Tovar ID (reklama)») o'zgartiriladi. Jadvalda «tovar_id» ustuni bo'lsa — o'sha olinadi.")}</p>
		<div style="display:flex;justify-content:space-between;align-items:center;margin-top:14px">
			<span style="font-weight:600">${__("Apps Script kodi")}</span>
			<button class="btn btn-primary btn-sm" data-copy>${__("Kodni nusxalash")}</button>
		</div>
		<pre style="font-size:11px;max-height:220px;overflow:auto;margin-top:6px">${esc(shown)}</pre>
		<div class="alert alert-warning small" style="margin-top:10px">${__("Kod ichida do'kon kaliti bor: jadvalni faqat ishonchli odamlar bilan bo'lishing. Kalit yangilansa (tovar → «SMM havolasi» → Kalitni yangilash), kodni qayta qo'ying.")}</div>`);
	d.fields_dict.body.$wrapper.find("[data-copy]").on("click", () => frappe.utils.copy_to_clipboard(r.script));
	d.show();
}

function sotuv_meta_connect(frm) {
	const explorer = "https://developers.facebook.com/tools/explorer/";
	const d = new frappe.ui.Dialog({
		title: __("Facebook sahifani ulash"),
		fields: [
			{
				fieldtype: "HTML",
				options: `<ol style="padding-left:18px;line-height:1.7;margin-bottom:12px">
					<li>${__("Oching")}: <a href="${explorer}" target="_blank" rel="noopener">Graph API Explorer</a></li>
					<li>${__("Meta App — bizning ilova; User or Page — «Get User Access Token»")}</li>
					<li>${__("Ruxsatlar")}: <code>pages_show_list</code>, <code>pages_read_engagement</code>, <code>pages_manage_metadata</code>, <code>pages_manage_ads</code>, <code>leads_retrieval</code>, <code>business_management</code>, <code>instagram_basic</code>, <code>instagram_manage_comments</code>, <code>instagram_manage_messages</code>, <code>pages_messaging</code>, <code>ads_read</code></li>
					<li>${__("Facebook oynasida do'konning Instagram akkaunti va reklama kabinetini ham belgilang")}</li>
					<li>${__("«Generate Access Token» → sahifani tanlang → tokenni nusxalab pastga qo'ying")}</li>
				</ol>
				<div class="text-muted small">${__("Token saqlanmaydi: undan faqat sahifa tokeni olinadi va shifrlanib saqlanadi.")}</div>`,
			},
			{ fieldname: "user_token", fieldtype: "Small Text", label: __("Access token"), reqd: 1 },
		],
		primary_action_label: __("Ulash"),
		primary_action(values) {
			const run = (page_id) =>
				frappe
					.call({
						method: "sotuv_crm.sotuv.meta.connect",
						args: { shop: frm.doc.name, user_token: values.user_token, page_id },
						freeze: true,
						freeze_message: __("Meta bilan bog'lanmoqda…"),
					})
					.then((r) => {
						const m = r.message || {};
						if (m.pages) return pick(m.pages);
						d.hide();
						frappe.msgprint({
							title: __("Ulandi"),
							indicator: m.warning ? "orange" : "green",
							message: __("«{0}» sahifasi ulandi, formalar: {1}.", [m.page, m.forms]) + (m.ig_username ? `<br>${__("Instagram")}: @${frappe.utils.escape_html(m.ig_username)}` : "")
								+ (m.meta_ad_account ? `<br>${__("Reklama kabineti")}: ${frappe.utils.escape_html(m.meta_ad_account)}` : "")
								+ (m.warning ? `<br><br>${frappe.utils.escape_html(m.warning)}` : "")
								+ "<br><br>" + __("Endi jadvalda har bir formaga tovarni tanlab saqlang."),
						});
						frm.reload_doc();
					});
			const pick = (pages) => {
				const p = new frappe.ui.Dialog({
					title: __("Qaysi sahifa?"),
					fields: [{ fieldname: "page", fieldtype: "Select", label: __("Facebook sahifa"), reqd: 1,
						options: pages.map((x) => ({ value: x.id, label: x.name })) }],
					primary_action_label: __("Ulash"),
					primary_action(v) {
						p.hide();
						run(v.page);
					},
				});
				p.show();
			};
			run();
		},
	});
	d.show();
}
