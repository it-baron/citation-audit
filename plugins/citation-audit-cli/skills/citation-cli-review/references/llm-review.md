# Source-grounded claim review

Default: evaluate an assertive manuscript claim against the actual source context, and retain an inspectable evidence trail. Use literal matching to locate evidence; use the surrounding document to judge its meaning and limits.

## Procedure

1. Identify the exact manuscript assertion and classify it as an empirical result, theoretical claim, analogy, literature-gap claim, or proposed research question/hypothesis.
2. Resolve the cited source and version. Inspect the document audit's literal-match findings, then run the CLI `context` command for the chosen quote ID as described in the parent skill. Read the selected passage and its preceding/following passages. Preserve quote IDs, source IDs, hashes, pages and locators.
3. If this window does not establish the study design, relevant population/task, result or qualifying language, read those sections from the user's authorized source file. Read enough source content to resolve the question; absence from the window is not absence from the document. Report inaccessible source content as missing evidence.
4. Compare the assertion's scope with the evidence. Distinguish observation from self-report, association from causation, recommendation from demonstrated effect, conceptual argument from empirical finding, and primary evidence from another author's quotation.
5. Return the verdict below with literal source excerpts and a concise explanation of what is supported and what remains unsupported. Record graph relationships as proposed until this contextual assessment is performed. A graph review note records an assessment; a structural validator cannot prove that assessment correct.

When source identity, source bytes or relevant context are missing, ambiguous or inconsistent, use `insufficient_evidence` and describe what to retrieve. When the input is a proposed question/hypothesis, report it as untested and assess its stated motivation separately; do not turn it into an established result. A literature-gap claim requires a documented search scope, not one absent match.

## Review record

Use this JSON structure for an assertive claim. Preserve source text literally, including caveats relevant to the assertion. Missing context stays null or is listed under `missing_context`.

```json
{
  "claim_id": "claim-example",
  "claim_text": "The exact assertion being assessed.",
  "claim_kind": "empirical_result",
  "verdict": "insufficient_evidence",
  "evidence": [
    {
      "quote_id": "indexed-quote-id",
      "source_id": "indexed-source-id",
      "source_sha256": "sha256-from-context-response",
      "exact_quote": "Literal source text copied from the verified context.",
      "pdf_page": 1,
      "locator": "Source locator copied from the context.",
      "attribution": "primary"
    }
  ],
  "study_context": {
    "method": null,
    "participants_or_unit": null,
    "task_or_setting": null
  },
  "supported_scope": "What the retrieved evidence actually permits.",
  "limitations": ["A limitation visible in the source."],
  "missing_context": ["The relevant method or results section."],
  "rationale": "Concise explanation tied to the cited evidence.",
  "suggested_revision": null
}
```

The four claim verdicts are `supported`, `partially_supported`, `contradicted`, and `insufficient_evidence`. Use `contradicted` only when the evidence conflicts with the assertion. A failure to demonstrate an effect does not establish the opposite effect. Similarity percentages are retrieval aids and never enter the verdict as scientific confidence.

## Synthetic interpretation examples

- Source: "Participants reported greater confidence; the interviews do not establish an accuracy improvement." Claim: "The system improved accuracy." Verdict: `insufficient_evidence`; the claim exceeds a self-reported confidence result.
- Source: "Accuracy improved for short tasks and decreased for long tasks." Claim: "Accuracy improved for all tasks." Verdict: `contradicted` for the stated universal scope; a revision can restrict the claim to the observed short-task setting.
- Source: "This framework proposes that shared checks could improve coordination; it has not been tested." Claim: "The framework proposes a coordination mechanism." Verdict: `supported` as a theoretical proposal, not as evidence of an observed improvement.

These are invented examples. Actual reviews must use source passages returned by the library, not these texts or model recollection.
