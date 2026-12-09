# Requirements Document

## Introduction

The read-only MCP server in `src/thokdesk/mcp_server.py` lets an outside AI agent (Kiro and
other MCP clients) read order-desk data over the owner API. That data contains personal data:
shopkeeper names, addresses, phone numbers, WhatsApp ids, UPI ids and emails. This feature masks
that data before any tool result leaves the desk for the agent. Names and places are found by
Superlinked's PII model on SIE (`superlinked/pii-redact`). Phone numbers, WhatsApp ids, UPI ids
and emails are found by deterministic patterns that always run, because the model missed a phone
number in a live check. The owner console keeps seeing the original text.

## Glossary

- **Redactor**: The `redact_text` and `redact_json` functions in `src/thokdesk/privacy/redact.py`.
- **MCP_Server**: The read-only MCP server built by `build_server` in `src/thokdesk/mcp_server.py`.
- **Tool_Result**: The JSON value a tool of the MCP_Server returns to the agent.
- **EntityFinder**: The provider protocol with `find(text, labels) -> list[(start, end, label, score)]`.
- **Finder**: An EntityFinder instance, or `None` when no model is configured.
- **PII_Model**: `superlinked/pii-redact` on SIE, reached through `SieEntityFinder`.
- **Pattern_Masking**: Deterministic regular-expression masking that needs no model.
- **Mask_Token**: A replacement such as `[PERSON]`, `[ADDRESS]`, `[PHONE]`, `[UPI]` or `[EMAIL]`.
- **Mask_Label**: The name inside a Mask_Token, for example `PHONE`.
- **Text_Keys**: The set of JSON keys whose string values are also sent to the PII_Model.
- **Identifier**: An order id (`TD-7K3P`), SKU id (`NDL-MAGGI-MASALA-70`) or customer id (`C007`).
- **Threshold**: The minimum model score for a span to be masked; default 0.5.

## Requirements

### Requirement 1: Pattern masking that never depends on a model

**User Story:** As a distributor owner, I want phone numbers and WhatsApp ids masked by fixed
patterns, so that they never reach an outside agent even when the PII model is down or misses.

#### Acceptance Criteria

1. WHEN a string contains an Indian mobile number of 10 digits starting with 6 to 9, optionally preceded by `+91`, `91` or `0` and optionally split by spaces or dashes, THE Redactor SHALL replace it with `[PHONE]`.
2. WHEN a string contains a 12-digit WhatsApp id starting with `91`, THE Redactor SHALL replace it with `[PHONE]`.
3. WHEN a string contains a UPI id or an email address of the form `something@something`, THE Redactor SHALL replace it with `[UPI]` or `[EMAIL]` as the next criteria set out.
4. WHEN the matched `something@something` has a domain part without a dot, THE Redactor SHALL use the Mask_Label `UPI`.
5. WHEN the matched `something@something` has a domain part containing a dot, THE Redactor SHALL use the Mask_Label `EMAIL`.
6. WHEN the Finder is `None`, THE Redactor SHALL still apply Pattern_Masking.
7. IF the Finder raises a `ProviderError`, THEN THE Redactor SHALL log the failure and still return text with Pattern_Masking applied.

### Requirement 2: Model masking of names and places

**User Story:** As a distributor owner, I want shopkeeper names and places masked by the SIE PII model,
so that free text such as a chat message does not identify a shop's people or address.

#### Acceptance Criteria

1. WHEN a Finder is supplied, THE Redactor SHALL call it with the labels `person`, `street address`, `city`, `email address` and `phone number`.
2. WHEN the Finder returns a span with a score at or above the Threshold, THE Redactor SHALL replace that span with the Mask_Token for its label.
3. WHEN the Finder returns a span with a score below the Threshold, THE Redactor SHALL leave that span unchanged.
4. THE Redactor SHALL map `person` to `[PERSON]`, `street address` and `city` to `[ADDRESS]`, `email address` to `[EMAIL]` and `phone number` to `[PHONE]`.
5. IF a Finder span lies outside the text or has a start not before its end, THEN THE Redactor SHALL ignore that span.

### Requirement 3: Merged spans and no nested masks

**User Story:** As a distributor owner, I want overlapping matches merged and masks never nested,
so that the masked text is clean and an already-masked token is not masked again.

#### Acceptance Criteria

1. WHEN two matches overlap, THE Redactor SHALL merge them into one span and replace it with one Mask_Token.
2. WHEN a pattern match and a model span overlap, THE Redactor SHALL use the Mask_Label of the pattern match.
3. THE Redactor SHALL NOT mask text that lies inside an existing Mask_Token.
4. WHEN a text is redacted, THE Redactor SHALL return the sorted list of distinct Mask_Labels it used.
5. WHEN a string contains no personal data, THE Redactor SHALL return it unchanged with an empty label list.
6. WHEN `redact_text` is applied to its own output, THE Redactor SHALL return that output unchanged.

### Requirement 4: Redacting JSON structures

**User Story:** As a distributor owner, I want JSON tool results masked as a whole, so that every tool
is covered and ids, amounts and dates stay useful to the agent.

#### Acceptance Criteria

1. WHEN `redact_json` receives a dict or list, THE Redactor SHALL return a new structure of the same shape and leave the input unchanged.
2. WHEN `redact_json` visits any string value, THE Redactor SHALL apply Pattern_Masking to it.
3. WHEN `redact_json` visits a string under a key in Text_Keys, THE Redactor SHALL also apply model masking to it.
4. THE Redactor SHALL define Text_Keys to include `text`, `heard`, `shop_wrote`, `raw_text`, `message`, `body`, `reply`, `shop`, `owner_name`, `address`, `contact_name` and `name`.
5. WHEN a string is an Identifier, THE Redactor SHALL return it unchanged.
6. WHEN a value is a number, boolean or null, THE Redactor SHALL return it unchanged.
7. WHEN the same string occurs more than once in one `redact_json` call, THE Redactor SHALL call the Finder once for it.
8. WHEN a list sits under a key in Text_Keys, THE Redactor SHALL apply model masking to the string items of that list.

### Requirement 5: Every MCP tool result is redacted

**User Story:** As an agent user, I want every MCP tool result redacted before it is returned,
so that no tool, present or added later, sends raw personal data out.

#### Acceptance Criteria

1. WHEN any tool of the MCP_Server returns, THE MCP_Server SHALL pass the Tool_Result through `redact_json` before returning it.
2. THE MCP_Server SHALL accept `build_server(http, *, finder=None, redact=True)`.
3. WHERE the `redact` argument is `False`, THE MCP_Server SHALL return Tool_Results without masking.
4. THE MCP_Server SHALL keep every tool read-only and listed in `READ_ONLY_TOOLS`.
5. THE MCP_Server SHALL state in its INSTRUCTIONS that personal data is masked before it leaves the desk.
6. WHEN a tool receives an HTTP 404, THE MCP_Server SHALL raise `ValueError` as before.

### Requirement 6: Environment configuration

**User Story:** As an operator, I want redaction configured from the environment,
so that I can run the server with the SIE model, without it, or with redaction off.

#### Acceptance Criteria

1. WHEN the environment variable `SIE_API_KEY` is set and not empty, THE `finder_from_env` function SHALL return a `SieEntityFinder` built from `SieClient(api_key=...)`.
2. WHEN `SIE_MODEL_PII` is set, THE `finder_from_env` function SHALL use it as the model, else `superlinked/pii-redact`.
3. IF `SIE_API_KEY` is not set or is empty, THEN THE `finder_from_env` function SHALL return `None`.
4. WHEN `MCP_REDACT` is set to `false`, `0`, `no` or `off` in any letter case, THE `main` function SHALL build the server with `redact=False`.
5. WHEN `MCP_REDACT` is unset or has any other value, THE `main` function SHALL build the server with `redact=True`.
6. THE `finder_from_env` function SHALL NOT write the SIE key to any log or output.

### Requirement 7: Offline proof and documentation

**User Story:** As a reviewer, I want the behaviour proven offline and documented,
so that the claim is checkable without network access or secrets.

#### Acceptance Criteria

1. THE test suite in `tests/privacy` SHALL run without network access, using `FakeEntityFinder` and `FailingProvider` instead of SIE.
2. THE test suite SHALL cover a `wa_id`, a shop owner's name and a phone number inside a message text, returned through MCP tools backed by `httpx.MockTransport`.
3. THE test suite SHALL assert that Identifiers, amounts and dates are unchanged after redaction.
4. THE `docs/architecture.md` file SHALL contain a section named "Privacy at the agent boundary" that states what is masked, by which model or pattern, and that the owner console still sees the original text.
