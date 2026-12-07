# ThokDesk scenario evaluation (fake providers)

Each scenario uses the seed world, an isolated SQLite store and the app pipeline.
Media providers return scripted readings. The PDF fallback also reads a real PDF
text layer. A scenario passes when every labelled step passes.

| Category | Scenarios passed | Steps passed |
|---|---:|---:|
| clarification | 4/4 (100.0%) | 16/16 (100.0%) |
| credit_hold | 4/4 (100.0%) | 16/16 (100.0%) |
| owner_edit | 4/4 (100.0%) | 20/20 (100.0%) |
| owner_reject | 4/4 (100.0%) | 12/12 (100.0%) |
| pdf | 4/4 (100.0%) | 12/12 (100.0%) |
| photo | 4/4 (100.0%) | 12/12 (100.0%) |
| stale_tap | 4/4 (100.0%) | 20/20 (100.0%) |
| voice | 4/4 (100.0%) | 12/12 (100.0%) |
| Total | 32/32 (100.0%) | 120/120 (100.0%) |

## Failures

None.
