# Validation status

This release draft is an experimental developer prototype, not a completed live-GUI server.

Previously observed on Windows with Python3.12, Houdini Core17.5.460/Python2.7.15 and Codex CLI0.160.0:

- Unit/failure tests for authentication, replay/conflict, expiry, bounds, queue ownership, stop, bootstrap cleanup and default-disabled gates passed.
- Actual Codex stdio initialization/list/call plus isolated real HOM box generation passed using fake GUI callbacks and public fixed entropy.
- Three independent fake-GUI/I/O trials created eight bounded boxes, rejected the ninth and stopped owned callbacks.
- No live GUI callback, production key or current-scene box was created. GUI capture timed out before that trial; the cause remains unresolved.
- Some earlier intermittent failures remain unattributed. Later successful runs do not prove those failures fixed.

Machine-specific evidence, raw logs, paths, account identities and private history are intentionally not distributed. Re-run the documented tests to establish results on your own Windows environment. Other Houdini builds/editions, other clients, native GUI undo and actual viewport behavior remain unverified.

This publication candidate passed 76 tests under Python 3.12.10 with site initialization disabled on the development Windows host. Its isolated real-HOM / actual-Codex bootstrap trial also passed with fixed public entropy and fake callbacks. This is not a separate-PC or real-GUI certification.

Latest reliability revision: 86 standard-library tests passed. See [reliability evidence and limits](RELIABILITY.md). The deadline/stop runtime revision was revalidated with actual Codex and isolated HOM on 2026-11-08. Both stdio routes passed status, one-box creation, stop and post-stop rejection. Sentinel nodes and scene paths were preserved; fake callbacks and I/O were cleaned up. Native Python 2.7.15 tests rejected exact wall/monotonic deadline equality without creating geometry. No actual GUI callback or production capability was used. COPstance remains [an investigation only](COPSTANCE.md).
