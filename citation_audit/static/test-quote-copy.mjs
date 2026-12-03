// REQ-001: Clipboard input is byte-faithful to the returned UTF-8 source string.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";
import test from "node:test";

const source = await readFile(new URL("./app.js", import.meta.url), "utf8");
function fixture(writeText = async () => {}) {
  const handlers = new Map();
  const status = { textContent: "" };
  const errors = [];
  const document = {
    addEventListener: (name, callback) => handlers.set(name, callback),
    getElementById: (id) => id === "copy-status" ? status : document.payload,
  };
  const context = vm.createContext({ document, navigator: { clipboard: { writeText } },
    TextDecoder, Uint8Array, atob, console: { error: (...args) => errors.push(args) } });
  vm.runInContext(source, context, { filename: new URL("./app.js", import.meta.url).pathname });
  return { context, document, handlers, status, errors };
}

// REQ-001: New replacements retain leading LF, CRLF, standalone CR and Unicode.
test("copy preserves exact encoded source text", async () => {
  const expected = "\n\r\nLiteral <>&\"'\rnext\n" + String.fromCodePoint(0x1f680);
  let copied;
  const f = fixture(async (value) => { copied = value; });
  f.document.payload = { value: Buffer.from(expected).toString("base64"), dataset: { copyEncoding: "base64" } };
  await f.handlers.get("click")({ target: { closest: () => ({ dataset: { copy: "verified-text-1" } }) } });
  assert.equal(copied, expected);
  assert.equal(f.status.textContent, "Copied");
  assert.equal(f.errors.length, 0);
});

// REQ-001: Existing quote controls keep their plain-text payload.
test("legacy copy payload stays unchanged", async () => {
  let copied;
  const f = fixture(async (value) => { copied = value; });
  f.document.payload = { value: "Existing quote", dataset: {} };
  await f.handlers.get("click")({ target: { closest: () => ({ dataset: { copy: "quote-text" } }) } });
  assert.equal(copied, "Existing quote");
});

// REQ-001: Unrelated clicks produce no clipboard write.
test("unrelated clicks do not copy", async () => {
  let count = 0;
  const f = fixture(async () => { count += 1; });
  await f.handlers.get("click")({ target: { closest: () => null } });
  assert.equal(count, 0);
});

// REQ-001: Invalid payload and denied clipboard permission produce visible errors.
test("copy failures are reported without a false success", async () => {
  for (const invalidPayload of [true, false]) {
    const f = fixture(async () => { throw new Error("clipboard denied"); });
    f.document.payload = { value: invalidPayload ? "%%%" : "plain text", dataset: { copyEncoding: invalidPayload ? "base64" : "" } };
    await f.handlers.get("click")({ target: { closest: () => ({ dataset: { copy: "quote-text" } }) } });
    assert.match(f.status.textContent, /Could not copy/);
    assert.equal(f.errors.length, 1);
  }
});

// REQ-001: A leading Unicode BOM is source text, not a removable decoder marker.
test("copy preserves a leading Unicode BOM and empty text", async () => {
  for (const expected of [String.fromCodePoint(0xfeff) + "Source text", ""]) {
    let copied;
    const f = fixture(async (value) => { copied = value; });
    f.document.payload = { value: Buffer.from(expected).toString("base64"), dataset: { copyEncoding: "base64" } };
    await f.handlers.get("click")({ target: { closest: () => ({ dataset: { copy: "verified-text-1" } }) } });
    assert.equal(copied, expected);
  }
});

// REQ-001: Corrupt encodings must never be copied as replacement characters.
test("corrupt base64 and invalid UTF-8 cannot reach the clipboard", async () => {
  for (const value of ["%%%", Buffer.from([255]).toString("base64")]) {
    let writes = 0;
    const f = fixture(async () => { writes += 1; });
    f.document.payload = { value, dataset: { copyEncoding: "base64" } };
    await f.handlers.get("click")({ target: { closest: () => ({ dataset: { copy: "verified-text-1" } }) } });
    assert.equal(writes, 0);
    assert.match(f.status.textContent, /Could not copy/);
    assert.equal(f.errors.length, 1);
  }
});
