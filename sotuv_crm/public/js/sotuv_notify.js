// Yangi murojaat (va «Bugun qayta qo'ng'iroq» eslatmasi) tushganda menejerga: ovoz + bosilsa Sotuv panelida o'sha
// murojaatni ochadigan xabar. Qo'ng'iroqchadagi (bell) yozuvni server Notification Log orqali qo'yadi (sotuv/murojaat._notify).
window.mp = window.mp || {};

$(document).on("app_ready", () => {
	frappe.realtime.on("sotuv_new_lead", (data) => {
		frappe.utils.play_sound("alert");
		const alert = frappe.show_alert({ message: `📣 ${frappe.utils.escape_html(data.subject)}`, indicator: "green" }, 20);
		alert?.on?.("click", () => {
			window.location.href = `/desk/sotuv-paneli?murojaat=${encodeURIComponent(data.name)}`;
		});
		const list = window.cur_list;
		if (list && list.doctype === "Murojaat") list.refresh();
	});
});
