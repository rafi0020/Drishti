/* Drishti Obsidian plugin: second front door to the same bridge as the dashboard. No build step. */
const { Plugin, Modal, Notice, Setting, PluginSettingTab, FuzzySuggestModal, MarkdownView, requestUrl, MarkdownRenderer } = require('obsidian');

const DEFAULTS = { bridgeUrl: 'http://127.0.0.1:8765', token: '', openReports: true };

module.exports = class DrishtiPlugin extends Plugin {
  async onload() {
    this.settings = Object.assign({}, DEFAULTS, await this.loadData());
    this.addSettingTab(new DrishtiSettings(this.app, this));
    this.addRibbonIcon('eye', 'Ask Drishti', () => new AskModal(this, '').open());

    this.addCommand({ id: 'ask', name: 'Ask', callback: () => new AskModal(this, '').open() });
    this.addCommand({
      id: 'ask-with-context', name: 'Ask about selection / current note',
      editorCallback: (editor, view) => {
        const sel = editor.getSelection();
        const ctx = sel || editor.getValue().slice(0, 6000);
        new AskModal(this, `\n\n---\nContext from [[${view.file.basename}]]:\n${ctx}`).open();
      },
    });
    this.addCommand({ id: 'run-skill', name: 'Run skill…', callback: () => this.pickSkill() });
    this.addCommand({
      id: 'capture', name: 'Capture selection to inbox',
      editorCallback: async (editor, view) => {
        const text = editor.getSelection() || editor.getValue();
        const r = await this.api('/api/capture', { text, title: view.file.basename });
        new Notice(`Captured → ${r.path}`);
      },
    });
    this.addCommand({ id: 'jobs', name: 'Show recent jobs', callback: () => this.showJobs() });
  }

  async api(path, body, method) {
    const r = await requestUrl({
      url: this.settings.bridgeUrl.replace(/\/$/, '') + path,
      method: method || (body !== undefined ? 'POST' : 'GET'),
      headers: { 'content-type': 'application/json', 'x-drishti-token': this.settings.token },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      throw: false,
    });
    if (r.status >= 400) throw new Error(`${r.status}: ${r.text.slice(0, 200)}`);
    return r.json;
  }

  async ask(text) {
    try {
      const r = await this.api('/api/ask', { text, source: 'obsidian' });
      if (r.job_id) { new Notice(`Drishti: ${r.answer}`, 6000); this.watch(r.job_id); }
      else new AnswerModal(this, r).open();
    } catch (e) { new Notice(`Drishti unreachable: ${e.message}`, 8000); }
  }

  async pickSkill() {
    let skills;
    try { skills = await this.api('/api/skills'); } catch (e) { return new Notice(`Drishti unreachable: ${e.message}`); }
    new SkillPicker(this, skills).open();
  }

  watch(jobId) {
    const timer = window.setInterval(async () => {
      try {
        const j = await this.api(`/api/jobs/${jobId}`);
        if (['queued', 'running'].includes(j.status)) return;
        window.clearInterval(timer);
        new Notice(`Drishti job ${jobId} ${j.status}${j.summary ? ': ' + j.summary.slice(0, 140) : ''}`, 10000);
        if (this.settings.openReports && j.report) {
          const f = this.app.vault.getAbstractFileByPath(j.report);
          if (f) this.app.workspace.getLeaf('tab').openFile(f);
        }
      } catch (e) { /* bridge restart: keep polling */ }
    }, 5000);
    this.registerInterval(timer);
  }

  async showJobs() {
    const jobs = await this.api('/api/jobs?limit=15');
    const m = new Modal(this.app);
    m.titleEl.setText('Drishti jobs');
    jobs.forEach(j => {
      const row = m.contentEl.createDiv({ cls: 'drishti-job' });
      row.createEl('b', { text: `${j.status} · ${j.skill ? '/' + j.skill : (j.prompt || '').slice(0, 60)}` });
      row.createDiv({ text: `${j.id} · ${j.agent} · ${j.source}${j.summary ? ' · ' + j.summary.slice(0, 120) : ''}` });
      if (j.report) row.onclick = () => { const f = this.app.vault.getAbstractFileByPath(j.report); if (f) { m.close(); this.app.workspace.getLeaf('tab').openFile(f); } };
      row.style.cssText = 'padding:6px 0;border-bottom:1px solid var(--background-modifier-border);cursor:pointer';
    });
    m.open();
  }

  async saveSettings() { await this.saveData(this.settings); }
};

class AskModal extends Modal {
  constructor(plugin, suffix) { super(plugin.app); this.plugin = plugin; this.suffix = suffix; }
  onOpen() {
    this.titleEl.setText('Ask Drishti');
    const ta = this.contentEl.createEl('textarea', { attr: { rows: 5, placeholder: 'Ask, /skill args, @antigravity …, !force agent' } });
    ta.style.width = '100%';
    const hint = this.contentEl.createDiv({ text: this.suffix ? 'Selection / note will be attached as context.' : 'Enter to send · Shift+Enter for newline' });
    hint.style.cssText = 'color:var(--text-muted);font-size:12px;margin:6px 0';
    const go = () => { const v = ta.value.trim(); if (!v) return; this.close(); this.plugin.ask(v + (this.suffix || '')); };
    ta.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); go(); } });
    new Setting(this.contentEl).addButton(b => b.setButtonText('Send').setCta().onClick(go));
    setTimeout(() => ta.focus(), 30);
  }
  onClose() { this.contentEl.empty(); }
}

class AnswerModal extends Modal {
  constructor(plugin, r) { super(plugin.app); this.plugin = plugin; this.r = r; }
  onOpen() {
    this.titleEl.setText(`Drishti · tier ${this.r.tier}`);
    const box = this.contentEl.createDiv();
    MarkdownRenderer.render(this.app, this.r.answer, box, '', this.plugin);
    new Setting(this.contentEl).addButton(b => b.setButtonText('Insert at cursor').onClick(() => {
      const v = this.app.workspace.getActiveViewOfType(MarkdownView);
      if (v) v.editor.replaceSelection(this.r.answer);
      this.close();
    }));
  }
  onClose() { this.contentEl.empty(); }
}

class SkillPicker extends FuzzySuggestModal {
  constructor(plugin, skills) { super(plugin.app); this.plugin = plugin; this.skills = skills; this.setPlaceholder('Run a Drishti skill…'); }
  getItems() { return this.skills; }
  getItemText(s) { return `${s.name} — ${s.description.slice(0, 90)}`; }
  onChooseItem(s) {
    const m = new Modal(this.app);
    m.titleEl.setText(`/${s.name}`);
    m.contentEl.createDiv({ text: s.description }).style.cssText = 'color:var(--text-muted);margin-bottom:8px';
    let args = '';
    new Setting(m.contentEl).setName('Arguments').setDesc(s.inputs || '').addText(t => t.onChange(v => (args = v)));
    new Setting(m.contentEl).addButton(b => b.setButtonText('Run').setCta().onClick(async () => {
      m.close();
      try {
        const r = await this.plugin.api(`/api/skills/${s.name}/run`, { args, source: 'obsidian' });
        new Notice(`Drishti: /${s.name} started on ${r.agent} (job ${r.job_id})`);
        this.plugin.watch(r.job_id);
      } catch (e) { new Notice(`Drishti: ${e.message}`); }
    }));
    m.open();
  }
}

class DrishtiSettings extends PluginSettingTab {
  constructor(app, plugin) { super(app, plugin); this.plugin = plugin; }
  display() {
    const el = this.containerEl; el.empty();
    new Setting(el).setName('Bridge URL').addText(t => t.setValue(this.plugin.settings.bridgeUrl).onChange(async v => { this.plugin.settings.bridgeUrl = v; await this.plugin.saveSettings(); }));
    new Setting(el).setName('Auth token').setDesc('Same as system.auth_token in config.yaml (blank if unset)')
      .addText(t => t.setValue(this.plugin.settings.token).onChange(async v => { this.plugin.settings.token = v; await this.plugin.saveSettings(); }));
    new Setting(el).setName('Open reports when jobs finish').addToggle(t => t.setValue(this.plugin.settings.openReports).onChange(async v => { this.plugin.settings.openReports = v; await this.plugin.saveSettings(); }));
  }
}
