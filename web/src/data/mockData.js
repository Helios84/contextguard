// All fake data for the prototype lives in this file.
// In a later phase these values come from the Python backend,
// so pages should only read data through the exports below.

export const REPOSITORIES = [{ id: 'demo-org/invoice-service@main', label: 'demo-org/invoice-service — main' }];

export const RULES_SOURCE = 'CONTRIBUTING.md of the selected repository';

export const RULES = [
  { id: 'R1', statement: 'Database access goes through the repository layer', enabled: true },
  { id: 'R2', statement: 'Every request handler checks permissions', enabled: true },
  { id: 'R3', statement: 'Exceptions are logged and re-raised, never swallowed', enabled: true },
  { id: 'R4', statement: 'Configuration is read through the settings module', enabled: true },
  { id: 'R5', statement: 'External calls set a timeout', enabled: false },
  { id: 'R6', statement: 'Public functions have type hints', enabled: true },
];

export const SAMPLE_SNIPPET = `def get_invoice(invoice_id):
    cursor.execute("SELECT * FROM invoices WHERE id = " + invoice_id)
    return cursor.fetchone()`;

export const SAMPLE_DIFF = `diff --git a/handlers/invoices.py b/handlers/invoices.py
index 3f2a1c4..8b7d9e2 100644
--- a/handlers/invoices.py
+++ b/handlers/invoices.py
@@ -1,3 +1,7 @@
 from app.db import cursor


+def get_invoice(invoice_id):
+    cursor.execute("SELECT * FROM invoices WHERE id = " + invoice_id)
+    return cursor.fetchone()
+`;

// File touched by the sample diff; diff findings are reported against it.
export const DIFF_FILE = 'handlers/invoices.py';

// Fictional pull requests for the "Pick pull request" tab.
export const PULL_REQUESTS = [
  { number: 418, title: 'Add invoice export endpoint', author: 'dev-ana', updated: '2 hours ago' },
  { number: 415, title: 'Cache user profile lookups', author: 'dev-ravi', updated: 'yesterday' },
  { number: 409, title: 'Retry failed webhook deliveries', author: 'dev-mira', updated: '3 days ago' },
];

// Findings returned for the sample input.
// `line` is the line reported to the user; `inputLine` is the line of the
// pasted text to highlight (they differ for a diff because of its header).
export const FINDINGS = [
  {
    id: 'f1',
    ruleId: 'R1',
    kind: 'violation',
    line: { snippet: 2, diff: 5 },
    inputLine: { snippet: 2, diff: 10 },
    explanation: 'Direct SQL in a handler. This project routes all queries through a repository class.',
    evidence: [
      { path: 'handlers/orders.py', line: 12, excerpt: 'order = OrderRepository(db).get(order_id)' },
      { path: 'handlers/users.py', line: 8, excerpt: 'user = UserRepository(db).get(user_id)' },
    ],
    suggestedCheck: 'Move the query into an InvoiceRepository method and call it from the handler.',
  },
  {
    id: 'f2',
    ruleId: 'R2',
    kind: 'verify',
    line: { snippet: 1, diff: 4 },
    inputLine: { snippet: 1, diff: 9 },
    explanation: 'No permission check found. Confirm this endpoint is meant to be public.',
    evidence: [{ path: 'handlers/orders.py', line: 5, excerpt: '@require_permission("orders:read")' }],
    suggestedCheck:
      'Confirm with the endpoint owner, or add the permission decorator used in other handlers.',
  },
];

// How long the mock analysis "took", shown in the Results header.
export const MOCK_DURATION_SECONDS = { snippet: 4.2, diff: 5.1 };

// How long the Analyzing state is shown after "Run check", in milliseconds.
export const ANALYZE_DELAY_MS = 1500;

// Checks from earlier sessions. Times are relative to when the app loads.
export const MOCK_HISTORY = [
  {
    id: 'h3',
    minutesAgo: 42,
    inputType: 'snippet',
    summary: 'def update_customer(customer_id, data):',
    findings: 2,
    accepted: 0,
    dismissed: 1,
  },
  {
    id: 'h2',
    minutesAgo: 185,
    inputType: 'pr',
    summary: '#402 Fix pagination on order list',
    findings: 0,
    accepted: 0,
    dismissed: 0,
  },
  {
    id: 'h1',
    minutesAgo: 1510,
    inputType: 'diff',
    summary: 'handlers/payments.py',
    findings: 1,
    accepted: 1,
    dismissed: 0,
  },
];

export const INPUT_TYPE_LABELS = { snippet: 'Snippet', diff: 'Diff', pr: 'Pull request' };

// Metric values stay null until the evaluation harness runs.
export const EVALUATION_METRICS = [
  {
    id: 'detection',
    name: 'Detection rate',
    value: null,
    description: 'Share of known, injected violations that ContextGuard flags.',
  },
  {
    id: 'false-alarm',
    name: 'False-alarm rate',
    value: null,
    description: 'Share of untouched pull requests that receive a finding.',
  },
  {
    id: 'recall',
    name: 'Retrieval recall@5',
    value: null,
    description: 'Share of findings whose correct example appears in the top 5 retrieved files.',
  },
];

export const EVALUATION_DATASETS = '100 untouched pull requests and 100 with known injected violations';
