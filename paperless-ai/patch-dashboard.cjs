const fs = require('node:fs');

function patchDashboard(source) {
  const newline = source.includes('\r\n') ? '\r\n' : '\n';
  for (const [property, constructor, element] of [
    ['chartManager', 'ChartManager', 'documentChart'],
    ['modalManager', 'ModalManager', 'detailsModal']
  ]) {
    const assignment = `    window.${property} = new ${constructor}();`;
    const guarded = [
      `    if (document.getElementById('${element}')) {`,
      '    ' + assignment,
      '    }'
    ].join(newline);
    if (source.includes(guarded)) continue;
    const pattern = new RegExp(`^    window\\.${property} = new ${constructor}\\(\\);\\r?$`, 'gm');
    if ([...source.matchAll(pattern)].length !== 1) {
      throw new Error(`Unsupported Paperless-AI dashboard.js: expected one ${property} initialization.`);
    }
    source = source.replace(pattern, () => guarded);
  }
  return source;
}

if (require.main === module) {
  const filename = '/app/public/js/dashboard.js';
  const source = fs.readFileSync(filename, 'utf8');
  const patched = patchDashboard(source);
  if (patched !== source) {
    fs.writeFileSync(filename + '.tmp', patched);
    fs.renameSync(filename + '.tmp', filename);
  }
  console.log('Paperless-AI: dashboard-only components guarded on shared pages.');
}

module.exports = patchDashboard;
