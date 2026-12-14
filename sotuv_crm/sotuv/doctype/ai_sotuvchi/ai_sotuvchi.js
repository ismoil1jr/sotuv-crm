frappe.ui.form.on("AI Sotuvchi", {
	refresh(frm) {
		frm.set_intro(
			"AI bu ma’lumotni telefon va Instagram suhbatlarida ishlatadi: mijoz yetkazish, to‘lov, qaytarish yoki ish vaqti haqida so‘rasa, "
				+ "shu yerda yozilgandan javob beradi. Yozilmagan narsani AI o‘ylab topmaydi — «Menejerimiz aniqlab beradi» deydi.",
			"blue"
		);
	},
});
