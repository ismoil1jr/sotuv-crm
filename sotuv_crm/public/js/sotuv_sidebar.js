// «Tovar qo‘shish» sidebar bandi (sotuv/sidebar/sotuv/sotuv.json: link_type URL, /desk/item/new).
// Frappe URL bandlarini doim yangi tabda ochadi (sidebar_item.html: target="_blank") va yangi Item
// formasida (/desk/item/new-item-…) «Tovarlar»ni yoqadi, chunki /desk/item shu yo‘lni ham qamraydi.
// Bu yerda: oddiy bosish shu tabning o‘zida yangi tovar formasini ochadi (Ctrl/Cmd/o‘rta tugma bilan
// bosish — avvalgidek yangi tab), yangi formada esa «Tovar qo‘shish» yonadi.
(function () {
	// Frappe shell nomini qo'shadi: /desk/sotuv/item/new — shuning uchun oxiri bo'yicha
	const ANCHOR = '.item-anchor[href$="/item/new"]';
	const NEW_ITEM = /\/item\/new-item-/;

	$(document).on("click", ANCHOR, function (e) {
		if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button !== 0) return;
		e.preventDefault();
		frappe.new_doc("Item");
	});

	const Sidebar = frappe.ui && frappe.ui.Sidebar;
	if (!Sidebar || !Sidebar.prototype.find_active_item) return;
	const find_active_item = Sidebar.prototype.find_active_item;
	Sidebar.prototype.find_active_item = function () {
		const found = find_active_item.apply(this, arguments);
		if (!NEW_ITEM.test(decodeURIComponent(window.location.pathname))) return found;
		const $row = $(ANCHOR).first().parent();
		if (!$row.length) return found;
		if (this.active_item) this.active_item.removeClass("active-sidebar");
		this.active_item = $row;
		return true;
	};
})();
