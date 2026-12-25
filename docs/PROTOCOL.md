# Agent protocol v1

One local process, one project directory, one UTF-8 JSON object per line. No network transport, interactive prompt or telemetry. Use the same input in a batch, in Python, or over stdio. A caller with file access is trusted. Do not expose this directly to arbitrary remote input.

## Entrypoints

```text
apainty [-p DIR] [--json] [--brief] [--expect N] [--label TEXT] [--trial|--dry-run] VERB ...
apainty [OPTIONS] -c 'COMMAND; COMMAND ...'
apainty [OPTIONS] run FILE.apt
apainty [OPTIONS] run -
apainty -p DIR serve
```

Global options precede the verb. `-p` overrides `APAINTY_PROJECT`, which overrides `.apainty` in the current directory. `run -` reads the whole script from stdin. `serve` instead reads one JSON request at a time and flushes after every response, including errors. End by closing stdin. A long session amortizes library startup but does not monopolize a project lock between requests.

```python
from apainty import Project, PaintError

studio = Project('demo.apaint')
try:
    start = studio.run('new 480x360 bg=none seed=7')
    mark = [{'op':'stroke', 'opts':{'pts':'12,26,.1 142,74,1 384,42,.2',
                                    'brush':'ink', 'color':'#21796d', 'size':18}}]
    receipt = studio.run(mark, expect=start['revision'], label='gesture')
    proof = studio.run('view out=demo.png', expect=receipt['revision'])
    print(proof['results'][0]['mapping'])
except PaintError as problem:
    print(problem.as_dict())
```

## Requests

These are four complete lines for a **new** project. Send one at a time, checking each reply before deciding to continue.

```jsonl
{"id":"init","script":"new 480x360 bg=none seed=7"}
{"id":"idea","expect":1,"trial":true,"script":"stroke pts='12,26,.1 142,74,1 384,42,.2' brush=ink size=18; compare; view out=idea.png"}
{"id":"accept","expect":1,"commands":[{"op":"stroke","opts":{"pts":"12,26,.1 142,74,1 384,42,.2","brush":"ink","size":18}},{"op":"view","opts":{"out":"accepted.png"}}]}
{"id":"sample","expect":2,"commands":[{"op":"pick","args":["142,74"]}]}
```

| Key | Type | Semantics |
| --- | --- | --- |
| `id` | optional string/integer/null | Echo only. This is **not** an idempotency key. |
| `script` | string | `.apt` source. Exactly one of `script`, `commands`. |
| `commands` | array | Each item is `{op, args?, opts?}`. `args` is a list of scalar positionals; `opts` maps nonempty keys to scalars. Points, paths and ramps are strings. No shell quoting within values. |
| `expect` | integer | Compare under the project lock before executing. Revision starts at zero before creation. Stale calls do nothing. |
| `dry_run` | bool | Compute and validate, without committing or publishing images. Does not check permissions to write final destinations. A project directory/lock can be created. |
| `trial` | bool | Publish requested images, **not** project edits. Mutually exclusive with `dry_run`. Give trials distinct output paths. |
| `brief` | bool | Keep observations, created-layer lists, warnings and the final receipt, omitting repetitive mark receipts. |
| `label` | string | Title of a saved batch, truncated to 160 characters. |

`.apt` uses newlines or semicolons as separators. Quotes protect spaces and separators; within quotes, escape that quote or a backslash with a backslash. Comments: lines starting with `#` or `//` after whitespace outside quotes. A hex colour is not a comment. In a shell, quote an argument beginning with `#`. For positional text containing `=` use structured `args` instead. No shell interpolation, macros, code imports or arbitrary expressions outside the numerical brush dialect.

## Replies

```json
{"id":"init","ok":true,"revision":1,"changed":true,"dry_run":false,"trial":false,"count":1,"results":[{"op":"new","line":1,"size":[480,360],"bbox":[0,0,480,360],"active":"L1"}]}
```

`revision` is the saved head generation, **not** an index into undo history. `changed` means the planned state differs, even for a trial. Only successful persistent state changes advance revision; inspections and exports do not. `count` is the number of submitted commands even in brief mode. A normal result has `op`, `line` (1-based script line or command-object ordinal), `active` and optional `bbox` (x,y,w,h of the write region, not necessarily visible damage), `warnings` and tool-specific output. Use `compare` to measure visible differences. `view` returns a path, not image bytes; the host must open it.

`help`, `schema`, `version` need no project and return `ok` and `results` without a revision. `apainty --json schema` includes `protocol`, engine `version`, command descriptions and positional arities, preset names, parameter metadata, blend modes, filter names and `filter_options`. Verb-wide option lists are upper bounds, not permission to mix incompatible subcommands. `help parameters` encodes numerical settings as `[default,min,max]`, enum strings as space-separated choices, flags as their default boolean, free text as its default and controllers as `expression`.

## Failure and retry

```json
{"id":17,"ok":false,"error":{"code":"conflict","message":"Revision changed: expected 2, found 3. Read info and replan.","revision":3}}
```

- `invalid_input`, `unknown_name`, `expression`, `numeric`, `locked`, `limit`, `no_layer`, `format`, `image`: fix the input. `line`, zero-based `index`, `op` and `usage` are included where available. A command error rolls back the **whole request**. Never rerun only a suffix.
- `conflict`: inspect the new head. `busy`: wait and retry with the original expectation. Timeout is 10 seconds. For a dropped response, read `info`/`history` before retrying. Use `expect` for a guarded write, not `id`.
- `no_project`, `exists`, `history`, `version`, `corrupt`: check location, revision and backup. Never try to repair corruption with `force=1`. `verify` checks all reachable objects.
- `io`: check paths, disk space and permissions. Publication is staged beside the target, then the project head is committed, then each output is replaced atomically **per file**. There is no cross-filesystem transaction. `publish_failed` includes `committed` and `revision`: inspect what's saved and regenerate only missing outputs. On process death, inspect the head before retrying. Never share output paths across independent projects.
- Exit status for one-shot execution: 0 success, 2 user or I/O error, 3 conflict/busy, 1 unexpected internal error. `APAINTY_DEBUG=1` enables tracebacks. Stdout in JSON mode carries the response; do not parse human mode. Python `Project.run` raises `PaintError` on expected failures, not a failure dictionary.

## History controls

Use `history [limit=20]`, `undo [N]`, `redo [N]`, `checkpoint NAME`, `checkpoint NAME delete=1`, `restore NAME`, `verify` and `prune keep=N` **alone**. A checkpoint pins a snapshot, replacing a pin of the same name. Restoring records a new step if different. Editing after undo discards that redo branch; pinned states remain reachable. Pruning keeps the current state, up to N−1 older entries, redo entries and all pins. It deletes unreferenced content; back up the project first.
