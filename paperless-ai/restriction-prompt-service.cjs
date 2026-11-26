class RestrictionPromptService {
  static processRestrictionsInPrompt(prompt, existingTags, existingCorrespondentList) {
    return this._replacePlaceholders(prompt, existingTags, existingCorrespondentList);
  }

  static _replacePlaceholders(prompt, existingTags, existingCorrespondentList) {
    return prompt
      .replace(/%RESTRICTED_TAGS%/g, () => this._formatTagsList(existingTags))
      .replace(/%RESTRICTED_CORRESPONDENTS%/g, () => this._formatCorrespondentsList(existingCorrespondentList));
  }

  static _formatTagsList(existingTags) {
    if (!Array.isArray(existingTags)) return '';
    // Scan and manual routes pass names; other callers pass tag objects.
    return existingTags
      .map(tag => typeof tag === 'string' ? tag : tag?.name)
      .filter(name => typeof name === 'string' && name.trim())
      .join(', ');
  }

  static _formatCorrespondentsList(existingCorrespondentList) {
    if (typeof existingCorrespondentList === 'string') {
      return existingCorrespondentList.trim();
    }
    return this._formatTagsList(existingCorrespondentList);
  }
}

module.exports = RestrictionPromptService;
