function updateFields(form) {
  const fields = form.elements;
  const type = fields.type.value;
  for (const label of form.querySelectorAll("[data-types]")) {
    label.hidden = !label.dataset.types.split(" ").includes(type);
    label.querySelector("input, select").disabled = label.hidden;
  }

  if (fields.target) {
    const http = type === "http";
    const target = fields.target;
    target.labels[0].querySelector("span").textContent = http ? "URL" : "Hostname or IP";
    target.type = http ? "url" : "text";
    target.placeholder = http ? "https://example.com" : "example.com";
    target.pattern = http ? "[Hh][Tt][Tt][Pp][Ss]?://.+" : "(?!-).+";
    target.title = http ? "Enter an HTTP or HTTPS URL" : "Enter a hostname or IP address";
    target.required = true;
    fields.token.required = true;
    fields.port.min = 1;
    if (fields.port.value === "0") fields.port.value = "";
  } else {
    for (const name of ["url", "smtp_host", "sender", "recipient"]) {
      fields[name].required = true;
    }
  }
}

async function saveSettings(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = form.querySelector('[type="submit"]');
  const error = form.querySelector('[role="alert"]');
  submit.disabled = true;
  error.hidden = true;
  try {
    const response = await fetch(form.getAttribute("action"), { method: "POST", body: new FormData(form) });
    if (response.redirected) {
      location.replace(response.url);
      return;
    }
    const result = await response.json();
    error.textContent = result.detail || "Could not save your changes.";
  } catch {
    error.textContent = "Could not confirm the save. Reload to check your changes.";
  }
  const options = form.querySelector(".advanced");
  if (options) options.open = true;
  error.hidden = false;
  error.scrollIntoView({ block: "nearest" });
  submit.disabled = false;
}

for (const dialog of document.querySelectorAll(".editor")) {
  const form = dialog.querySelector("form");
  const fields = form.elements;
  const editing = Boolean(fields.original_id.value);
  const error = form.querySelector('[role="alert"]');
  const add = document.querySelector(`[data-add][href$="#${dialog.id}"]`);

  const options = form.querySelector(".advanced");
  function showEditor() {
    if (options) options.open = false;
    updateFields(form);
    dialog.showModal();
  }
  form.addEventListener("invalid", event => {
    if (options?.contains(event.target)) options.open = true;
  }, true);
  fields.type.addEventListener("change", () => updateFields(form));
  form.addEventListener("submit", saveSettings);
  for (const cancel of dialog.querySelectorAll("[data-cancel]")) {
    cancel.addEventListener("click", event => {
      event.preventDefault();
      dialog.close();
    });
  }

  // Existing IDs are immutable. Suggest an editable ID only for new items.
  if (!editing) {
    let customId = false;
    fields.id.addEventListener("input", () => { customId = true; });
    fields.name.addEventListener("input", () => {
      if (!customId) {
        fields.id.value = fields.name.value.toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^-|-$/g, "");
      }
    });
    add.addEventListener("click", event => {
      event.preventDefault();
      customId = false;
      form.reset();
      error.hidden = true;
      showEditor();
    });
  }

  // Edit links load just the selected record from the authenticated dashboard.
  if (editing || location.hash === "#" + dialog.id) {
    history.replaceState(null, "", location.pathname + location.search);
    showEditor();
    if (editing) dialog.addEventListener("close", () => location.replace("/dashboard"));
  }
}

const confirmation = document.getElementById("delete-confirmation");
for (const form of document.querySelectorAll(".actions")) {
  form.addEventListener("submit", event => {
    event.preventDefault();
    confirmation.querySelector("strong").textContent = form.dataset.name;
    confirmation.returnValue = "";
    confirmation.addEventListener("close", () => {
      if (confirmation.returnValue === "delete") {
        // Native form submission without opening a second confirmation.
        form.submit();
      }
    }, { once: true });
    confirmation.showModal();
  });
}

for (const dialog of document.querySelectorAll("dialog")) {
  dialog.addEventListener("click", event => {
    if (event.target === dialog) dialog.close();
  });
}
