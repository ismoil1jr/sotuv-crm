frappe.ui.form.on("AI Qongiroq", {
	refresh(frm) {
		sotuv_pleyer_chiz(frm);
		// Ortiqchasi yashiriladi: pleyer, xulosa va transkript yuqoridagi blokda ko'rsatiladi
		const tahlil = !!frm.doc.tahlil_transkript;
		frm.toggle_display("yozuv", !frm.doc.yozuv);
		frm.toggle_display("tahlil_transkript", false);
		frm.toggle_display("tahlil_xulosa", false);
		frm.toggle_display("tahlil_model", false);
		frm.toggle_display("transkript", !tahlil && !!frm.doc.transkript);
		const admin = frappe.user.has_role("System Manager") || frappe.user.has_role("Marketplace Manager");
		if (frm.is_new() || !admin || !frm.doc.yozuv) return;
		frm.add_custom_button(__("Gemini tahlilini qayta ishga tushirish"), () => {
			frappe.call({
				method: "sotuv_crm.ai_qongiroq.tahlil.qayta_ishga_tushir",
				args: { name: frm.doc.name },
				freeze: true,
				callback: () => {
					frappe.show_alert({ message: __("Gemini tahlili navbatga qo‘yildi"), indicator: "green" });
					frm.reload_doc();
				},
			});
		});
	},
});

// Yozuv — Telegram'dagi ovozli xabar kabi (mp.voice_note, public/js/voice_note.js); qisqa xulosa;
// transkript — oddiy «AI: …» / «Mijoz: …» qatorlari kulrang qutida (Telefon Qongiroq transkripti kabi).
// Ma'lumot faqat textContent orqali qo'yiladi (mp.voice_note URL'ni o'zi escape qiladi).
function sotuv_pleyer_chiz(frm) {
	const f = frm.fields_dict.yozuv_pleyer;
	if (!f) return;
	const $root = $('<div class="ai-qongiroq-pleyer"></div>');
	if (frm.doc.yozuv && !frm.is_new()) {
		$root.append(mp.voice_note(frm.doc.yozuv, { date: frm.doc.boshlandi ? frappe.datetime.str_to_user(frm.doc.boshlandi) : "" }));
		$('<div class="text-muted small"></div>').text(__("Chap quloq — mijoz, o‘ng quloq — AI")).appendTo($root);
	} else {
		$('<div class="text-muted"></div>').text(__("Ovoz yozuvi yo‘q")).appendTo($root);
	}
	const sarlavha = (t) => $('<div class="text-muted small" style="margin-top:12px;margin-bottom:4px"></div>').text(t);
	const quti = (t) => $('<div class="like-disabled-input" style="white-space:pre-wrap;height:auto;min-height:0;max-height:none;line-height:1.5;padding:8px 10px"></div>').text(t);
	if (frm.doc.tahlil_xulosa) {
		$root.append(sarlavha(__("Qisqa xulosa")), quti(frm.doc.tahlil_xulosa));
	}
	const norm = (x) => String(x || "").toLowerCase().replace(/[‘’ʻʼ`´']/g, "'").replace(/[^\p{L}\p{N}']+/gu, " ").trim();
	const d = frm.doc;
	if (d.natija === "Oladi" && d.tahlil_manzil && d.toliq_manzil && norm(d.tahlil_manzil) !== norm(d.toliq_manzil)) {
		$('<div class="alert alert-warning small" style="margin-top:10px;margin-bottom:0"></div>')
			.text(__("⚠️ Qo‘ng‘iroqdan keyingi tahlilda manzil boshqacha eshitildi: {0}. Menejer tekshirsin.", [d.tahlil_manzil]))
			.appendTo($root);
	}
	const matn = (d.tahlil_transkript || "").split("\n").map((l) => l.trim()).filter(Boolean).join("\n");
	if (matn) $root.append(sarlavha(__("Transkript (nutq → matn)")), quti(matn));
	f.$wrapper.empty().append($root);
	mp.voice_init(f.$wrapper);
}
