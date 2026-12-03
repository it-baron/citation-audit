"""Static, escaped HTML from the same immutable result used by JSON and CI."""

from html import escape
from urllib.parse import urlsplit

from .audit_models import AuditReport, Match, ParagraphResult


def _match_html(match: Match) -> str:
    label = escape(match.citation or match.source_id)
    parsed = urlsplit(match.url)
    link = (
        f'<a href="{escape(match.url, quote=True)}">{label}</a>'
        if parsed.scheme in ("http", "https") and parsed.netloc
        else label
    )
    differences = "".join(
        "<li><strong>"
        + escape(d.operation)
        + "</strong> Input: <code>"
        + escape(d.input)
        + "</code>; source: <code>"
        + escape(d.source)
        + "</code></li>"
        for d in match.differences
    )
    return (
        "<li>"
        + link
        + "<p>"
        + escape(match.verdict)
        + f"; lexical similarity: {match.lexical_similarity:.1%}"
        + "; "
        + escape(match.locator)
        + f'; PDF page: {match.pdf_page or "unavailable"}'
        + "</p><blockquote>"
        + escape(match.exact_quote)
        + "</blockquote>"
        + ("<ul>" + differences + "</ul>" if differences else "")
        + "</li>"
    )


def _paragraph_html(paragraph: ParagraphResult, report: AuditReport) -> str:
    issues = tuple(i for i in report.issues if i.paragraph == paragraph.index)
    details = ""
    for quotation in paragraph.quotations:
        details += (
            "<h3>Quotation: "
            + escape(quotation.verdict)
            + "</h3><blockquote>"
            + escape(quotation.text)
            + "</blockquote><ul>"
            + "".join(
                _match_html(m) for m in quotation.matches + quotation.alternatives
            )
            + "</ul>"
        )
    if paragraph.candidates:
        details += (
            "<h3>Paragraph candidates</h3><ol>"
            + "".join(_match_html(m) for m in paragraph.candidates)
            + "</ol>"
        )
    return (
        f'<section id="p-{paragraph.index}"><h2>Paragraph {paragraph.index}: '
        + escape(paragraph.kind)
        + '</h2><p class="location">'
        + escape(paragraph.part + " / " + paragraph.location)
        + "</p>"
        + '<p class="original">'
        + escape(paragraph.text or "(empty paragraph)")
        + "</p>"
        + "<p>Semantic support: not assessed.</p><ul>"
        + "".join(
            "<li>" + escape(i.severity + ": " + i.code + " - " + i.message) + "</li>"
            for i in issues
        )
        + "</ul>"
        + details
        + "</section>"
    )


def render_report(report: AuditReport) -> str:
    counts = report.counts
    rows = "".join(
        f'<tr><th scope="row"><a href="#p-{p.index}">{p.index}</a></th><td>'
        + escape(p.kind)
        + f"</td><td>{len(p.citations)}</td><td>{len(p.quotations)}</td><td>"
        + (
            f"{max(m.lexical_similarity for m in p.candidates):.1%}"
            if p.candidates
            else "No candidate"
        )
        + "</td><td>"
        + escape(
            ", ".join(sorted({i.code for i in report.issues if i.paragraph == p.index}))
            or "No mechanical finding"
        )
        + "</td></tr>"
        for p in report.paragraphs
    )
    references = "".join(
        '<li value="'
        + str(r.number)
        + '">'
        + escape(r.text)
        + "<p>Resolution: "
        + escape(r.method)
        + "; sources: "
        + escape(", ".join(r.source_ids) or "unresolved")
        + "</p></li>"
        for r in report.references
    )
    document_issues = "".join(
        "<li>"
        + escape(i.severity + ": " + i.code + " - " + i.message)
        + (f" (reference {i.reference})" if i.reference else "")
        + "</li>"
        for i in report.issues
        if not i.paragraph
    )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>" + escape(report.document_name) + " | Citation audit</title><style>"
        "body{font:1rem/1.55 system-ui,sans-serif;color:#17212b;background:#fff;margin:0 auto;padding:1.5rem;max-width:90rem}"
        "a{color:#174ea6}section{border-top:1px solid #bec7d0;margin-block:2rem;padding-block:1rem}"
        "h1,h2,h3{line-height:1.2}.original,blockquote,code{white-space:pre-wrap;overflow-wrap:anywhere}"
        "blockquote{border-inline-start:4px solid #6c7d90;padding-inline-start:1rem;margin-inline:1rem}"
        ".location,small{color:#4a5868;overflow-wrap:anywhere}.table-wrapper{overflow:auto;max-inline-size:100%;max-block-size:70vh}"
        "table{border-collapse:separate;border-spacing:0;min-inline-size:45rem;width:100%}"
        "th,td{text-align:start;vertical-align:top;padding:.65rem;border-bottom:1px solid #bec7d0}"
        "thead{position:sticky;inset-block-start:0;background:#e8eef5;z-index:2}"
        "tbody th{position:sticky;inset-inline-start:0;background:#fff;z-index:1}"
        "li{margin-block:.5rem}code{background:#eef1f5;padding:.1rem .25rem}"
        "@media print{.table-wrapper{max-block-size:none;overflow:visible}thead,tbody th{position:static}}"
        "</style></head><body><header><h1>Citation audit: "
        + escape(report.status)
        + "</h1><p>"
        + escape(report.document_name)
        + "</p><p>"
        + f"{counts.errors} errors; {counts.warnings} warnings; {counts.review} review findings. "
        + f"{counts.paragraphs} paragraphs; {counts.references} references; {counts.direct_quotes} direct quotations."
        + "</p><p>Scores describe lexical similarity. They do not measure truth or semantic support.</p>"
        + '<p class="location">Document SHA256: '
        + escape(report.document_sha256)
        + "<br>Policy SHA256: "
        + escape(report.policy_sha256)
        + "</p></header><main>"
        + "<h2>Document findings</h2><ul>"
        + document_issues
        + "</ul>"
        + '<div class="table-wrapper" tabindex="0" role="region" aria-labelledby="overview-caption">'
        + '<table><caption id="overview-caption">Every document paragraph</caption><thead><tr>'
        + "".join(
            '<th scope="col">' + s + "</th>"
            for s in (
                "Paragraph",
                "Kind",
                "Citations",
                "Quotes",
                "Best lexical score",
                "Findings",
            )
        )
        + "</tr></thead><tbody>"
        + rows
        + "</tbody></table></div>"
        + "".join(_paragraph_html(p, report) for p in report.paragraphs)
        + "<section><h2>Bibliography resolution</h2><ol>"
        + references
        + "</ol></section>"
        + "<section><h2>Coverage and limits</h2><p>"
        + f"{report.coverage.paragraphs_reported} of {report.coverage.paragraphs_read} read paragraphs reported. "
        + escape(", ".join(report.coverage.parts))
        + "</p><ul>"
        + "".join(
            "<li>" + escape(v) + "</li>"
            for v in report.limits + report.coverage.unsupported
        )
        + "</ul></section></main></body></html>"
    )
