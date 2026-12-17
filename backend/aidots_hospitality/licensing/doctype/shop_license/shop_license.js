frappe.ui.form.on("Shop License", {
  refresh(frm) {
    if (frm.is_new()) return;
    show_status(frm);
    show_users(frm);

    frm.add_custom_button(__("View devices"), () => {
      frappe.set_route("List", "Shop Device", { shop_license: frm.doc.name });
    });

    if (frm.doc.activation_key) {
      frm.add_custom_button(__("Copy activation key"), () => {
        frappe.utils.copy_to_clipboard(frm.doc.activation_key);
      });
    }
  },
});

function show_status(frm) {
  const d = frm.doc;
  let label = d.status || "";
  let color = "blue";

  if (d.status === "suspended") {
    label = "Suspended";
    color = "red";
  } else if (d.expiry_date) {
    const today = frappe.datetime.get_today();
    const days = frappe.datetime.get_day_diff(d.expiry_date, today);
    if (days < 0) {
      const past = -days;
      if (past <= (d.grace_days || 0)) {
        label = `In grace (${past}d past expiry)`;
        color = "orange";
      } else {
        label = `Expired (${past}d past)`;
        color = "red";
      }
    } else if (days <= 15) {
      label = `Renew soon (${days}d left)`;
      color = "orange";
    } else {
      label = `Active (${days}d left)`;
      color = "green";
    }
  }

  frm.dashboard.add_indicator(__("Licence: {0}", [label]), color);
}

function show_users(frm) {
  if (!frm.doc.owner_email) return;
  frappe.db
    .get_list("User", {
      filters: { email: frm.doc.owner_email },
      fields: ["name", "full_name", "enabled", "last_active"],
      limit: 20,
    })
    .then((rows) => {
      if (!rows || !rows.length) return;
      let body = "";
      rows.forEach((u) => {
        body +=
          "<tr>" +
          "<td>" + frappe.utils.escape_html(u.name) + "</td>" +
          "<td>" + frappe.utils.escape_html(u.full_name || "") + "</td>" +
          "<td>" + (u.enabled ? "Yes" : "No") + "</td>" +
          "<td>" + (u.last_active || "") + "</td>" +
          "</tr>";
      });
      const html =
        '<table class="table table-bordered" style="margin:0">' +
        "<thead><tr><th>Login</th><th>Name</th><th>Enabled</th><th>Last active</th></tr></thead>" +
        "<tbody>" + body + "</tbody></table>";
      frm.dashboard.add_section(html, __("Shop login (by owner email)"));
    });
}
