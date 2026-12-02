"""Menu "Overtime List" di sidebar "Shift & Attendance" bawaan HRMS, baris pertama grup "Overtime"
(permintaan User 2026-12-02).

Isinya DocType "Overtime" milik imogi_payroll: pengajuan lembur karyawan dari app HRXpert beserta status
workflow-nya (Pending Atasan / Pending HR / Approved / Rejected). Grup bawaan HRMS hanya berisi Overtime Type
dan Overtime Slip.

Sidebar "Shift & Attendance" adalah record standar HRMS yang bisa ditulis ulang saat HRMS diperbarui, jadi
dipasang ulang di setiap migrate (after_migrate), sama seperti setup/hr_setup_sidebar.py. Idempoten; hanya
menyisipkan satu baris, menu lain tidak diubah. Tidak mengekspor ke file HRMS (flags.in_import).
"""

import frappe

SIDEBAR = "Shift & Attendance"
DOCTYPE = "Overtime"
LABEL = "Overtime List"


def ensure_overtime_list_link():
	if not frappe.db.exists("Workspace Sidebar", SIDEBAR) or not frappe.db.exists("DocType", DOCTYPE):
		return
	doc = frappe.get_doc("Workspace Sidebar", SIDEBAR)
	items = list(doc.items)
	if any(r.type == "Link" and r.link_type == "DocType" and r.link_to == DOCTYPE for r in items):
		return

	# tepat di bawah judul grup "Overtime" (Section Break), sebelum Overtime Type
	pos = next(
		(n + 1 for n, r in enumerate(items) if r.type == "Section Break" and r.label == "Overtime"),
		None,
	)
	if pos is None or pos >= len(items):
		return  # susunan HRMS berubah (tanpa grup Overtime): jangan menebak posisi

	rows = [r.as_dict() for r in items]
	fields = (
		"type", "label", "link_to", "link_type", "icon", "child", "indent", "collapsible", "keep_closed",
		"show_arrow", "url", "filters", "route_options", "navigate_to_tab",
	)
	sibling = rows[pos]  # Overtime Type: salin gaya anak grup (child, collapsible, dll.)
	new_row = {f: sibling.get(f) for f in fields}
	new_row.update({"label": LABEL, "link_to": DOCTYPE, "link_type": "DocType", "url": None, "filters": None,
		"route_options": None})
	rows.insert(pos, new_row)

	doc.set("items", [])
	for r in rows:
		doc.append("items", {f: r.get(f) for f in fields})
	frappe.flags.in_import = True  # jangan ekspor ke file hrms/workspace_sidebar saat developer_mode
	try:
		doc.save(ignore_permissions=True)
	finally:
		frappe.flags.in_import = False
	frappe.clear_cache()
