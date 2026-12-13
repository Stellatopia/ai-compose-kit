// AI-F16 / F16-T09 pinned OpenCode v2.5.0 decoder harness.
// Execute from a disposable copy of OpenCode v2.5.0 packages/schema/test/.
// Supports:
//   1) Single synthetic fixture feasibility mode: <fixture.json>
//   2) Product-export manifest verification mode: --cases <manifest.json>
// Use only synthetic fixtures or product exports, never a user configuration.
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { Schema } from "effect"
import { Config } from "../src/config.js"

const decode = Schema.decodeUnknownSync(Config.Info)

const baselineId = "ack-reviewer"
const baselineNative = {
  description: "Reviews synthetic examples.",
  system: "Report findings without executing tools.",
  mode: "subagent",
  model: "example-provider/example-model",
  steps: 8,
  permissions: [{ action: "*", resource: "*", effect: "deny" }],
}
const baselineExpected = {
  description: baselineNative.description,
  system: baselineNative.system,
  mode: "subagent",
  model: { providerID: "example-provider", model: "example-model" },
  steps: 8,
  permissions: [{ action: "*", resource: "*", effect: "deny" }],
}

function check(id: string, document: unknown, oracle: object, label = id) {
  const config = decode(document)
  assert.deepEqual(Object.keys(config.agents ?? {}), [id], `Unexpected agent keys for ${label}`)
  const agent = config.agents?.[id]
  assert.ok(agent, `Missing decoded agent for ${label}`)
  // Normalize the schema class to plain JSON, preserving all decoded fields.
  assert.deepEqual(JSON.parse(JSON.stringify(agent)), oracle, `Decoded mismatch for ${label}`)
}

function runNegativeAndNonEquivalenceControls() {
  const invalid = [
    ["mode", { mode: "invalid-mode" }],
    ["system", { system: 123 }],
    ["description", { description: false }],
    ["steps", { steps: 0 }],
    ["model", { model: "missing-provider" }],
    ["disabled", { disabled: "true" }],
    ["hidden", { hidden: 1 }],
    ["permission structure", { permissions: {} }],
    ["permission effect", { permissions: [{ action: "*", resource: "*", effect: "invalid-effect" }] }],
  ] as const
  for (const [label, patch] of invalid) {
    assert.throws(
      () => decode({ agents: { [baselineId]: { ...baselineNative, ...patch } } }),
      "Invalid " + label + " accepted",
    )
  }
  // Upstream intentionally drops invalid color rather than rejecting the entire agent.
  const invalidColor = { agents: { [baselineId]: { ...baselineNative, color: "not-a-color" } } }
  check(baselineId, invalidColor, baselineExpected, "invalid-color-dropped")
  assert.notDeepEqual(
    JSON.parse(JSON.stringify(decode(invalidColor).agents?.[baselineId])),
    { ...baselineExpected, color: "not-a-color" },
  )
}

if (process.argv[2] === "--cases") {
  const manifestPath = process.argv[3]
  assert.ok(manifestPath && process.argv.length === 4, "Expected --cases <manifest.json>")
  const manifest = JSON.parse(readFileSync(manifestPath, "utf8"))
  assert.ok(Array.isArray(manifest.cases) && manifest.cases.length > 0, "Expected non-empty cases list")
  for (const entry of manifest.cases) {
    assert.equal(typeof entry.name, "string")
    assert.equal(typeof entry.id, "string")
    check(entry.id, entry.exported, entry.expected, entry.name)
  }
  runNegativeAndNonEquivalenceControls()
  console.log(
    `PASS: ${manifest.cases.length} product-export decoded-value cases; ` +
      "9 malformed-field negative controls; 1 invalid-color non-equivalence control",
  )
} else {
  const fixturePath = process.argv[2]
  assert.ok(fixturePath && process.argv.length === 3, "Expected one synthetic fixture path")
  const fixture = JSON.parse(readFileSync(fixturePath, "utf8"))
  assert.deepEqual(fixture, { agents: { [baselineId]: baselineNative } }, "Unexpected fixture revision")

  check(baselineId, fixture, baselineExpected)
  check(
    baselineId,
    { agents: { [baselineId]: { ...baselineNative, model: "example-provider/org/model#low" } } },
    { ...baselineExpected, model: { providerID: "example-provider", model: "org/model", variant: "low" } },
  )
  for (const mode of ["primary", "subagent", "all"]) {
    const { model, steps, ...required } = baselineNative
    const { model: _model, steps: _steps, ...oracle } = baselineExpected
    check(baselineId, { agents: { [baselineId]: { ...required, mode } } }, { ...oracle, mode })
  }

  const orderedRules = [
    { action: "*", resource: "*", effect: "deny" },
    { action: "read", resource: "*", effect: "allow" },
    { action: "shell", resource: "*", effect: "ask" },
    { action: "read", resource: "*", effect: "deny" },
  ]
  check(
    baselineId,
    {
      agents: {
        [baselineId]: {
          ...baselineNative,
          permissions: orderedRules,
          disabled: true,
          hidden: false,
          color: "#12Ab34",
        },
      },
    },
    { ...baselineExpected, permissions: orderedRules, disabled: true, hidden: false, color: "#12Ab34" },
  )
  check(
    baselineId,
    { agents: { [baselineId]: { ...baselineNative, permissions: [], disabled: false, hidden: true } } },
    { ...baselineExpected, permissions: [], disabled: false, hidden: true },
  )
  const explicitModel = { providerID: "example-provider", model: "org/model", variant: "low" }
  check(
    baselineId,
    { agents: { [baselineId]: { ...baselineNative, model: explicitModel } } },
    { ...baselineExpected, model: explicitModel },
  )

  runNegativeAndNonEquivalenceControls()
  console.log(
    "PASS: 8 positive decoded-value cases; 9 malformed-field negative controls; " +
      "1 invalid-color non-equivalence control",
  )
}
// Decoder compatibility only: no CLI discovery, merging, execution, provider or permission enforcement.
