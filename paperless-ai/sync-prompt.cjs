const fs = require('node:fs');

// Update only the saved prompt; preserve credentials and other settings verbatim.
function syncPrompt(envPath, prompt) {
  if (!fs.existsSync(envPath)) return;
  const original = fs.readFileSync(envPath, 'utf8');
  const assignment = /^[ \t]*SYSTEM_PROMPT[ \t]*=[ \t]*(?:`(?:\\`|[^`])*`|"(?:\\"|[^"])*"|'(?:\\'|[^'])*'|[^\r\n]*)[ \t]*(?:\r?\n|$)/gm;
  const remainder = original.replace(assignment, '');
  // Settings decodes literal \n sequences. No dotenv delimiters are needed:
  // the runtime prompt is independently exported by the entrypoint.
  const saved = prompt.replace(/\r\n/g, '\n').replace(/\n/g, '\\n');
  const updated = remainder + (remainder.endsWith('\n') ? '' : '\n') + 'SYSTEM_PROMPT=' + saved + '\n';
  if (updated !== original) fs.writeFileSync(envPath, updated);
}

module.exports = { syncPrompt };
if (require.main === module) {
  syncPrompt('/app/data/.env', process.env.SYSTEM_PROMPT);
}
