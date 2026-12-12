// AI-F16 / F16-T09 feasibility candidate, not an approved protected baseline.
// Execute from a disposable copy of OpenCode v2.5.0 packages/schema/test/.
// Use only the repository's synthetic fixture, never a user configuration.
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { Schema } from "effect"
import { Config } from "../src/config.js"

const fixturePath = process.argv[2]
assert.ok(fixturePath && process.argv.length === 3, "Expected one synthetic fixture path")
const fixture = JSON.parse(readFileSync(fixturePath, "utf8"))
const id = "ack-reviewer"
const native = {
  description: "Reviews synthetic examples.",
  system: "Report findings without executing tools.",
  mode: "subagent",
  model: "example-provider/example-model",
  steps: 8,
  permissions: [{ action: "*", resource: "*", effect: "deny" }],
}
assert.deepEqual(fixture, { agents: { [id]: native } }, "Unexpected fixture revision")

const decode = Schema.decodeUnknownSync(Config.Info)
const expected = {
  description: native.description,
  system: native.system,
  mode: "subagent",
  model: { providerID: "example-provider", model: "example-model" },
  steps: 8,
  permissions: [{ action: "*", resource: "*", effect: "deny" }],
}
function check(document: unknown, oracle: object) {
  const config = decode(document)
  assert.deepEqual(Object.keys(config.agents ?? {}), [id])
  const agent = config.agents?.[id]
  assert.ok(agent)
  // Normalize the schema class to plain JSON, preserving all decoded fields.
  assert.deepEqual(JSON.parse(JSON.stringify(agent)), oracle)
}

check(fixture, expected)
check({ agents: { [id]: { ...native, model: "example-provider/org/model#low" } } }, {
  ...expected,
  model: { providerID: "example-provider", model: "org/model", variant: "low" },
})
for (const mode of ["primary", "subagent", "all"]) {
  const { model, steps, ...required } = native
  const { model: _model, steps: _steps, ...oracle } = expected
  check({ agents: { [id]: { ...required, mode } } }, { ...oracle, mode })
}

const orderedRules = [
  { action: "*", resource: "*", effect: "deny" },
  { action: "read", resource: "*", effect: "allow" },
  { action: "shell", resource: "*", effect: "ask" },
  { action: "read", resource: "*", effect: "deny" },
]
check({ agents: { [id]: { ...native, permissions: orderedRules, disabled: true, hidden: false, color: "#12Ab34" } } }, {
  ...expected, permissions: orderedRules, disabled: true, hidden: false, color: "#12Ab34",
})
check({ agents: { [id]: { ...native, permissions: [], disabled: false, hidden: true } } }, {
  ...expected, permissions: [], disabled: false, hidden: true,
})
const explicitModel = { providerID: "example-provider", model: "org/model", variant: "low" }
check({ agents: { [id]: { ...native, model: explicitModel } } }, { ...expected, model: explicitModel })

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
  assert.throws(() => decode({ agents: { [id]: { ...native, ...patch } } }), "Invalid " + label + " accepted")
}
// Upstream intentionally drops invalid color rather than rejecting the entire agent.
const invalidColor = { agents: { [id]: { ...native, color: "not-a-color" } } }
check(invalidColor, expected)
assert.notDeepEqual(JSON.parse(JSON.stringify(decode(invalidColor).agents?.[id])), { ...expected, color: "not-a-color" })
console.log("PASS: 8 positive decoded-value cases; 9 malformed-field negative controls; 1 invalid-color non-equivalence control")
// Decoder compatibility only: no CLI discovery, merging, execution, provider or permission enforcement.
