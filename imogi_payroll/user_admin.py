"""HR mengelola akun login karyawan (permintaan User 2026-11-30).

Role "HR Manager" diberi izin membaca, membuat dan mengubah User, termasuk Role-nya (Custom DocPerm, dipasang oleh
konfigurasi_otoexpert/patches/hr_kelola_user.py). Supaya izin itu tidak bisa dipakai untuk menjadi admin, setiap
simpan User oleh orang yang BUKAN System Manager dicek di sini:

  * akun yang memegang Role admin/HR Manager (ADMIN_ROLES) hanya boleh diubah oleh System Manager - kecuali akunnya
    sendiri (mis. HR mengganti nama/foto/password sendiri);
  * Role yang boleh ditambah atau dicabut hanya HR_ASSIGNABLE_ROLES (Role karyawan/HR); Role lain (System Manager,
    Accounts, Sales, ...) tetap urusan System Manager.

System Manager dan Administrator tidak dibatasi. Panel Module Access dan blokir menu per user tetap khusus System
Manager (otobitz_integration).
"""

import frappe
from frappe import _

# Akun dengan Role ini hanya boleh diubah System Manager (selain oleh pemiliknya sendiri).
ADMIN_ROLES = frozenset({"Administrator", "System Manager", "HR Manager"})

# Role yang boleh diberikan/dicabut oleh HR yang bukan System Manager.
HR_ASSIGNABLE_ROLES = frozenset(
	{
		"Employee",
		"Employee Self Service",
		"Leave Approver",
		"Expense Approver",
		"HR User",
	}
)


def _is_system_manager() -> bool:
	return frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles()


def validate_user(doc, method=None):
	if frappe.flags.in_install or frappe.flags.in_migrate or _is_system_manager():
		return

	new_roles = {r.role for r in doc.get("roles") or []}
	old_roles = (
		set()
		if doc.is_new()
		else set(frappe.get_all("Has Role", filters={"parent": doc.name, "parenttype": "User"}, pluck="role"))
	)

	if doc.name != frappe.session.user and (old_roles | new_roles) & ADMIN_ROLES:
		frappe.throw(
			_("Only a System Manager can change the account of an administrator or HR Manager ({0}).").format(doc.name),
			frappe.PermissionError,
		)

	changed = (new_roles ^ old_roles) - HR_ASSIGNABLE_ROLES
	if changed:
		frappe.throw(
			_("You can only give or remove these Roles: {0}. Ask a System Manager for: {1}").format(
				", ".join(sorted(HR_ASSIGNABLE_ROLES)), ", ".join(sorted(changed))
			),
			frappe.PermissionError,
		)
