# ATP real Skill execution transport

This is a **new Codex JSONL adapter**, not a claim that skill-up passed the PRD
spike. It never invokes the old `.tools/skill-up` v0.14 or a host agent. Only an
explicit single-user-turn task with a real agent/tool loop is supported. Natural
selection and user multi-turn are unsupported and are rejected at preflight.

The shipped profile is disabled and uncertified. This checkout's Docker daemon
was unavailable during implementation. Offline process/contract tests do not
certify a model, image, gateway, or enterprise runtime.

## Provisioning

1. Prepare an approved Linux image containing Python 3, Node.js and npm. Pin its
   digest and dependencies, then build this Dockerfile with
   `--build-arg BASE_IMAGE=registry/approved-python-node@sha256:...` and
   `--build-arg CODEX_VERSION=0.163.0`. Record the resulting image ID/digest.
   The worker does not pull images, install agents, or inherit a developer login.
2. Provide an approved **model gateway container**. The worker creates a fresh
   `--internal` Docker network for each unit, attaches only the evaluated
   container and this gateway, then disconnects/removes the network. The gateway
   must enforce the intended destination, method, credential, request and budget
   policy; it must not act as an arbitrary outbound proxy or IP router.
3. Configure `app/config/skill_evaluation_runtimes.json` through server change
   control (or `SKILL_EVALUATION_RUNTIMES_FILE`): pinned image, exact agent version,
   model identity, gateway container/alias, credential **environment reference**,
   limits and `enabled`. Set the referenced key only in the worker environment.
   The public runtime endpoint excludes environment mappings and commands.
4. Use development plans to perform real acceptance runs. No model credentials
   or paid runs are provided by this repository. An independent reviewer signs
   the server-controlled certification manifest accepted by
   `verify_runtime_certification`; point `certificationFile` to it. Missing,
   expired, corrupt or different-runtime evidence blocks release plans.

Each container has a read-only root, non-root UID, dropped capabilities,
`no-new-privileges`, PID/memory/CPU/time bounds, a fresh workspace volume and an
isolated temporary Home. No Docker socket, host Home, result store, assertions,
expected answer or verifier is mounted into the agent. Model credentials use
explicit ephemeral container environment variables; the deployment must supply
short-lived scoped credentials and revoke them on cancellation.
Credentials shorter than eight characters are rejected before execution. Known
literal and JSON-escaped credential text is redacted from logs, and artifacts
containing known literal credentials are rejected. These checks do not claim to
detect deliberately encoded, split or transformed secret exfiltration. The
gateway must therefore issue short-lived credentials with minimal privileges;
this adapter is not a hostile-Skill secret containment certification.

## Transport and verification

`execute_unit(profile, case, skill_packages, output_dir, pulse)` receives an exact
list of installed packages. The worker varies only the target version; common
packages use `role: "common"` and remain identical in all arms. No upstream
"without all skills" switch is used. All content hashes are verified again.

The trusted wrapper serializes native Codex JSONL into ordered
`atp.skill-execution.v1` envelopes. A full native session and successful turn
completion are required; a process exit of zero alone cannot pass a unit.
Commands require native exit status. Loading a skill is not claimed as natural
activation. Exact CLI version mismatch invalidates the trace.

The native CLI and its tools share a process identity. Their JSONL is therefore
**agent-reported evidence**, not cryptographic or out-of-process tool attestation.
An actively hostile Skill could attempt process/fd manipulation. This adapter
does not claim resistance to that attack (`tamperResistantTrace: false`), and
formal plans with tool/command behavior gates are blocked. Such gates require a
separately isolated tool executor and independent audit channel. Observational
tool assertions remain available in development; exported file/JSON results are
independently checked. No certificate may expand the adapter's implemented limits.

After the container has stopped, the worker exports its workspace via Docker,
rejects symlinks/hardlinks/devices/path traversal/duplicate paths/large artifacts,
and freezes exported regular files. Host-side validators read these files as
data. They never execute generated code. Hidden assertions never enter the
container. JSON Schema supports a bounded subset, with no references, regular
expressions or combinatorial rules. Arbitrary script/code execution, external
state readback, MCP provisioning and model-judge grading are not supported by
this adapter and must not be advertised as implemented.

Attempt evidence includes input manifest, native trace, transport log, artifact
hashes, host verification results and cleanup proof. `runtime-resources.json`
records non-secret container/network names for crash recovery. A failed cleanup
prevents qualification. Losing the worker requires an operator/reaper to confirm
resource removal before retry; a lost heartbeat is not proof of cleanup.

## Budget semantics

The host and wrapper enforce a wall-clock deadline and output size. The wrapper
stops on an observed tool-call or user-turn limit, but observing a tool event can
occur after that invocation started. Codex's JSONL does not expose every internal
model request: `turn.started` is a user turn, not a model inference count. Tokens
are known at native turn completion. No pre-call hard token/cost guarantee is
claimed (`hardBudget: false`); plans requesting a hard cost limit are rejected.
Unknown usage/cost stays null. Strict per-model-request or pre-tool side-effect
budgets require a separately certified gateway/agent interception mechanism.
Because no price or billing adapter is configured, specifying any `maxCost`
currently blocks preflight. Omit a monetary limit for development and use the
actual wall-clock/observed-usage limits; never interpret null cost as zero.
