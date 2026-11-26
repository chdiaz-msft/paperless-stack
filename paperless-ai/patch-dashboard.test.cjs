const assert = require('node:assert/strict');
const { test } = require('node:test');
const vm = require('node:vm');
const patchDashboard = require('./patch-dashboard.cjs');

const source = `
document.addEventListener('DOMContentLoaded', () => {
    window.themeManager = new ThemeManager();
    window.navigationManager = new NavigationManager();
    window.chartManager = new ChartManager();
    window.modalManager = new ModalManager();
});`;

function initialize(hasChart, hasModal) {
  const calls = [];
  const manager = name => class { constructor() { calls.push(name); } };
  vm.runInNewContext(patchDashboard(source), {
    window: {},
    document: {
      addEventListener: (event, callback) => callback(),
      getElementById: id => (id === 'documentChart' && hasChart) || (id === 'detailsModal' && hasModal) ? {} : null
    },
    ThemeManager: manager('theme'),
    NavigationManager: manager('navigation'),
    ChartManager: manager('chart'),
    ModalManager: manager('modal')
  });
  return calls;
}

test('non-dashboard pages initialize shared controls without dashboard-only components', () => {
  assert.deepEqual(initialize(false, false), ['theme', 'navigation']);
});

test('dashboard still initializes its chart and shared controls', () => {
  assert.deepEqual(initialize(true, true), ['theme', 'navigation', 'chart', 'modal']);
  assert.deepEqual(initialize(true, false), ['theme', 'navigation', 'chart']);
  assert.deepEqual(initialize(false, true), ['theme', 'navigation', 'modal']);
});

test('patch is idempotent with either line ending and rejects unexpected upstream code', () => {
  for (const input of [source, source.replace(/\n/g, '\r\n')]) {
    const patched = patchDashboard(input);
    assert.equal(patchDashboard(patched), patched);
  }
  assert.throws(() => patchDashboard(''), /expected one chartManager initialization/);
  assert.throws(() => patchDashboard(source + source), /expected one chartManager initialization/);
});
