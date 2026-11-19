// Copyright (c) 2026, ismoil and contributors
// For license information, please see license.txt

frappe.ui.form.on("Sotuv Sozlamalari", {
	refresh(frm) {
		frm.set_intro(
			__("Meta webhook manzili") + `: <code>${location.origin}/api/method/sotuv_crm.sotuv.meta.webhook</code>`,
			"blue"
		);
		if (frm.doc.telegram_bot_username) {
			frm.add_custom_button(__("Sinov xabari"), () => {
				frappe.prompt(
					{ fieldname: "chat_id", fieldtype: "Data", label: __("Telegram ID"), reqd: 1 },
					(v) =>
						frappe
							.xcall("sotuv_crm.telegram_bot.send_test", { chat_id: v.chat_id.trim() })
							.then(() => frappe.show_alert({ message: __("Yuborildi — Telegram'ni tekshiring"), indicator: "green" })),
					__("Sinov xabari"),
					__("Yuborish")
				);
			}, __("Telegram bot"));
		}
	},
});
