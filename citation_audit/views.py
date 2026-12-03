"""Pure HTML rendering; all research text is escaped at the boundary."""

from base64 import b64encode
from html import escape
from typing import TypedDict
from urllib.parse import quote, urlencode, urlsplit

from citation_audit.store import Record, SearchResult


def e(value: object) -> str:
    return escape(str(value), quote=True)


def url(path: str, **params: object) -> str:
    kept = {key: value for key, value in params.items() if value not in ("", 0, None)}
    return path + ("?" + urlencode(kept) if kept else "")


def external(value: str, label: str = "Publication") -> str:
    if urlsplit(value).scheme not in ("http", "https"):
        return ""
    return (
        f'<a href="{e(value)}" target="_blank" rel="noopener noreferrer">{e(label)}</a>'
    )


def document_url(identifier: str, **params: object) -> str:
    return url("/documents/" + quote(identifier, safe=""), **params)


def original_link(record: Record) -> str:
    identifier = record.sources[0] if record.sources else record.id
    anchor = f"#page={record.pdf_page}" if record.pdf_page else ""
    return (
        f'<a href="/files/{e(identifier)}{anchor}" target="_blank" rel="noopener">Open original</a>'
        if record.path or record.image_reference
        else ""
    )


def layout(title: str, body: str, active: str, partial: bool = False) -> str:
    main = f'<main id="main">{body}</main>'
    if partial:
        return f"<title>{e(title)} - Research library</title>" + main
    nav = "".join(
        f'<a href="{path}" {"aria-current=page" if active == key else ""}>{label}</a>'
        for key, path, label in (
            ("quotes", "/", "Quotes"),
            ("verify", "/verify-quote", "Verify quote"),
            ("bibliography", "/bibliography", "Bibliography"),
            ("documents", "/documents", "Documents"),
            ("upload", "/upload", "Upload"),
            ("api", "/openapi.json", "API"),
        )
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(title)} - Research library</title>
<meta name="htmx-config" content='{{"historyRestoreAsHxRequest":false,"allowEval":false,"includeIndicatorStyles":false}}'>
<link rel="stylesheet" href="/static/style.css"><script defer src="/static/htmx-2.0.11.min.js"></script>
<script defer src="/static/app.js"></script><script type="module" src="/static/pdf-preview.js"></script></head><body>
<a class="skip" href="#content">Skip to content</a>
<header><a class="brand" href="/">Research library <span>Source quotations</span></a><nav aria-label="Sections">{nav}</nav></header>
{main}<footer>Source text, references and page locators from the research registry.</footer></body></html>"""


def heading(title: str, subtitle: str = "") -> str:
    return f'<div class="intro"><h1 id="content" tabindex="-1">{e(title)}</h1>{f"<p>{e(subtitle)}</p>" if subtitle else ""}</div>'


def search_form(
    action: str,
    query: str,
    documents: tuple[Record, ...] = (),
    source: str = "",
    pdf_page: int = 0,
) -> str:
    filters = ""
    if documents:
        options = '<option value="">All documents</option>' + "".join(
            f'<option value="{e(d.id)}" {"selected" if d.id == source else ""}>{e(d.title[:120])}</option>'
            for d in documents
        )
        filters = f'<div class="field document-filter"><label for="source">Document</label><select id="source" name="source">{options}</select></div>'
    hidden = (
        f'<input type="hidden" name="pdf_page" value="{pdf_page}">' if pdf_page else ""
    )
    return f"""<search><form action="{e(action)}" method="get" hx-get="{e(action)}" hx-target="#main" hx-select="#main" hx-swap="outerHTML" hx-push-url="true" hx-indicator="#loading" hx-sync="this:replace">
<div class="field query-field"><label for="q">Search</label><input id="q" name="q" type="search" value="{e(query)}" maxlength="500" placeholder='For example: verification or "bounded rationality"' autocorrect="off" autocapitalize="none" spellcheck="false" enterkeyhint="search"></div>
{filters}{hidden}<button type="submit">Search</button><span id="loading" class="htmx-indicator">Searching...</span>
</form></search><p id="request-error" role="alert" hidden>Could not load results. Please try again.</p>"""


def pager(path: str, result: SearchResult, **params: object) -> str:
    pages = max(1, (result.total + result.size - 1) // result.size)
    links = []
    for number, label in (
        (result.page - 1, "Previous"),
        (result.page + 1, "Next"),
    ):
        if 1 <= number <= pages:
            target = url(path, **params, page=number)
            links.append(
                f'<a href="{e(target)}" hx-get="{e(target)}" hx-target="#main" hx-select="#main" hx-swap="outerHTML" hx-push-url="true">{label}</a>'
            )
    return (
        f'<nav class="pagination" aria-label="Result pages"><span>Page {result.page} of {pages}</span>{"".join(links)}</nav>'
        if pages > 1
        else ""
    )


def quote_card(record: Record, complete: bool = False) -> str:
    source_id = record.sources[0] if record.sources else ""
    source_name = record.title.split(" - PDF")[0]
    body = record.text if complete else record.text[:1000]
    suffix = "..." if not complete and len(record.text) > 1000 else ""
    detail = "/quotes/" + quote(record.id, safe="")
    link = document_url(source_id, pdf_page=record.pdf_page) if source_id else "#"
    passage = f'<blockquote lang="{e(record.language if record.language != "und" else "en")}">{e(body)}{suffix}</blockquote>'
    if record.image_reference:
        passage = f'<figure><img class="registry-image" src="/files/{e(record.image_reference)}" alt="{e(record.caption or record.title)}" loading="lazy"><figcaption>Figure and searchable description</figcaption></figure><p class="image-description">{e(body)}{suffix}</p>'
    notice = (
        '<p class="extraction-notice">Machine-extracted; verify before quoting.</p>'
        if getattr(record, "verification", "") == "machine_extracted"
        else ""
    )
    return f"""<article class="quote-card" id="{e(record.id)}"><div class="quote-meta"><a href="{e(link)}">{e(source_name)}</a><span>{e(record.locator)}</span></div>
{notice}{passage}
<div class="actions"><a href="{detail}">Quote and source</a>{original_link(record)}</div></article>"""


def search_page(
    query: str, source: str, result: SearchResult, documents: tuple[Record, ...]
) -> str:
    content = heading(
        "Search quotes",
        "Find a passage, verify its page, and read it in context.",
    )
    content += search_form("/", query, documents, source)
    content += f'<div class="result-line" role="status">Found: <strong>{result.total:,}</strong> passages</div>'.replace(
        ",", " "
    )
    content += (
        "".join(quote_card(row) for row in result.records)
        if result.records
        else '<div class="empty">No matches. Try another word or remove the document filter.</div>'
    )
    return content + pager("/", result, q=query, source=source)


def document_card(record: Record) -> str:
    return f'<article class="document-card"><h2><a href="{document_url(record.id)}">{e(record.title)}</a></h2><p>{e(record.citation)}</p><div class="actions"><span>{record.count:,} passages</span>{original_link(record)}{external(record.url)}</div></article>'


def documents_page(query: str, rows: tuple[Record, ...]) -> str:
    return (
        heading(
            "Documents", "Recorded document passages, with navigation by source page."
        )
        + search_form("/documents", query)
        + f'<p class="result-line" role="status">Documents: {len(rows)}</p>'
        + (
            "".join(document_card(row) for row in rows)
            or '<p class="empty">No documents found.</p>'
        )
    )


def bibliography_page(
    query: str, rows: tuple[Record, ...], documents: tuple[Record, ...]
) -> str:
    result = heading(
        "Bibliography", "Publications and the source versions saved in this library."
    ) + search_form("/bibliography", query)
    result += f'<p class="result-line" role="status">Records: {len(rows)}</p>'
    for row in rows:
        docs = tuple(
            d
            for d in documents
            if d.id in row.sources or (row.url and d.url == row.url)
        )
        links = "".join(
            f'<a href="{document_url(d.id)}">Read ({d.count} passages)</a>'
            for d in docs
        )
        result += f'<article class="document-card"><h2>{e(row.title)}</h2><p>{e(row.citation or row.text)}</p><div class="actions">{links}{external(row.url)}</div>{"<p class=muted>Text from this version has not yet been added.</p>" if not docs else ""}</article>'
    return result if rows else result + '<p class="empty">No publications found.</p>'


def document_page(
    record: Record,
    query: str,
    result: SearchResult,
    pages: tuple[int, ...],
    selected_page: int,
) -> str:
    result_html = heading(record.title, record.citation)
    result_html += f'<div class="actions">{original_link(record)}{external(record.url)}<a href="/documents">All documents</a></div>'
    if getattr(record, "verification", "") == "machine_extracted":
        result_html += '<p class="extraction-notice">Machine-extracted text. Verify it against the original before quoting.</p>'
    result_html += search_form(document_url(record.id), query, pdf_page=selected_page)
    if pages:
        options = '<option value="">All pages</option>' + "".join(
            f'<option value="{p}" {"selected" if p == selected_page else ""}>PDF {p}</option>'
            for p in pages
        )
        result_html += f'<form class="page-jump" method="get" action="{document_url(record.id)}"><input type="hidden" name="q" value="{e(query)}"><label for="pdf-page">PDF page</label><select id="pdf-page" name="pdf_page">{options}</select><button type="submit">Go</button></form>'
    result_html += f'<p class="result-line" role="status">Passages: {result.total:,}. PDF numbers refer to physical file pages.</p>'.replace(
        ",", " "
    )
    result_html += (
        "".join(quote_card(row, complete=True) for row in result.records)
        or '<div class="empty">No matches on this page.</div>'
    )
    return result_html + pager(
        document_url(record.id), result, q=query, pdf_page=selected_page
    )


def quote_page(record: Record) -> str:
    source_id = record.sources[0] if record.sources else ""
    content = heading("Figure" if record.image_reference else "Quote", record.locator)
    if getattr(record, "verification", "") == "machine_extracted":
        content += '<p class="extraction-notice">Machine-extracted text. Verify it against the original before quoting.</p>'
    if record.image_reference:
        content += f'<figure><img class="registry-image full-image" src="/files/{e(record.image_reference)}" alt="{e(record.caption or record.title)}"><figcaption>{e(record.caption)}</figcaption></figure><h2>Searchable description</h2><p class="image-description">{e(record.text)}</p>'
    else:
        content += f'<blockquote class="full-quote" lang="{e(record.language if record.language != "und" else "en")}">{e(record.text)}</blockquote>'
    label = "description" if record.image_reference else "quote"
    content += f'<div class="actions"><button type="button" data-copy="quote-text">Copy {label}</button><button type="button" class="secondary" data-copy="quote-reference">Copy with reference</button><span id="copy-status" role="status"></span></div>'
    copy_text = ("Figure description: " if record.image_reference else "") + record.text
    source_text = (
        copy_text
        + "\n\n"
        + (record.citation or record.title)
        + "\n"
        + record.locator
        + "\n"
        + record.url
    )
    content += f'<textarea id="quote-text" hidden>{e(copy_text)}</textarea><textarea id="quote-reference" hidden>{e(source_text)}</textarea>'
    content += f'<section class="source-detail"><h2>Source</h2><p>{e(record.citation or record.title)}</p><div class="actions"><a href="{document_url(source_id, pdf_page=record.pdf_page)}">Read in context</a>{original_link(record)}{external(record.url)}</div><dl><dt>Locator</dt><dd>{e(record.locator)}</dd><dt>Registry record</dt><dd><code>{e(record.id)}</code></dd><dt>Source-version SHA256</dt><dd><code>{e(record.sha256)}</code></dd></dl></section>'
    preview = ""
    if source_id and record.pdf_page:
        preview = f"""<section class="pdf-panel" id="pdf-preview" data-quote-id="{e(record.id)}" aria-labelledby="pdf-heading">
<h2 id="pdf-heading">Source PDF</h2><div class="pdf-toolbar">
<button type="button" class="secondary" data-pdf="previous" aria-label="Previous PDF page" disabled>Previous</button>
<span id="pdf-page-label">PDF page {record.pdf_page}</span>
<button type="button" class="secondary" data-pdf="next" aria-label="Next PDF page" disabled>Next</button>
<button type="button" class="secondary" data-pdf="quote" disabled>Quote page</button>
<label for="pdf-zoom">Zoom</label><select id="pdf-zoom" disabled><option value="fit">Fit width</option><option value="1">100%</option><option value="1.5">150%</option><option value="2">200%</option></select></div>
<p id="pdf-status" class="pdf-status" role="status">Loading the source page...</p>
<div class="pdf-scroll"><div class="pdf-sheet"><canvas id="pdf-canvas" aria-label="Source PDF page"></canvas><div id="pdf-highlights" aria-hidden="true"></div></div></div>
<p class="muted pdf-note">PDF pages count from the first page of the file. The recorded locator may also identify printed pages. {original_link(record)}</p>
</section>"""
    return f'<div class="quote-workspace"><div class="quote-reading">{content}</div>{preview}</div>'


def upload_page() -> str:
    return (
        heading(
            "Add a document", "Save a source and make its extracted text searchable."
        )
        + """
<form class="upload-form source-detail" action="/api/documents" method="post" enctype="multipart/form-data" hx-post="/api/documents" hx-encoding="multipart/form-data" hx-target="#upload-result" hx-swap="innerHTML" hx-disabled-elt="find button" hx-indicator="#upload-status">
<div class="field"><label for="pdf-file">Source file</label><input id="pdf-file" name="file" type="file" accept="application/pdf,.pdf,.docx,.txt,.md" required aria-describedby="file-help"><p id="file-help" class="muted">PDF, Word, text or Markdown; up to 50 MB. The original file is preserved. Extracted passages are not automatically verified quotations.</p></div>
<div class="field"><label for="upload-title">Title (optional)</label><input id="upload-title" name="title" type="text" maxlength="1000"></div>
<div class="field"><label for="upload-authors">Authors (optional)</label><input id="upload-authors" name="authors" type="text" maxlength="1000"></div>
<div class="upload-fields"><div class="field"><label for="upload-year">Year (optional)</label><input id="upload-year" name="year" type="number" min="1000" max="2100" inputmode="numeric"></div><div class="field"><label for="upload-doi">DOI (optional)</label><input id="upload-doi" name="doi" type="text" maxlength="500" placeholder="10.xxxx/xxxxx"></div></div>
<button type="submit">Upload and index</button><span id="upload-status" class="htmx-indicator">Uploading and indexing...</span>
<div id="upload-progress-container" hidden><label for="upload-progress">File upload</label><progress id="upload-progress" max="100" value="0"></progress></div>
</form><div id="upload-result" role="status"></div><p id="request-error" role="alert" hidden>Upload failed. Please check the file and try again.</p>"""
    )


class QuoteDifference(TypedDict):
    operation: str
    input: str
    source: str


class VerificationCandidate(TypedDict):
    quote_id: str
    source_id: str
    exact_quote: str
    passage_text: str
    citation: str
    url: str
    locator: str
    pdf_page: int
    pdf_url: str
    sha256: str
    verification: str
    registry_verified: bool
    match_kind: str
    similarity: float
    diff: list[QuoteDifference]


class VerificationResult(TypedDict):
    verdict: str
    input_text: str
    message: str
    matches: list[VerificationCandidate]
    alternatives: list[VerificationCandidate]
    match_count: int
    source_selection_required: bool
    scope: str


def quote_changes(changes: list[QuoteDifference]) -> str:
    rows = []
    for change in changes:
        if change["operation"] == "equal":
            continue
        before, after = e(change["input"]), e(change["source"])
        if not before and not after:
            continue
        if before and after:
            body = f"Replace <del>{before}</del> with <ins>{after}</ins>"
        elif before:
            body = f"Remove <del>{before}</del>"
        else:
            body = f"Insert <ins>{after}</ins>"
        rows.append(f"<li>{body}</li>")
    return (
        '<details class="quote-differences"><summary>Changes to your wording</summary>'
        + "<ul>"
        + "".join(rows)
        + "</ul></details>"
        if rows
        else ""
    )


def verification_candidate(
    candidate: VerificationCandidate, index: int, alternative: bool
) -> str:
    copy_id = f"verified-text-{index}"
    quote_url = "/quotes/" + quote(candidate["quote_id"], safe="")
    source_url = document_url(candidate["source_id"], pdf_page=candidate["pdf_page"])
    citation = candidate["citation"]
    copy_reference = "\n\n".join(
        item
        for item in (
            candidate["exact_quote"],
            citation,
            candidate["locator"],
            candidate["url"],
        )
        if item
    )
    encoded_quote = b64encode(candidate["exact_quote"].encode("utf-8")).decode("ascii")
    encoded_reference = b64encode(copy_reference.encode("utf-8")).decode("ascii")
    match_labels = {
        "exact_match": "Exact characters",
        "formatting_match": "Formatting differs",
    }
    match_label = (
        "Suggested replacement"
        if alternative
        else match_labels.get(candidate["match_kind"], "Source wording")
    )
    score = (
        f'<p class="muted">Lexical similarity: {candidate["similarity"]:.0%}. This is a text-comparison score.</p>'
        if alternative
        else ""
    )
    provenance = ""
    if candidate["verification"] == "machine_extracted":
        provenance = '<p class="extraction-notice">Machine-extracted text. Check the original before quoting.</p>'
    elif not candidate["registry_verified"]:
        provenance = '<p class="extraction-notice">Transcription has not been verified. Check the original before quoting.</p>'
    context = (
        '<details class="quote-context"><summary>Surrounding passage</summary>'
        f"<blockquote>{e(candidate['passage_text'])}</blockquote></details>"
        if candidate["passage_text"] != candidate["exact_quote"]
        else ""
    )
    return f"""<article class="quote-card verification-candidate">
<div class="quote-meta"><h3>{index}. {e(match_label)}</h3><span>{e(candidate["locator"])}</span></div>
{provenance}<blockquote class="replacement-text">{e(candidate["exact_quote"])}</blockquote>
<div class="actions"><button type="button" data-copy="{copy_id}" aria-label="Copy exact text, result {index}">Copy exact text</button><button type="button" class="secondary" data-copy="{copy_id}-reference" aria-label="Copy with reference, result {index}">Copy with reference</button><a href="{quote_url}" aria-label="View quote and PDF, result {index}">View quote and PDF</a></div>
<input id="{copy_id}" type="hidden" data-copy-encoding="base64" value="{encoded_quote}"><input id="{copy_id}-reference" type="hidden" data-copy-encoding="base64" value="{encoded_reference}">
<p class="verification-citation">{e(citation)}</p><div class="actions"><a href="{e(source_url)}">Read in context</a>{external(candidate["url"])}</div>
{score}{quote_changes(candidate["diff"])}{context}</article>"""


def verify_quote(
    documents: tuple[Record, ...],
    result: VerificationResult | None = None,
    text: str = "",
    source: str = "",
    limit: int = 5,
) -> str:
    options = '<option value="">All documents</option>' + "".join(
        f'<option value="{e(d.id)}" {"selected" if d.id == source else ""}>{e(d.title[:120])}</option>'
        for d in documents
    )
    content = heading(
        "Verify a quote",
        "Compare your wording with source passages and find a literal replacement.",
    )
    content += f"""<search><form class="verify-form source-detail" action="/verify-quote" method="get" hx-get="/verify-quote" hx-target="#main" hx-select="#main" hx-swap="outerHTML" hx-push-url="true" hx-indicator="#loading" hx-sync="this:replace">
<div class="field"><label for="quote-input">Quote to check (required)</label><p class="muted" id="quote-help">Paste up to 5,000 characters. Select a document when you know the source.</p><textarea id="quote-input" name="text" rows="5" maxlength="5000" required aria-describedby="quote-help" autocorrect="off" autocapitalize="none" spellcheck="false">{e(text)}</textarea></div>
<div class="verify-filters"><div class="field"><label for="source">Source</label><select id="source" name="source">{options}</select></div><div class="field"><label for="quote-limit">Results</label><input id="quote-limit" name="limit" type="number" min="1" max="10" value="{limit}"></div></div>
<div class="actions"><button type="submit">Check quote</button><span id="loading" class="htmx-indicator">Comparing source text...</span></div>
</form></search><p id="request-error" role="alert" hidden>Could not check the quote. Please try again.</p>"""
    if result is None:
        return content
    labels = {
        "exact_match": ("Exact match", "exact"),
        "formatting_match": ("Formatting differs", "formatting"),
        "no_exact_match": ("No exact match", "different"),
        "not_found": ("No matching passage found", "missing"),
    }
    label, status_class = labels[result["verdict"]]
    content += f'<section class="verification-verdict verdict-{status_class}" data-verdict="{e(result["verdict"])}"><h2>{label}</h2><p role="status">{e(result["message"])}</p></section>'
    if result["source_selection_required"]:
        content += '<p class="extraction-notice">This wording appears in more than one source. Select the intended source before citing it.</p>'
    content += '<p class="copy-feedback" id="copy-status" role="status"></p>'
    if result["matches"]:
        content += f"<h2>Source wording ({result['match_count']} matches)</h2>"
        content += "".join(
            verification_candidate(row, number, False)
            for number, row in enumerate(result["matches"], 1)
        )
    if result["alternatives"]:
        content += '<h2>Closest source passages</h2><p class="muted">These are replacement candidates. Compare the wording and context before choosing one.</p>'
        start = len(result["matches"]) + 1
        content += "".join(
            verification_candidate(row, number, True)
            for number, row in enumerate(result["alternatives"], start)
        )
    return content + f'<p class="verification-scope muted">{e(result["scope"])}</p>'
