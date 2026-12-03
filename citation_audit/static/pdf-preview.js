import { getDocument, GlobalWorkerOptions, TextLayer } from "/static/pdf.min.mjs";
import { bboxRectangle, matchTextItems } from "/static/pdf-highlight.mjs";

GlobalWorkerOptions.workerSrc = "/static/pdf.worker.min.mjs";
let activePreview;

async function openPreview(panel) {
  const status = panel.querySelector("#pdf-status");
  const canvas = panel.querySelector("canvas");
  const sheet = panel.querySelector(".pdf-sheet");
  const scroll = panel.querySelector(".pdf-scroll");
  const highlights = panel.querySelector("#pdf-highlights");
  const zoom = panel.querySelector("#pdf-zoom");
  const previous = panel.querySelector('[data-pdf="previous"]');
  const next = panel.querySelector('[data-pdf="next"]');
  const quoteButton = panel.querySelector('[data-pdf="quote"]');
  let pdf, quote, pageNumber, renderTask, textLayer, loadingTask, resizeTimer;
  let request = 0;
  let lastWidth = 0;
  const abort = new AbortController();
  const observer = new ResizeObserver(() => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { if (pdf && zoom.value === "fit" && scroll.clientWidth !== lastWidth) renderPage(); }, 180);
  });
  activePreview = {
    panel,
    close() {
      abort.abort();
      observer.disconnect();
      clearTimeout(resizeTimer);
      renderTask?.cancel();
      textLayer?.cancel();
      loadingTask?.destroy().catch((error) => console.error("PDF cleanup failed", error));
    },
  };

  function showRectangle(rectangle) {
    if (!rectangle || !rectangle.every(Number.isFinite)) return;
    const [x0, y0, x1, y1] = rectangle;
    const mark = document.createElement("span");
    mark.className = "pdf-highlight";
    mark.style.left = `${Math.min(x0, x1)}px`;
    mark.style.top = `${Math.min(y0, y1)}px`;
    mark.style.width = `${Math.abs(x1 - x0)}px`;
    mark.style.height = `${Math.abs(y1 - y0)}px`;
    highlights.append(mark);
  }

  async function renderPage() {
    const currentRequest = ++request;
    try {
      if (renderTask) {
        renderTask.cancel();
        try { await renderTask.promise; }
        catch (error) { if (error.name !== "RenderingCancelledException") throw error; }
      }
      if (abort.signal.aborted) return;
      status.textContent = "Loading the source page...";
      highlights.replaceChildren();
      panel.querySelector(".textLayer")?.remove();
      textLayer?.cancel();
      const page = await pdf.getPage(pageNumber);
      if (currentRequest !== request || abort.signal.aborted) return;
      lastWidth = scroll.clientWidth;
      const normal = page.getViewport({ scale: 1 });
      const fit = Math.max(0.25, (scroll.clientWidth - 24) / normal.width);
      const viewport = page.getViewport({ scale: zoom.value === "fit" ? fit : Number(zoom.value) });
      const pixelRatio = window.devicePixelRatio || 1;
      canvas.width = Math.floor(viewport.width * pixelRatio);
      canvas.height = Math.floor(viewport.height * pixelRatio);
      canvas.style.width = `${viewport.width}px`;
      canvas.style.height = `${viewport.height}px`;
      sheet.style.width = `${viewport.width}px`;
      sheet.style.height = `${viewport.height}px`;
      canvas.setAttribute("aria-label", `Source PDF page ${pageNumber} of ${pdf.numPages}`);
      panel.querySelector("#pdf-page-label").textContent = `PDF page ${pageNumber} of ${pdf.numPages}`;
      previous.disabled = pageNumber <= 1;
      next.disabled = pageNumber >= pdf.numPages;
      quoteButton.disabled = pageNumber === quote.pdf_page;
      zoom.disabled = false;
      renderTask = page.render({ canvasContext: canvas.getContext("2d"), viewport,
        transform: pixelRatio !== 1 ? [pixelRatio, 0, 0, pixelRatio, 0, 0] : undefined });
      await renderTask.promise;
      if (currentRequest !== request || abort.signal.aborted) return;
      if (pageNumber !== quote.pdf_page) {
        status.textContent = `The selected passage is on PDF page ${quote.pdf_page}.`;
        return;
      }
      const rectangle = bboxRectangle(quote.bbox, viewport, page.view, {
        width: quote.bbox_page_width, height: quote.bbox_page_height,
      });
      if (rectangle) {
        showRectangle(rectangle);
        status.textContent = "Highlighted using the recorded source coordinates.";
      } else {
        const text = await page.getTextContent();
        if (currentRequest !== request || abort.signal.aborted) return;
        const layerElement = document.createElement("div");
        layerElement.className = "textLayer";
        layerElement.setAttribute("aria-hidden", "true");
        layerElement.style.setProperty("--total-scale-factor", viewport.scale);
        sheet.append(layerElement);
        textLayer = new TextLayer({ textContentSource: text, container: layerElement, viewport });
        await textLayer.render();
        if (currentRequest !== request || abort.signal.aborted) return;
        const matches = matchTextItems(textLayer.textContentItemsStr.map((str) => ({ str })), quote.text);
        const bounds = sheet.getBoundingClientRect();
        for (const match of matches) {
          const node = textLayer.textDivs[match.index]?.firstChild;
          if (!node || node.nodeType !== Node.TEXT_NODE) continue;
          const range = document.createRange();
          range.setStart(node, match.start);
          range.setEnd(node, match.end);
          for (const rectangle of range.getClientRects()) {
            showRectangle([rectangle.left - bounds.left, rectangle.top - bounds.top,
              rectangle.right - bounds.left, rectangle.bottom - bounds.top]);
          }
        }
        status.textContent = highlights.childElementCount
          ? "Text matched in full (spacing and ligatures normalized)."
          : "No unique full-text match on this page. No text has been highlighted; compare the source with the recorded passage.";
      }
    } catch (error) {
      if (error.name === "RenderingCancelledException" || abort.signal.aborted) return;
      console.error("PDF page rendering failed", error);
      status.textContent = "Could not display this page. Use Open original to inspect the file.";
    }
  }

  previous.addEventListener("click", () => { if (pageNumber > 1) { pageNumber--; renderPage(); } });
  next.addEventListener("click", () => { if (pageNumber < pdf.numPages) { pageNumber++; renderPage(); } });
  quoteButton.addEventListener("click", () => { pageNumber = quote.pdf_page; renderPage(); });
  zoom.addEventListener("change", renderPage);
  try {
    const response = await fetch(`/api/quotes/${encodeURIComponent(panel.dataset.quoteId)}`, { signal: abort.signal });
    if (!response.ok) throw new Error(`Quote metadata HTTP ${response.status}`);
    quote = await response.json();
    if (!quote.pdf_url || !quote.pdf_page) throw new Error("No PDF source page recorded");
    loadingTask = getDocument({ url: quote.pdf_url, isEvalSupported: false,
      cMapUrl: "/static/pdfjs/cmaps/", cMapPacked: true,
      standardFontDataUrl: "/static/pdfjs/standard_fonts/", wasmUrl: "/static/pdfjs/wasm/" });
    pdf = await loadingTask.promise;
    pageNumber = quote.pdf_page;
    if (pageNumber < 1 || pageNumber > pdf.numPages) throw new Error("Recorded page is outside this PDF");
    observer.observe(scroll);
    await renderPage();
  } catch (error) {
    if (abort.signal.aborted) return;
    console.error("PDF preview failed", error);
    status.textContent = "PDF preview is unavailable. Use Open original to inspect the source.";
  }
}

function initializePreview() {
  const panel = document.getElementById("pdf-preview");
  if (activePreview?.panel === panel) return;
  activePreview?.close();
  activePreview = undefined;
  if (panel) openPreview(panel);
}

initializePreview();
document.addEventListener("htmx:afterSettle", initializePreview);
document.addEventListener("htmx:historyRestore", initializePreview);
