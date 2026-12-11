// Refresh the server-rendered status without collapsing services or moving keyboard focus.
const view = document.getElementById("status-view");
const warning = document.getElementById("refresh-error");

async function refreshStatus() {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10000);
  try {
    const response = await fetch("/", { signal: controller.signal });
    if (!response.ok) throw new Error("Status unavailable");
    const page = new DOMParser().parseFromString(await response.text(), "text/html");
    const next = page.getElementById("status-view");
    if (!next) throw new Error("Missing status");

    for (const details of view.querySelectorAll("details[open]")) {
      const match = page.getElementById(details.id);
      if (match) match.open = true;
    }
    const focused = document.activeElement.closest("details")?.id;
    view.replaceChildren(...next.childNodes);
    if (focused) {
      document.getElementById(focused)?.querySelector("summary")?.focus({ preventScroll: true });
    }
    warning.hidden = true;
  } catch {
    warning.hidden = false;
  } finally {
    clearTimeout(timeout);
    setTimeout(refreshStatus, 5000);
  }
}

setTimeout(refreshStatus, 5000);
