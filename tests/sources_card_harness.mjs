// The reading rules of the sources card, run against the script the card ships.
// Run by test_sources_card.py, which names the page in SOURCES_CARD_HTML.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { runInThisContext } from "node:vm";

const html = readFileSync(process.env.SOURCES_CARD_HTML, "utf8");
const script = html.match(/<script id="reader">([\s\S]*?)<\/script>/)[1];
const { citations } = runInThisContext(`(() => { ${script}; return SourcesReader; })()`);

const LABEL = { source: "DailyMed", section: "Indications", sourceId: "label-2",
  citation: "<b>Prescribing information</b>", url: "https://example.org/label#indications" };
const run = (...cited) => ({ structuredContent: { runId: "x",
  verdicts: cited.map((citation) => ({ explanation: "See https://example.org/uncited", citation })) } });

test("each attached citation is listed in the API's order, a repeated one included", () => {
  const other = { ...LABEL, sourceId: "label-1" };
  const listed = citations(run(LABEL, null, other, LABEL));
  assert.deepEqual(listed.map((row) => row.details), ["label-2", "label-1", "label-2"].map(
    (id) => `DailyMed · Indications · id ${id}`));
  assert.deepEqual(listed[0], { title: LABEL.citation, url: LABEL.url,
    details: "DailyMed · Indications · id label-2" });
  assert.ok(!JSON.stringify(listed).includes("uncited"));
});

test("a citation with a missing part is not shown as a source", () => {
  for (const part of ["source", "section", "sourceId", "url"]) {
    for (const value of [null, undefined, "", " "]) {
      assert.deepEqual(citations(run({ ...LABEL, [part]: value })), [], `${part}: ${value}`);
    }
  }
  assert.equal(citations(run({ ...LABEL, citation: null }))[0].title, "DailyMed");
});

test("only an https address becomes a link", () => {
  for (const url of ["http://example.org/a", "javascript:alert(1)", "data:text/html,x",
    "//example.org/a", "https://", " https://example.org/a"]) {
    assert.equal(citations(run({ ...LABEL, url }))[0].url, null, url);
  }
});

test("an error, an uncited run or an unknown shape lists nothing", () => {
  for (const result of [undefined, {}, { structuredContent: null }, { structuredContent: { verdicts: {} } },
    { structuredContent: { verdicts: [null, 1, {}] } }, run(null), { ...run(LABEL), isError: true }]) {
    assert.deepEqual(citations(result), []);
  }
});
