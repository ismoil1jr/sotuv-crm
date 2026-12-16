app_name = "sotuv_crm"
app_title = "Sotuv CRM"
app_publisher = "ismoil"
app_description = "Sotuv CRM: murojaatlar, qo\'ng\'iroqlar, Instagram AI va AI qo\'ng\'iroq agenti"
app_email = "ismoilerkinov87@gmail.com"
app_license = "mit"

# Apps
# ------------------

required_apps = ["frappe/erpnext"]

# Desk bosh ekranidagi ikonka: adminga "Sotuv CRM", do'kon a'zosiga o'z do'koni nomi bilan (boot.boot_session)
add_to_apps_screen = [
	{
		"name": "sotuv_crm",
		"logo": "/assets/sotuv_crm/images/sotuv-crm.svg",
		"title": "Sotuv CRM",
		"route": "/desk/sotuv-paneli",
		"has_permission": "sotuv_crm.boot.has_app_permission",
	}
]

# The dock, the rail down the left of the desk, is a document rather than a hook. Author it in
# Manage Dock on a developer-mode site and press Export to App, and it is written to
# `sotuv_crm/dock/sotuv_crm/sotuv_crm.json` for git to carry. An app that ships none has no
# rail: its sidebar gets a switcher in the header instead.
#
# A companion app, one that extends a host app rather than standing on its own, says so with
# `mount_on` on that same record, and its entries are appended to the host's rail. Mounting keeps
# the companion off the apps screen, so it takes precedence over any add_to_apps_screen above.

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/sotuv_crm/css/sotuv_crm.css"
# Qo'ng'iroq yozuvi pleyeri (mp.voice_note) va yangi murojaat signali (ovoz + ekrandagi xabar); «Tovar qo‘shish» sidebar bandi shu tabda ochiladi va yonadi
app_include_js = ["/assets/sotuv_crm/js/voice_note.js", "/assets/sotuv_crm/js/sotuv_notify.js", "/assets/sotuv_crm/js/sotuv_sidebar.js"]

# include js, css files in header of web template
# web_include_css = "/assets/sotuv_crm/css/sotuv_crm.css"
# web_include_js = "/assets/sotuv_crm/js/sotuv_crm.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "sotuv_crm/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# Tovar formasida «SMM havolasi» (Instagram reklama formasi → murojaat shu tovar bo'yicha)
doctype_js = {
	"Item": "public/js/item_crm.js",
	# Murojaat formasida «🤖 AI qo'ng'iroq» tugmasi (ai_qongiroq)
	"Murojaat": "public/js/murojaat_ai.js",
}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_kanban_js = {"doctype" : "public/js/doctype_kanban.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "sotuv_crm/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "sotuv_crm.utils.jinja_methods",
# 	"filters": "sotuv_crm.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "sotuv_crm.install.before_install"
after_install = "sotuv_crm.setup.after_install"
after_migrate = "sotuv_crm.setup.after_migrate"

# Desk boot: frappe.boot.sotuv_shop (do'kon a'zosi — foydalanuvchi bo'yicha, admin — sessiya bo'yicha)
boot_session = "sotuv_crm.boot.boot_session"
extend_bootinfo = "sotuv_crm.boot.extend_bootinfo"

# Uninstallation
# ------------

# before_uninstall = "sotuv_crm.uninstall.before_uninstall"
# after_uninstall = "sotuv_crm.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "sotuv_crm.utils.before_app_install"
# after_app_install = "sotuv_crm.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "sotuv_crm.utils.before_app_uninstall"
# after_app_uninstall = "sotuv_crm.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "sotuv_crm.build.after_build"

# To hook into the build process of other apps
# The list of apps being built is passed as an argument

# after_app_build = "sotuv_crm.build.after_app_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "sotuv_crm.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["sotuv_crm.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# Yagona kompaniya: do'kon bo'yicha cheklov yo'q (sotuv_crm/permissions.py); Shop ro'yxati faqat a'zoga o'z do'koni
permission_query_conditions = {
	"Shop": "sotuv_crm.permissions.shop_list_query",
	"Item": "sotuv_crm.permissions.item_query",
	"Item Price": "sotuv_crm.permissions.item_price_query",
	"Warehouse": "sotuv_crm.permissions.warehouse_query",
	"Murojaat": "sotuv_crm.permissions.murojaat_query",
	"Telefon Qongiroq": "sotuv_crm.permissions.telefon_qongiroq_query",
	"Menejer Xulosasi": "sotuv_crm.permissions.menejer_xulosasi_query",
	"Instagram Xabar": "sotuv_crm.permissions.instagram_xabar_query",
	"AI Qongiroq": "sotuv_crm.permissions.ai_qongiroq_query",
	# Sotuvchi boshqa do'konlar a'zolarini va adminlarni ko'rmasin (Desk User'da standart "Select" bor)
	"User": "sotuv_crm.permissions.user_query",
}
has_permission = {
	# Do'konga tegishli yozuvlar: a'zo — faqat o'z do'koniniki, a'zo bo'lmagan (admin emas) — hech biri
	"Shop": "sotuv_crm.permissions.shop_record_has_permission",
	"Item": "sotuv_crm.permissions.shop_has_permission",
	"Item Price": "sotuv_crm.permissions.shop_has_permission",
	"Murojaat": "sotuv_crm.permissions.shop_has_permission",
	"Telefon Qongiroq": "sotuv_crm.permissions.telefon_qongiroq_has_permission",
	"Menejer Xulosasi": "sotuv_crm.permissions.shop_has_permission",
	"Instagram Xabar": "sotuv_crm.permissions.shop_has_permission",
	"AI Qongiroq": "sotuv_crm.permissions.shop_has_permission",
	"User": "sotuv_crm.permissions.user_has_permission",
}

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	# Do'kon a'zosi User formasida o'z rolini yo'qotmasin va admin bo'lib qolmasin (shop.user_validate)
	"User": {"validate": "sotuv_crm.sotuv.doctype.shop.shop.user_validate"},
	"Item": {
		# Tovar do'konga o'zi biriktiriladi; Tovar ID (reklama) — do'kon ichida takrorlanmaydi
		"before_insert": "sotuv_crm.permissions.item_before_insert",
		"before_validate": ["sotuv_crm.permissions.set_shop", "sotuv_crm.sotuv.tovar_forma.item_tayyorla"],
		# Oddiy tovar formasi: «Sotish narxi» ↔ Item Price (AI shu narxni aytadi)
		"onload": "sotuv_crm.sotuv.tovar_forma.item_onload",
		# AI sotuvchi kartochkasi: rasmlar o'zgarsa Gemini'ga navbat; Instagram post havolalari bitta tovarga tegishli
		"validate": [
			"sotuv_crm.sotuv.murojaat.item_tovar_id",
			"sotuv_crm.sotuv.tovar_ai.validate",
			"sotuv_crm.sotuv.tovar_ai.ig_postlar_tekshir",
		],
		"on_update": ["sotuv_crm.sotuv.tovar_ai.on_update", "sotuv_crm.sotuv.tovar_forma.item_narx"],
	},
	"Item Price": {
		"before_validate": "sotuv_crm.permissions.set_shop",
		"on_update": "sotuv_crm.sotuv.tovar_forma.narx_tovarga",
	},
	# Yagona kompaniya: `shop` bo'sh bo'lsa «Asosiy do'kon» (Sotuv sozlamalari) qo'yiladi
	"Murojaat": {"before_validate": "sotuv_crm.permissions.fill_shop"},
	"Instagram Xabar": {"before_validate": "sotuv_crm.permissions.fill_shop"},
	"AI Qongiroq": {"before_validate": "sotuv_crm.permissions.fill_shop"},
	"Menejer Xulosasi": {"before_validate": "sotuv_crm.permissions.fill_shop"},
	"Telefon Qongiroq": {"before_validate": "sotuv_crm.permissions.fill_shop"},
}

# Scheduled Tasks
# ---------------

scheduler_events = {
	"hourly": [
		# Sotuv paneli: qayta qo'ng'iroq sanasi kelgan murojaatlar — menejerga eslatma
		"sotuv_crm.sotuv.api.remind_callbacks",
		# Notanish raqamli qo'ng'iroqlar: 24 soatda murojaat bo'lmasa — yozuvi bilan o'chadi (sotuv/telefoniya.py)
		"sotuv_crm.sotuv.telefoniya.purge_unknown_calls",
	],
	"cron": {
		# Instagram izohlari va Direct: yangilari yig'ilib, AI javobiga navbatga qo'yiladi (sotuv/instagram.py)
		# AI qo'ng'iroq: yangi murojaatlarga avtomatik qo'ng'iroq (sozlamada yoqilgan bo'lsa, ish vaqtida)
		"* * * * *": ["sotuv_crm.sotuv.instagram.poll", "sotuv_crm.ai_qongiroq.avto.avtomatik"],
		# Qo'ng'iroq yozuvlari: o'tkazib yuborilgan transkripsiyalar (AI) va saqlash muddati o'tgan fayllar
		# Tovar rasmlari: «Navbatda» qolganlar (kvota tugagan bo'lsa) Gemini'ga qayta ko'rsatiladi (sotuv/tovar_ai.py)
		"*/15 * * * *": ["sotuv_crm.sotuv.stt.process_queue", "sotuv_crm.ai_qongiroq.tahlil.navbat",
			"sotuv_crm.sotuv.tovar_ai.navbat"],
		# Instagram lead-formalari: webhook kelmay qolgan lidlar ham murojaat bo'lib tushadi (sotuv/meta.py)
		# AI qo'ng'iroq: ishchisi o'lib qolgan qo'ng'iroqlar «Xato» bilan yopiladi
		"*/10 * * * *": ["sotuv_crm.sotuv.meta.poll_leads", "sotuv_crm.ai_qongiroq.avto.osilib_qolganlar"],
		"30 3 * * *": ["sotuv_crm.sotuv.stt.cleanup_old_recordings"],
	},
}

# frappe.clear_cache() (bench migrate / deploy) bularni o'chirmaydi: operator Direct'da yozgan mijozga AI 24 soat jim
# turadi (sotuv/instagram_dm.py). Kalit o'chsa ham keyingi tekshiruv Meta'dagi xabar vaqtidan uni qayta tiklaydi.
persistent_cache_keys = ["mp_ig_human:*"]

# scheduler_events = {
# 	"all": [
# 		"sotuv_crm.tasks.all"
# 	],
# 	"daily": [
# 		"sotuv_crm.tasks.daily"
# 	],
# 	"hourly": [
# 		"sotuv_crm.tasks.hourly"
# 	],
# 	"weekly": [
# 		"sotuv_crm.tasks.weekly"
# 	],
# 	"monthly": [
# 		"sotuv_crm.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "sotuv_crm.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "sotuv_crm.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# ASMIZ Call Agent (sotuv menejeri telefonidagi ilova) manzilni o'zi qo'shadi — ikkalasi bizning telefoniyaga
override_whitelisted_methods = {
	"asmiz_call.api.ingest_call": "sotuv_crm.sotuv.telefoniya.ingest_call",
	"target_zenit.telefoniya.api.ingest_call": "sotuv_crm.sotuv.telefoniya.ingest_call",
}
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "sotuv_crm.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["sotuv_crm.utils.before_request"]
# after_request = ["sotuv_crm.utils.after_request"]

# Job Events
# ----------
# before_job = ["sotuv_crm.utils.before_job"]
# after_job = ["sotuv_crm.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"sotuv_crm.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

