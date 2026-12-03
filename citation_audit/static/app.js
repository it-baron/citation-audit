document.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-copy]");
  if (!button) return;
  const payload = document.getElementById(button.dataset.copy);
  const status = document.getElementById("copy-status");
  try {
    const text = payload.dataset.copyEncoding === "base64"
      ? new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(
        Uint8Array.from(atob(payload.value), (character) => character.charCodeAt(0)))
      : payload.value;
    await navigator.clipboard.writeText(text);
    status.textContent = "Copied";
  } catch (error) {
    console.error("Clipboard write failed", error);
    status.textContent = "Could not copy. Select the passage and copy it manually.";
  }
});

for (const event of ["htmx:responseError", "htmx:sendError"]) {
  document.addEventListener(event, (event) => {
    const message = document.getElementById("request-error");
    if (message) {
      message.hidden = false;
      if (event.detail.xhr?.responseText) {
        try {
          const response = JSON.parse(event.detail.xhr.responseText);
          if (typeof response.error === "string") message.textContent = response.error;
        } catch (error) { console.error("Request failed", event.detail.xhr.status, error); }
      }
    }
  });
}
document.addEventListener("htmx:beforeRequest", () => {
  const message = document.getElementById("request-error");
  if (message) message.hidden = true;
});
document.addEventListener("htmx:xhr:progress", (event) => {
  const progress = document.getElementById("upload-progress");
  if (!progress || !event.detail.total) return;
  document.getElementById("upload-progress-container").hidden = false;
  progress.value = event.detail.loaded / event.detail.total * 100;
});
