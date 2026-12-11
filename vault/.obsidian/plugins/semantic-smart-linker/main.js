const fs = require("fs/promises");
const path = require("path");
const {
  App,
  FileSystemAdapter,
  ItemView,
  Notice,
  Plugin,
  PluginSettingTab,
  Setting,
} = require("obsidian");

const VIEW_TYPE = "semantic-smart-linker-view";
const GENERATED_START = "<!-- semantic-smart-links:start -->";
const GENERATED_END = "<!-- semantic-smart-links:end -->";

const DEFAULT_SETTINGS = {
  threshold: 0.84,
  maxLinks: 10,
  liveUpdate: false,
  fallbackClosest: true,
  noteRoot: "",
  embeddingDir: ".smart-env/smart_sources",
  embeddingModel: "TaylorAI/bge-micro-v2",
  applyOnLoad: false,
};

class SemanticSmartLinkerView extends ItemView {
  constructor(leaf, plugin) {
    super(leaf);
    this.plugin = plugin;
    this.debouncedApply = null;
  }

  getViewType() {
    return VIEW_TYPE;
  }

  getDisplayText() {
    return "Semantic Smart Linker";
  }

  getIcon() {
    return "waypoints";
  }

  async onOpen() {
    this.render();
  }

  async render() {
    const { contentEl } = this;
    contentEl.empty();
    contentEl.addClass("semantic-smart-linker-view");

    const title = contentEl.createEl("h2", { text: "Semantic Smart Linker" });
    title.style.marginTop = "0";

    const thresholdRow = contentEl.createDiv({ cls: "ssl-row" });
    thresholdRow.createEl("label", { text: "Threshold" });
    const thresholdValue = thresholdRow.createSpan({
      text: this.plugin.settings.threshold.toFixed(2),
      cls: "ssl-value",
    });
    const thresholdSlider = thresholdRow.createEl("input", {
      type: "range",
      attr: { min: "0", max: "1", step: "0.01" },
    });
    thresholdSlider.value = String(this.plugin.settings.threshold);
    thresholdSlider.style.display = "block";
    thresholdSlider.style.width = "100%";

    thresholdSlider.addEventListener("input", async () => {
      this.plugin.settings.threshold = Number(thresholdSlider.value);
      thresholdValue.setText(this.plugin.settings.threshold.toFixed(2));
      await this.plugin.saveSettings();
      if (this.plugin.settings.liveUpdate) {
        window.clearTimeout(this.debouncedApply);
        this.debouncedApply = window.setTimeout(() => {
          this.plugin.applySemanticLinks();
        }, 500);
      }
    });

    new Setting(contentEl)
      .setName("Max links per note")
      .addSlider((slider) => {
        slider
          .setLimits(1, 25, 1)
          .setValue(this.plugin.settings.maxLinks)
          .setDynamicTooltip()
          .onChange(async (value) => {
            this.plugin.settings.maxLinks = value;
            await this.plugin.saveSettings();
            if (this.plugin.settings.liveUpdate) {
              this.plugin.applySemanticLinks();
            }
          });
      });

    new Setting(contentEl)
      .setName("Live update")
      .setDesc("Reapply generated semantic links when the slider changes.")
      .addToggle((toggle) =>
        toggle.setValue(this.plugin.settings.liveUpdate).onChange(async (value) => {
          this.plugin.settings.liveUpdate = value;
          await this.plugin.saveSettings();
        })
      );

    const actions = contentEl.createDiv({ cls: "ssl-actions" });
    const rebuildButton = actions.createEl("button", { text: "Rebuild Cache" });
    rebuildButton.addEventListener("click", async () => {
      await this.plugin.rebuildCache(true);
      this.render();
    });

    const applyButton = actions.createEl("button", { text: "Apply Links" });
    applyButton.addEventListener("click", async () => {
      await this.plugin.applySemanticLinks();
      this.render();
    });

    const clearButton = actions.createEl("button", { text: "Clear Generated Links" });
    clearButton.addEventListener("click", async () => {
      await this.plugin.clearSemanticLinks();
      this.render();
    });

    const stats = contentEl.createDiv({ cls: "ssl-stats" });
    stats.setText(this.plugin.describeCache());
  }
}

class SemanticSmartLinkerSettingTab extends PluginSettingTab {
  constructor(app, plugin) {
    super(app, plugin);
    this.plugin = plugin;
  }

  display() {
    const { containerEl } = this;
    containerEl.empty();

    new Setting(containerEl)
      .setName("Note root")
      .setDesc("Only notes under this folder are rewritten. Leave empty for the whole vault.")
      .addText((text) =>
        text.setValue(this.plugin.settings.noteRoot).onChange(async (value) => {
          this.plugin.settings.noteRoot = value.trim();
          await this.plugin.saveSettings();
          this.plugin.invalidateCache();
        })
      );

    new Setting(containerEl)
      .setName("Embedding directory")
      .setDesc("Vault-relative directory containing Smart Connections .ajson files.")
      .addText((text) =>
        text.setValue(this.plugin.settings.embeddingDir).onChange(async (value) => {
          this.plugin.settings.embeddingDir = value.trim();
          await this.plugin.saveSettings();
          this.plugin.invalidateCache();
        })
      );

    new Setting(containerEl)
      .setName("Embedding model key")
      .setDesc("Embedding model stored in Smart Connections data.")
      .addText((text) =>
        text.setValue(this.plugin.settings.embeddingModel).onChange(async (value) => {
          this.plugin.settings.embeddingModel = value.trim();
          await this.plugin.saveSettings();
          this.plugin.invalidateCache();
        })
      );

    new Setting(containerEl)
      .setName("Apply on load")
      .setDesc("Reapply semantic links automatically when Obsidian loads this plugin.")
      .addToggle((toggle) =>
        toggle.setValue(this.plugin.settings.applyOnLoad).onChange(async (value) => {
          this.plugin.settings.applyOnLoad = value;
          await this.plugin.saveSettings();
        })
      );
  }
}

module.exports = class SemanticSmartLinkerPlugin extends Plugin {
  async onload() {
    await this.loadSettings();
    this.cache = null;
    this.isApplying = false;

    this.registerView(VIEW_TYPE, (leaf) => new SemanticSmartLinkerView(leaf, this));
    this.addSettingTab(new SemanticSmartLinkerSettingTab(this.app, this));

    this.addCommand({
      id: "open-semantic-smart-linker",
      name: "Open semantic smart linker panel",
      callback: () => this.activateView(),
    });

    this.addCommand({
      id: "apply-semantic-smart-links",
      name: "Apply semantic smart links",
      callback: () => this.applySemanticLinks(),
    });

    this.addCommand({
      id: "rebuild-semantic-smart-link-cache",
      name: "Rebuild semantic smart link cache",
      callback: () => this.rebuildCache(true),
    });

    this.registerEvent(this.app.vault.on("rename", () => this.invalidateCache()));
    this.registerEvent(this.app.vault.on("delete", () => this.invalidateCache()));
    this.registerEvent(this.app.vault.on("create", () => this.invalidateCache()));

    if (this.settings.applyOnLoad) {
      this.applySemanticLinks();
    }
  }

  onunload() {
    this.app.workspace.detachLeavesOfType(VIEW_TYPE);
  }

  async activateView() {
    let leaf = this.app.workspace.getLeavesOfType(VIEW_TYPE)[0];
    if (!leaf) {
      leaf = this.app.workspace.getRightLeaf(false);
      await leaf.setViewState({ type: VIEW_TYPE, active: true });
    }
    this.app.workspace.revealLeaf(leaf);
  }

  invalidateCache() {
    this.cache = null;
  }

  async loadSettings() {
    this.settings = Object.assign({}, DEFAULT_SETTINGS, await this.loadData());
  }

  async saveSettings() {
    await this.saveData(this.settings);
  }

  getBasePath() {
    const adapter = this.app.vault.adapter;
    if (!(adapter instanceof FileSystemAdapter)) {
      throw new Error("Semantic Smart Linker requires the desktop file system adapter.");
    }
    return adapter.getBasePath();
  }

  noteFiles() {
    const root = this.settings.noteRoot.replace(/\/+$/, "");
    const files = this.app.vault.getMarkdownFiles();
    if (!root) {
      return files;
    }
    const prefix = root + "/";
    return files.filter((file) => file.path.startsWith(prefix));
  }

  describeCache() {
    if (!this.cache) {
      return "Cache not built yet.";
    }
    const { items, unmatchedPaths, duplicateBasenames } = this.cache;
    return [
      `Resolved notes: ${items.length}`,
      `Unmatched embedding paths: ${unmatchedPaths.length}`,
      `Duplicate basenames in scope: ${duplicateBasenames}`,
      `Threshold: ${this.settings.threshold.toFixed(2)}`,
      `Max links: ${this.settings.maxLinks}`,
    ].join("\n");
  }

  remapLegacyPath(legacyPath) {
    const match = /^Conversations\/(\d{4})-(\d{2})\/(.+)\.md$/i.exec(legacyPath);
    if (!match) {
      return null;
    }
    const [, year, month, name] = match;
    return `${this.settings.noteRoot}/${year}/${month}/${name}.md`;
  }

  normalizeStem(filePath) {
    return filePath.replace(/\\/g, "/").split("/").pop().replace(/\.md$/i, "");
  }

  resolveFileForEmbedding(legacyPath, noteIndex) {
    const exact = noteIndex.byPath.get(legacyPath);
    if (exact) {
      return exact;
    }

    const remapped = this.remapLegacyPath(legacyPath);
    if (remapped && noteIndex.byPath.get(remapped)) {
      return noteIndex.byPath.get(remapped);
    }

    const stem = this.normalizeStem(legacyPath);
    const matches = noteIndex.byStem.get(stem) || [];
    if (matches.length === 1) {
      return matches[0];
    }

    return null;
  }

  buildNoteIndex() {
    const byPath = new Map();
    const byStem = new Map();
    let duplicateBasenames = 0;

    for (const file of this.noteFiles()) {
      byPath.set(file.path, file);
      const stem = this.normalizeStem(file.path);
      const current = byStem.get(stem) || [];
      if (current.length === 1) {
        duplicateBasenames += 1;
      }
      current.push(file);
      byStem.set(stem, current);
    }

    return { byPath, byStem, duplicateBasenames };
  }

  async readEmbeddingDims() {
    const basePath = this.getBasePath();
    const modelsPath = path.join(basePath, ".smart-env", "embedding_models", "embedding_models.ajson");
    const text = await fs.readFile(modelsPath, "utf8");
    let dims = 0;
    for (const line of text.split(/\r?\n/)) {
      const trimmed = line.trim().replace(/,$/, "");
      if (!trimmed.startsWith('"embedding_models:')) {
        continue;
      }
      try {
        const entry = Object.values(JSON.parse(`{${trimmed}}`))[0];
        if (entry && entry.model_key === this.settings.embeddingModel && entry.dims) {
          dims = entry.dims;
        }
      } catch (error) {
        continue;
      }
    }
    if (!dims) {
      throw new Error(`No dims found for embedding model ${this.settings.embeddingModel}.`);
    }
    return dims;
  }

  // Smart Connections >= the shard format: smart_sources.ajson holds metadata and
  // points at {file, file_i} inside a sibling flat float32 blob per model.
  async readShardVectors() {
    const basePath = this.getBasePath();
    const root = path.join(basePath, this.settings.embeddingDir);
    const dims = await this.readEmbeddingDims();
    const ajsonNames = (await fs.readdir(root)).filter((name) => name.endsWith(".ajson")).sort();

    const pointers = new Map();
    for (const name of ajsonNames) {
      const text = await fs.readFile(path.join(root, name), "utf8");
      for (const line of text.split(/\r?\n/)) {
        const parsed = this.parseEmbeddingLine(line);
        if (!parsed || !parsed.path) {
          continue;
        }
        const slots = (parsed.embedding && parsed.embedding.default) || {};
        const slot = Object.values(slots)[0];
        if (!slot || !slot.file || typeof slot.file_i !== "number") {
          continue;
        }
        // ajson is an append log: the last entry for a path wins.
        pointers.set(parsed.path, slot);
      }
    }

    const shards = new Map();
    const out = [];
    for (const [notePath, slot] of pointers) {
      let buffer = shards.get(slot.file);
      if (!buffer) {
        buffer = await fs.readFile(path.join(root, slot.file));
        shards.set(slot.file, buffer);
      }
      const start = slot.file_i * dims * 4;
      if (start + dims * 4 > buffer.length) {
        continue;
      }
      const vec = new Array(dims);
      for (let i = 0; i < dims; i += 1) {
        vec[i] = buffer.readFloatLE(start + i * 4);
      }
      out.push({ path: notePath, vec });
    }
    return out;
  }

  parseEmbeddingLine(line) {
    const trimmed = line.trim().replace(/,$/, "");
    if (!trimmed.startsWith('"smart_sources:')) {
      return null;
    }
    try {
      const obj = JSON.parse(`{${trimmed}}`);
      const onlyValue = Object.values(obj)[0];
      return onlyValue || null;
    } catch (error) {
      return null;
    }
  }

  cosine(a, b, normA, normB) {
    let dot = 0;
    for (let i = 0; i < a.length; i += 1) {
      dot += a[i] * b[i];
    }
    return dot / (normA * normB || 1);
  }

  async rebuildCache(forceNotice = false) {
    const started = Date.now();
    if (forceNotice) {
      new Notice("Rebuilding semantic smart link cache...");
    }

    const noteIndex = this.buildNoteIndex();
    const embeddings = await this.readShardVectors();

    const items = [];
    const unmatchedPaths = [];
    const seenPaths = new Set();

    for (const { path: legacyPath, vec: vector } of embeddings) {
      const file = this.resolveFileForEmbedding(legacyPath, noteIndex);
      if (!file) {
        unmatchedPaths.push(legacyPath);
        continue;
      }
      if (seenPaths.has(file.path)) {
        continue;
      }

      const values = Float32Array.from(vector);
      let norm = 0;
      for (const value of values) {
        norm += value * value;
      }
      norm = Math.sqrt(norm) || 1;

      items.push({ file, vector: values, norm });
      seenPaths.add(file.path);
    }

    const neighbors = Array.from({ length: items.length }, () => []);
    for (let i = 0; i < items.length; i += 1) {
      for (let j = i + 1; j < items.length; j += 1) {
        const score = this.cosine(
          items[i].vector,
          items[j].vector,
          items[i].norm,
          items[j].norm
        );
        neighbors[i].push({ index: j, score });
        neighbors[j].push({ index: i, score });
      }
    }
    for (const list of neighbors) {
      list.sort((a, b) => b.score - a.score);
    }

    this.cache = {
      items,
      neighbors,
      unmatchedPaths,
      duplicateBasenames: noteIndex.duplicateBasenames,
      builtAt: new Date().toISOString(),
      ms: Date.now() - started,
    };

    new Notice(`Semantic cache ready: ${items.length} notes in ${this.cache.ms} ms.`);
    return this.cache;
  }

  linkTarget(file) {
    return file.path.replace(/\.md$/i, "");
  }

  buildGeneratedBlock(sourceFile, relatedFiles) {
    const lines = [
      GENERATED_START,
      "## Related",
      "",
      ...relatedFiles.map((file) => `- [[${this.linkTarget(file)}|${file.basename.replace(/\.md$/i, "")}]]`),
      "",
      GENERATED_END,
    ];
    return lines.join("\n");
  }

  stripGeneratedBlock(content) {
    const escapedStart = GENERATED_START.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const escapedEnd = GENERATED_END.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const re = new RegExp(`${escapedStart}[\\s\\S]*?${escapedEnd}\\n?`, "g");
    return content.replace(re, "").trimEnd();
  }

  async rewriteFile(file, relatedFiles) {
    const original = await this.app.vault.cachedRead(file);
    const clean = this.stripGeneratedBlock(original);
    const block = relatedFiles.length ? this.buildGeneratedBlock(file, relatedFiles) : "";
    const next = block ? `${clean}\n\n${block}\n` : `${clean}\n`;
    if (next === original) {
      return false;
    }
    await this.app.vault.modify(file, next);
    return true;
  }

  async applySemanticLinks() {
    if (this.isApplying) {
      new Notice("Semantic Smart Linker is already applying links.");
      return;
    }

    this.isApplying = true;
    try {
      const cache = this.cache || (await this.rebuildCache(false));
      const threshold = this.settings.threshold;
      const maxLinks = this.settings.maxLinks;
      let updated = 0;

      for (let i = 0; i < cache.items.length; i += 1) {
        const ranked = cache.neighbors[i]
          .filter((entry) => entry.score >= threshold)
          .slice(0, maxLinks);

        if (!ranked.length && this.settings.fallbackClosest && cache.neighbors[i][0]) {
          ranked.push(cache.neighbors[i][0]);
        }

        const relatedFiles = ranked.map((entry) => cache.items[entry.index].file);
        if (await this.rewriteFile(cache.items[i].file, relatedFiles)) {
          updated += 1;
        }
      }

      new Notice(`Semantic links applied: ${updated} note(s) updated.`);
    } catch (error) {
      console.error(error);
      new Notice(`Semantic Smart Linker failed: ${error.message}`);
    } finally {
      this.isApplying = false;
    }
  }

  async clearSemanticLinks() {
    let updated = 0;
    for (const file of this.noteFiles()) {
      if (await this.rewriteFile(file, [])) {
        updated += 1;
      }
    }
    new Notice(`Cleared generated semantic links from ${updated} note(s).`);
  }
};
