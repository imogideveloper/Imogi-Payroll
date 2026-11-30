"""Menu "User" di sidebar "HR Setup" bawaan HRMS, tepat di bawah "Employee" (permintaan User 2026-11-30).

Supaya setelah membuat Employee, akun login-nya bisa langsung dibuat/diatur dari sidebar yang sama (form User
juga memuat Module Access). Frappe menyembunyikan menu ini sendiri bagi yang tidak boleh membaca User (di prod
hanya System Manager).

Sidebar "HR Setup" adalah record standar HRMS (hrms/workspace_sidebar/hr_setup.json) yang bisa ditulis ulang saat
HRMS diperbarui, jadi dipasang ulang di setiap migrate (after_migrate). Idempoten; hanya menyisipkan satu baris,
menu lain tidak diubah. Tidak mengekspor ke file HRMS (flags.in_import).
"""

import frappe

SIDEBAR = "HR Setup"


def ensure_hr_setup_user_link():
	if not frappe.db.exists("Workspace Sidebar", SIDEBAR) or not frappe.db.exists("DocType", "User"):
		return
	doc = frappe.get_doc("Workspace Sidebar", SIDEBAR)
	items = list(doc.items)
	if any(r.type == "Link" and r.link_type == "DocType" and r.link_to == "User" for r in items):
		return

	pos = next(
		(n + 1 for n, r in enumerate(items) if r.type == "Link" and r.link_type == "DocType" and r.link_to == "Employee"),
		None,
	)
	if pos is None:
		return  # susunan HRMS berubah (tanpa menu Employee): jangan menebak posisi

	rows = [r.as_dict() for r in items]
	fields = (
		"type", "label", "link_to", "link_type", "icon", "child", "indent", "collapsible", "keep_closed",
		"show_arrow", "url", "filters", "route_options", "navigate_to_tab",
	)
	employee = rows[pos - 1]
	user_row = {f: employee.get(f) for f in fields}
	user_row.update({"label": "User", "link_to": "User", "icon": "user", "url": None, "filters": None, "route_options": None})
	rows.insert(pos, user_row)

	doc.set("items", [])
	for r in rows:
		doc.append("items", {f: r.get(f) for f in fields})
	frappe.flags.in_import = True  # jangan ekspor ke file hrms/workspace_sidebar saat developer_mode
	try:
		doc.save(ignore_permissions=True)
	finally:
		frappe.flags.in_import = False
	frappe.clear_cache()
