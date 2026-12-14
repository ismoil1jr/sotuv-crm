frappe.ui.form.on("AI Qongiroq", {
	refresh(frm) {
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
