# Test-Suite Instructions

These instructions supplement the repository-root `AGENTS.md` when working inside `tests/`.

- Tests must be deterministic, local, and independent of execution order.
- Use `tmp_path` or an equivalent temporary database for all persistence tests.
- Never read or write `data/phr.db`, macOS Keychain values, or real exports.
- Use fictional patient data only.
- For profile-scoped features, create at least two profiles and assert that the non-selected profile is
  absent from results, exports, summaries, and AI context.
- Never call a model or the network. Replace `ai_config.complete`.
- Patch sleep/retry behavior so tests do not actually wait.
- Assert behavior and safety boundaries, not incidental implementation details.
- A test must be able to fail because the app is wrong. Do not copy a table or option list and compare it with itself,
  check what Python or a library already guarantees, or assert that a fake was called when the result can be checked.
- Before adding a test, look for one that already fails for the same mistake, and extend that one.
- Add regression tests near related coverage in `tests/test_basic.py` unless a focused new test module
  materially improves organization.
- Do not weaken existing assertions or delete coverage to make new code pass. Removing a test needs proof that the
  others still catch what it caught: break the code it covers and see them fail.
- Prefer focused service/pure-function tests over brittle page rendering tests.
