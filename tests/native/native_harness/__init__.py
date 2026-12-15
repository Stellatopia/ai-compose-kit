"""Synthetic native-lane harness for AI-F23 (A1-A3): refuse-only, never degrade.

Exploration branch, additive only. No OpenCode execution was performed on the authoring node:
the harness was formed, not run. It executes as-is only on a node that holds the approved
containment facility and the pinned OpenCode 2.5.0 binary; everywhere else the preconditions
refuse and the pytest entry points skip, naming the unmet precondition.

Two groups of modules. Host-side: ``profile``, ``preconditions``, ``containment``, ``events``,
``driver``, ``lane``. Also executed inside the containment from the pinned image's own Python:
``provider``, ``inside``, ``ambient``, ``generated``, ``refusal``, ``probe_inside`` (the only
files mounted into a container).

Details the sources (specification, test design, architecture note) do not fix are required
inputs, never assumptions: image digest and its Python path, binary digest and recorded version,
exact JSONL event grammar, root config schema and deny-all permission list, native environment
flags, lease directory and its expected entries, the endpoint of a shared/background server, the
session id format, and the synthetic provider's wire shape. Each is recorded in the operator-filled
native profile (``profile.template.json``) and refused when unrecorded.
"""
