# Safety boundaries

This is a developer prototype, not a security sandbox or a supported live-GUI product. Keep the production gate disabled for ordinary use.

- Same-OS-user processes are trusted. DPAPI/HMAC do not isolate malicious code with the same identity or debug privileges. Python buffers are not guaranteed to be securely erased.
- Owner/reparse checks fail closed, but retain path TOCTOU races. DACLs are not audited or altered. Cooperative file/count limits do not prevent a hostile user from filling disk or flooding directories.
- There is no TCP listener, arbitrary Python/HScript, arbitrary node types or file paths, scene deletion or persistent client registration. User files are read only from folders configured at server start, and scenes are saved only as new files. Skinned .fbx/.glb part sources are named only by a file name in the import folder plus their SHA-256; the server parses them with its own bounded readers (no code from the file runs, and only geometry, joints, weights and blend shapes are taken), checks their point counts before Houdini starts, and imports FBX with animation, cameras, lights and materials turned off. A crafted file can still exercise Houdini's own FBX importer, so import only files you trust. Added chain bones and their weights are plain numbers and names checked against fixed limits; the points outside the requested ranges are verified unchanged. Weights taken from another geometry (`weights_from`) are named only by an earlier job ID or an import file name plus SHA-256, copied and checked like other sources, and must match the part point by point (count and positions); only float attributes and capture weights are read from it.
- Each directory is claimed once. Do not restart a queue or resend a create under a new ID after a crash or uncertain result. An effect may occur before a response is persisted; exactly-once execution across crashes is not guaranteed.
- Owner callbacks never wait for filesystem locks. Native HOM cooking can still stall, is not hard-real-time, and cannot safely be forcibly interrupted or rolled back by this code.
- Stop revokes the lease and removes only the owned callbacks. Geometry stays. It never closes the user's Houdini or removes another callback/stop handle.
- Abort/closed notices may fail on unavailable storage. Then use the owner stop handle or independent expiry. Notification success is not proof of callback removal.
- Live callback behavior, modal/busy UI, native undo and viewport visibility remain unverified. Earlier intermittent failures remain unresolved despite later successful trials.

Do not attach a public dummy fixture to a real GUI. Never publish case/test/session folders, handoff blobs, config snapshots, raw logs, crash dumps or HIP/geometry/texture outputs. Do not put secrets in command arguments, environment configuration, chat or logs. Trusted executable path overrides are local launcher configuration, not MCP tool inputs.

There is no private vulnerability-reporting address configured in this initial draft. Do not post secrets or personal logs in a public issue; provide only a minimal sanitized description until a private channel is established.
