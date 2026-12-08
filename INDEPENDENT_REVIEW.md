# Independent static review disposition

Reviewer: separate bootstrap_review agent, read-only. It did not execute GUI, code or RNG. The implementation agent separately ran fixed-dummy tests.

Findings and disposition:
1. Launcher startup failure did not revoke producer. Added fixed signed abort notice on Popen/pipe failure and on every child exit (including normal EOF). Producer I/O validates it and revokes lease; owner tick stops own callbacks. One notice attempt only; failure explicitly falls back to owner stop/expiry. Handoff-consumption failure without a key does not reread or retry.
2. Publication exceptions occurred before SessionClient's fail-closed try. A regression reproduced a second publication after an uncertain first operation; publication now runs within the permanent-stopped exception path.
3. Live adapter descriptions incorrectly claimed dummy-only. Mode-specific tool descriptions disclose temporary LIVE GUI edits; test mode remains dummy-only. initialize identifies the session adapter.
4. Mutable thread names could impersonate main thread. A renamed worker was accepted in the red test. Python3 now checks main_thread() identity; CPython2.7 uses its actual _MainThread type. Fixed-dummy isolated hython exercises the Python2 branch.
5. Real17.5 remove APIs raise for callbacks never attached, whereas fake removals silently succeeded. Fake now raises; a registration-before-attachment failure reproduced bad cleanup. Removal failure now checks only own presence in ui.eventLoopCallbacks()/hipFile.eventCallbacks(), confirmed in local17.5 hou.py. Absence confirms cleanup; present/unreadable means cleanup_failed, own stop handle remains, and removal is not automatically retried. Other callbacks are never removed.
6. Changing a gate only in GUI memory does not enable a new launcher process. Approval procedure specifies the same reviewed source gate, fresh imports and restoration of both GUI memory and source to False.

Final independent reread: no additional major defect or required pre-approval fix identified within reviewed scope. This is not a real-GUI security/integration certification. Native callback behavior, same-user trust, notification failure fallback, prior intermittent failures and production entropy path remain unverified.

Verification artifacts: BOOTSTRAP_RESULT.json (real Codex / isolated HOM with fake callbacks and fixed public entropy), BOOTSTRAP_STRESS.json (three fresh fake-GUI/backend trials), FINAL_BOOTSTRAP_VERIFICATION.json (full suites and protected hashes), APPROVAL_UTF8.md (exact future operations/stop/failure/gate restoration). No production credentials or real GUI callback were created.
