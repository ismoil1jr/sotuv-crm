// Murojaat formasi: «🤖 AI qo'ng'iroq» — AI shu mijozga qo'ng'iroq qiladi yoki brauzer/simulyatsiya sinovi
// (ai_qongiroq/api.py). Natija «Qo'ng'iroq AI agent» sahifasida jonli ko'rinadi.

frappe.ui.form.on("Murojaat", {
	refresh(frm) {
		if (frm.is_new() || !frm.doc.telefon) return;
		const go = (name) => frappe.set_route("ai-qongiroq-agent", { qongiroq: name });
		frm.add_custom_button(__("📞 AI qo‘ng‘iroq qilsin"), async () => {
			const name = await frappe.xcall("sotuv_crm.ai_qongiroq.api.boshlash", { murojaat: frm.doc.name });
			go(name);
		}, __("🤖 AI qo‘ng‘iroq"));
		frm.add_custom_button(__("🧪 Simulyatsiya"), async () => {
			const name = await frappe.xcall("sotuv_crm.ai_qongiroq.api.boshlash", { murojaat: frm.doc.name, simulyatsiya: 1 });
			go(name);
		}, __("🤖 AI qo‘ng‘iroq"));
		frm.add_custom_button(__("Qo‘ng‘iroqlar tarixi"), () => frappe.set_route("ai-qongiroq-agent"), __("🤖 AI qo‘ng‘iroq"));
	},
});
