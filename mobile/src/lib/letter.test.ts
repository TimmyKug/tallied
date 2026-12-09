import assert from "node:assert/strict";
import { test } from "node:test";
import { cancellationLetter } from "./letter.ts";

const today = new Date("2026-12-08T12:00:00");

test("German letter names the end date, references and mandate", () => {
  const { subject, body } = cancellationLetter({
    lang: "de", provider: "Streamflix GmbH", name: "Alex Muster", address: "Hauptstr. 1\n12345 Musterstadt",
    customerNumber: "K-42", mandateId: "M-7", contractEnd: "2027-03-31", today,
  });
  assert.equal(subject, "Kündigung – Kundennummer K-42");
  assert.match(body, /^Alex Muster\nHauptstr\. 1\n12345 Musterstadt\n\nStreamflix GmbH/);
  assert.match(body, /fristgerecht zum 31\. März 2027, hilfsweise zum nächstmöglichen Zeitpunkt/);
  assert.match(body, /Mandatsreferenz: M-7/);
  assert.match(body, /8\. Dezember 2026/);
});

test("without an end date or references", () => {
  const { subject, body } = cancellationLetter({ lang: "en", provider: "Gym", name: "Alex", today });
  assert.equal(subject, "Cancellation");
  assert.match(body, /at the earliest possible date/);
  assert.doesNotMatch(body, /Customer number|Mandate reference/);
});
