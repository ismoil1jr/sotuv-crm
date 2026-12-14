frappe.ui.form.on("AI Qongiroq", {
	refresh(frm) {
		sotuv_pleyer_chiz(frm);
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

// Yozuv pleyeri + xulosa + «kim nima dedi» — faqat textContent / DOM orqali (innerHTML yo‘q).
function sotuv_pleyer_chiz(frm) {
	const f = frm.fields_dict.yozuv_pleyer;
	if (!f) return;
	const root = document.createElement("div");
	root.className = "ai-qongiroq-pleyer";
	const el = (tag, cls, text) => {
		const n = document.createElement(tag);
		if (cls) n.className = cls;
		if (text !== undefined) n.textContent = text;
		return n;
	};
	if (frm.doc.yozuv && !frm.is_new()) {
		const audio = el("audio");
		audio.controls = true;
		audio.preload = "none";
		audio.style.width = "100%";
		audio.src = frm.doc.yozuv;
		root.appendChild(audio);
	} else {
		root.appendChild(el("div", "text-muted", __("Ovoz yozuvi yo‘q")));
	}
	if (frm.doc.tahlil_xulosa) {
		const box = el("div", "", "");
		box.style.cssText = "margin-top:10px;padding:8px 12px;border-left:3px solid var(--primary);background:var(--control-bg)";
		const h = el("div", "text-muted small", __("Qisqa xulosa"));
		box.append(h, el("div", "", frm.doc.tahlil_xulosa));
		root.appendChild(box);
	}
	if (frm.doc.tahlil_transkript) {
		const wrap = el("div", "");
		wrap.style.marginTop = "10px";
		wrap.appendChild(el("div", "text-muted small", __("Suhbat")));
		frm.doc.tahlil_transkript.split("\n").forEach((line) => {
			if (!line.trim()) return;
			const m = line.match(/^\s*(AI|Mijoz)\s*:\s*(.*)$/);
			const kim = m ? m[1] : "";
			const row = el("div", "");
			row.style.cssText = "margin:4px 0;padding:6px 10px;border-radius:8px;max-width:85%;" +
				(kim === "AI" ? "background:#e8f0fe;margin-right:auto" : kim === "Mijoz" ? "background:#e6f4ea;margin-left:auto" : "background:var(--control-bg)");
			if (kim) {
				const b = el("b", "", kim + ": ");
				row.appendChild(b);
			}
			row.appendChild(document.createTextNode(m ? m[2] : line));
			wrap.appendChild(row);
		});
		root.appendChild(wrap);
	}
	f.$wrapper.empty().append(root);
}
