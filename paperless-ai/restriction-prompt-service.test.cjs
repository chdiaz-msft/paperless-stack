const assert = require('node:assert/strict');
const { test } = require('node:test');
const service = require('./restriction-prompt-service.cjs');

test('preserves the allowed tag names passed by scan and manual routes', () => {
  assert.equal(
    service.processRestrictionsInPrompt('Tags: %RESTRICTED_TAGS%', ['Tools', 'Inventory']),
    'Tags: Tools, Inventory'
  );
});

test('supports tag objects, mixed lists, and literal replacement characters', () => {
  assert.equal(
    service.processRestrictionsInPrompt('%RESTRICTED_TAGS% / %RESTRICTED_TAGS%',
      [{ name: 'Tools' }, 'Cost $&', null, {}, { name: 7 }, ' ']),
    'Tools, Cost $& / Tools, Cost $&'
  );
});

test('preserves correspondent formatting and handles missing lists', () => {
  assert.equal(service.processRestrictionsInPrompt(
    '%RESTRICTED_TAGS%|%RESTRICTED_CORRESPONDENTS%', undefined, [{ name: 'Bostik' }, 'Allway']),
  '|Bostik, Allway');
  assert.equal(service._formatCorrespondentsList(' Allway '), 'Allway');
});
