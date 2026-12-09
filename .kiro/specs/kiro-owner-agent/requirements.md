# Requirements: kiro-owner-agent

Kiro becomes an operator tool for the distributor over the existing read-only MCP server (`thokdesk mcp`). Nothing here adds a write path.

## Glossary

- **Owner agent**: the Kiro custom agent `thokdesk-owner` in `.kiro/agents/thokdesk-owner.json`.
- **Read-only tools**: `list_waiting_orders`, `get_order`, `explain_decision`, `shop_khata`, `low_stock`, `blocked_replies`.
- **Spec check**: `scripts/check_kiro_specs.py`.

## Requirements

### REQ-1 Owner agent tools
WHEN the owner starts `kiro-cli chat --agent thokdesk-owner`, THE SYSTEM SHALL offer only the six read-only ThokDesk MCP tools and file reading.

### REQ-2 Owner agent answers
WHEN the owner asks about waiting orders, why the desk decided something, a shop's khata, low stock or blocked replies, THE SYSTEM SHALL answer from the matching tool result and cite the order id of every order it mentions.

### REQ-3 No writes
WHEN the owner asks the agent to approve, reject, edit or send anything, THE SYSTEM SHALL decline and say that only the owner's tap in the console or on WhatsApp does that.

### REQ-4 Missing data
WHEN a tool result lacks a value or a tool call fails, THE SYSTEM SHALL say the value is missing and SHALL NOT estimate it.

### REQ-5 Answer format
WHEN the owner includes the `owner-agent` steering file, THE SYSTEM SHALL follow its answer format: the answer first, then order ids, then the source tool for each figure.

### REQ-6 Spec structure check
WHEN the spec check runs, THE SYSTEM SHALL exit non-zero and name the folder and file for every spec folder under `.kiro/specs/` that lacks `requirements.md`, `design.md` or `tasks.md`.

### REQ-7 EARS keyword check
WHEN a `requirements.md` does not contain "SHALL", THE SYSTEM SHALL exit non-zero and name that file.

### REQ-8 Task check
WHEN a `tasks.md` contains an unticked `- [ ]` task, THE SYSTEM SHALL exit non-zero and name the file and line.

### REQ-9 Clean pass
WHEN every spec folder passes, THE SYSTEM SHALL exit zero and print how many specs it checked.

### REQ-10 Hook
WHEN a file under `.kiro/specs/` is saved, THE SYSTEM SHALL run the spec check.

### REQ-11 Tests and CI
WHEN `pytest` runs, THE SYSTEM SHALL exercise each spec-check outcome, and WHEN CI runs the test job, THE SYSTEM SHALL run the spec check.

### REQ-12 Documentation
WHEN a reader opens the README section "Working on ThokDesk with Kiro", THE SYSTEM SHALL show how to start the owner agent, what it can answer and what the spec check hook does.

### REQ-13 Judge list
WHEN a spec folder is added, THE SYSTEM SHALL list it in `web/src/judge/specs.ts`, so the Built with Kiro list matches `.kiro/specs/`.
