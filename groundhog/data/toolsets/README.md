# Toolset presets

How the built-in loop presents its four actions (list, read, write, run the
tests) to the model. Only names, descriptions and parameter names change;
`groundhog/toolsets.py` maps every call back to the same action, so an attempt
behaves identically under every preset. Use with `run --toolset NAME` or
`ab --model M --before-toolset A --after-toolset B`.

| preset | what it varies |
|---|---|
| `default` | Groundhog's tools as before toolsets existed |
| `opaque` | `tool_a`..`tool_d`, `arg_1`/`arg_2`; descriptions kept |
| `opaque-bare` | opaque names, no descriptions |
| `claude-code-style` | `LS`, `Read`, `Write` with `file_path` |
| `anthropic-editor-style` | one `str_replace_based_edit_tool` with `command` view/create |

**No OpenAI/Codex-style preset, on purpose.** Codex's tools are `apply_patch`
(edits as a diff) and `shell` (any command). Neither maps onto a whole-file
write or a test runner without changing what the agent can do, so a
"Codex-style" set here would compare capabilities, not names. Doing it
properly means adding a patch action to the loop, which belongs in its own
issue and its own condition.

Every preset says in its `notes` where it can't match the vendor exactly.
