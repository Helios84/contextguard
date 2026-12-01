// The first prototype showed an invented project in mock mode (a fictional
// repository, rules, findings, pull requests and history). Mock mode now shows
// only real saved results, so none of those names may come back anywhere in
// the web app: its code, its data, its styles or its tests.
import { describe, expect, it } from 'vitest';

const SOURCES = import.meta.glob(
  ['/index.html', '/src/**/*.{js,jsx,json,css}', '!/src/__tests__/noInventedNames.test.js'],
  { query: '?raw', import: 'default', eager: true },
);

const INVENTED = [
  'demo-org',
  'invoice-service',
  'invoice',
  'update_customer',
  '#402',
  'Fix pagination',
  'handlers/payments',
  'handlers/invoices',
  'handlers/orders',
  'handlers/users',
  'Raw SQL query in a handler',
  'cursor.execute',
  'dev-ana',
  'dev-ravi',
  'dev-mira',
  'demo rules',
  'Every request handler checks permissions',
];

describe('no invented demo data', () => {
  it('reads the whole web app', () => {
    const files = Object.keys(SOURCES);
    expect(files.length).toBeGreaterThan(40);
    expect(files).toContain('/src/data/demo.json');
    expect(files).toContain('/src/pages/NewCheck.jsx');
  });

  it.each(INVENTED)('"%s" appears in no file', (name) => {
    const found = Object.entries(SOURCES)
      .filter(([, text]) => text.toLowerCase().includes(name.toLowerCase()))
      .map(([file]) => file);
    expect(found).toEqual([]);
  });
});
