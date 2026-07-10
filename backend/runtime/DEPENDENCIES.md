# Runtime dependency contract

`/requirements.lock` is the only production Python dependency lock. It includes
API v2, PostgreSQL, and the native librdkafka-backed producer/consumer. Module
folders may document their requirements but must not carry a competing lock.

The supported runtime is Python 3.11 or newer. The current verified local
runtime is Python 3.13. The modular UI tests require Node 22.16 or newer and use
only Node's built-in `node --test`; there is no production npm dependency.

Browser proof uses the installed Chrome controlled by the Codex browser skill.
Chrome is an operator/test tool and is not bundled into the production server.

The infrastructure images in `compose.infra.yml` use exact version tags and
immutable multi-platform manifest digests. Setup rejects any image entry that
lacks a digest.
