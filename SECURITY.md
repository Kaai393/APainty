# Local operation and trust

APainty is a local image editor, not a network server or a security boundary. Its JSON session uses stdin/stdout. No accounts, tokens or remote requests are needed. The process has the same file permissions as the caller.

- Review `.apt` input like a build script. It can read local image paths, replace requested image outputs, create a project, change history and prune snapshots. Run an automated artist in a dedicated workspace with limited filesystem permissions, CPU, memory, input length and wall time. Do not pipe untrusted network requests directly to `serve`.
- Keep Python and the image codecs up to date. Image dimensions, script and expression sizes, and OpenRaster member sizes are checked. OpenRaster reads PNGs from the archive in memory; it never extracts members. Stack parsing disables DTDs and external entities. These checks complement, not replace, resource isolation.
- The numerical language interprets a small arithmetic AST; there are no project plugins, host function lookup, `eval`, shell escapes, or serialized Python objects. New functions must preserve these constraints.
- Keep the project directory on local storage, outside exported web roots and synced folders while painting. Lock files and atomic replacements need a cooperating local filesystem. The file digests detect accidental corruption, not a malicious writer who can change `HEAD.json`.
- Back up the entire project with writers stopped. Never use `prune` as a recovery procedure. If `verify` fails, stop editing and restore a known-good copy. Save the failed revision and diagnostic separately for investigation.

For a suspected safety issue, report privately through the repository's private vulnerability reporting channel if enabled, or privately to its maintainer. Include the APainty and Python versions, OS, smallest benign reproduction and expected vs actual behavior. Do not include confidential artwork, filesystem paths or credentials in public reports.
