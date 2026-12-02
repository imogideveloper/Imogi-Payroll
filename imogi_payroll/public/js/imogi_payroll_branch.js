// Branch form: peta "Lokasi Absen" (user 2026-12-02: "munculin mapsnya biar maintenance gampang").
//
// Di bawah Radius Absen: pin di Koordinat Cabang + lingkaran radius absen, jadi kelihatan apakah titik
// dan radiusnya pas dengan bangunan cabang. Klik peta / geser pin: Koordinat Cabang terisi
// ("lat, lng", 6 desimal - format yang dibaca checkin_gate.parse_coordinates). Leaflet bawaan Frappe
// (libs.bundle, window.L) dan tile frappe.utils.map_defaults; tidak ada library tambahan.
(() => {
	const INDONESIA = { center: [-2.5, 118], zoom: 5 };
	const ZOOM = 18;

	function parse(value) {
		const parts = String(value || "").replace(";", ",").split(",").map((p) => p.trim());
		if (parts.length !== 2) return null;
		const lat = parseFloat(parts[0]);
		const lng = parseFloat(parts[1]);
		if (isNaN(lat) || isNaN(lng) || Math.abs(lat) > 90 || Math.abs(lng) > 180 || (!lat && !lng)) return null;
		return [lat, lng];
	}

	const fmt = (latlng) => `${latlng.lat.toFixed(6)}, ${latlng.lng.toFixed(6)}`;

	function render(frm) {
		const field = frm.fields_dict.checkin_radius || frm.fields_dict.checkin_coordinates;
		if (!field || !window.L) return;

		if (!frm._ip_map || !document.body.contains(frm._ip_map_el)) {
			$(field.wrapper).parent().find(".ip-branch-map-wrap").remove();
			const id = frappe.dom.get_unique_id();
			// its own block after the field (not inside it): the horizontal label/input layout of the form
			// would squeeze it into the field's row and push the inputs aside
			const $wrap = $(`<div class="ip-branch-map-wrap" style="width:100%; clear:both; margin:4px 0 12px">
				<div id="${id}" class="border rounded" style="height:380px; width:100%; z-index:1"></div>
				<div class="text-muted small" style="margin-top:6px; display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap">
					<span>${__("Klik peta atau geser pin untuk mengisi Koordinat Cabang. Lingkaran = radius absen.")}</span>
					<span style="display:flex; gap:12px; align-items:center">
						<button type="button" class="btn btn-xs btn-default ip-branch-here">${__("Pakai Lokasi Saya")}</button>
						<a class="ip-branch-gmaps" target="_blank" rel="noopener">${__("Buka di Google Maps")}</a>
					</span>
				</div>
			</div>`).insertAfter(field.wrapper);
			frm._ip_map_el = $wrap.find(`#${id}`)[0];
			$wrap.find(".ip-branch-here").on("click", () => use_my_location(frm));

			const tile = frappe.utils.map_defaults.tiles.default_tile;
			const map = L.map(frm._ip_map_el, { scrollWheelZoom: false });
			L.tileLayer(tile.url, tile.options).addTo(map);
			map.on("click", (e) => set_point(frm, e.latlng));
			frm._ip_map = map;
			frm._ip_marker = null;
			frm._ip_circle = null;
		}
		update(frm);
		// the form may still be laying out (tab / section just shown): size the map once it is visible
		setTimeout(() => frm._ip_map && frm._ip_map.invalidateSize(), 300);
	}

	function set_point(frm, latlng) {
		if (frm.doc.docstatus > 0 || !frm.fields_dict.checkin_coordinates || frm.fields_dict.checkin_coordinates.df.read_only) return;
		frm.set_value("checkin_coordinates", fmt(latlng));
	}

	function update(frm) {
		const map = frm._ip_map;
		if (!map) return;
		const point = parse(frm.doc.checkin_coordinates);
		const radius = cint(frm.doc.checkin_radius) || 50;
		const $link = $(frm._ip_map_el).closest(".ip-branch-map-wrap").find(".ip-branch-gmaps");

		if (!point) {
			if (frm._ip_marker) map.removeLayer(frm._ip_marker);
			if (frm._ip_circle) map.removeLayer(frm._ip_circle);
			frm._ip_marker = frm._ip_circle = null;
			map.setView(INDONESIA.center, INDONESIA.zoom);
			$link.hide();
			return;
		}

		if (!frm._ip_marker) {
			frm._ip_marker = L.marker(point, { draggable: true }).addTo(map);
			frm._ip_marker.on("dragend", (e) => set_point(frm, e.target.getLatLng()));
			frm._ip_circle = L.circle(point, { radius, color: "#2563eb", weight: 2, fillOpacity: 0.12 }).addTo(map);
			map.setView(point, ZOOM);
		} else {
			frm._ip_marker.setLatLng(point);
			frm._ip_circle.setLatLng(point).setRadius(radius);
			if (!map.getBounds().contains(point)) map.panTo(point);
		}
		$link.attr("href", `https://www.google.com/maps?q=${point[0]},${point[1]}`).show();
	}

	frappe.ui.form.on("Branch", {
		refresh: render,
		checkin_coordinates: update,
		checkin_radius: update,
	});

	// Tombol "Pakai Lokasi Saya" (user 2026-12-02): isi Koordinat Cabang dari GPS perangkat yang dipakai,
	// mis. HR yang sedang berdiri di outlet. Peta di atas ikut berpindah lewat handler checkin_coordinates.
	frappe.ui.form.on("Branch", {
		refresh(frm) {
			if (!frm.fields_dict.checkin_coordinates || frm.fields_dict.checkin_coordinates.df.read_only) return;
			frm.add_custom_button(__("Pakai Lokasi Saya"), () => use_my_location(frm));
		},
	});

	// dipakai tombol di toolbar dan tombol di bawah peta
	function use_my_location(frm) {
		if (!frm.fields_dict.checkin_coordinates || frm.fields_dict.checkin_coordinates.df.read_only) return;
		if (!navigator.geolocation) {
			frappe.msgprint(__("Browser ini tidak mendukung lokasi."));
			return;
		}
		frappe.show_alert({ message: __("Mengambil lokasi..."), indicator: "blue" });
		navigator.geolocation.getCurrentPosition(
			(pos) => {
				const { latitude, longitude, accuracy } = pos.coords;
				frm.set_value("checkin_coordinates", `${latitude.toFixed(6)}, ${longitude.toFixed(6)}`);
				frappe.show_alert({
					message: __("Lokasi terisi (akurasi ±{0} m). Klik Save untuk menyimpan.", [Math.round(accuracy)]),
					indicator: accuracy > 50 ? "orange" : "green",
				}, 7);
			},
			(err) => frappe.msgprint(__("Lokasi tidak bisa dibaca: {0}. Izinkan akses lokasi di browser lalu coba lagi.", [err.message])),
			{ enableHighAccuracy: true, timeout: 15000, maximumAge: 0 }
		);
	}
})();
