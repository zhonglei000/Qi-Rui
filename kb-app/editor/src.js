import { redo, undo } from "@codemirror/commands";
import { markdown } from "@codemirror/lang-markdown";
import { EditorState, StateEffect } from "@codemirror/state";
import { Decoration, EditorView, ViewPlugin, WidgetType } from "@codemirror/view";
import { basicSetup } from "codemirror";

const setEditorMode = StateEffect.define();

class ListMarkerWidget extends WidgetType {
  constructor(label) { super(); this.label = label; }
  eq(other) { return other.label === this.label; }
  toDOM() {
    const span = document.createElement("span");
    span.className = "cm-md-list-marker";
    span.textContent = this.label;
    return span;
  }
}

function markdownImageUrl(raw) {
  const src = String(raw || "").trim();
  const attachment = src.indexOf("99-attachments/");
  if (attachment >= 0) return "/a/" + src.slice(attachment);
  if (/^https?:\/\//i.test(src)) return src;
  if (/^\/(?!\/)/.test(src) || /^\.\.?\//.test(src)) return src;
  return "";
}

class MarkdownImageWidget extends WidgetType {
  constructor(src, alt) { super(); this.src = src; this.alt = alt || "图片"; }
  eq(other) { return other.src === this.src && other.alt === this.alt; }
  toDOM() {
    const img = document.createElement("img");
    img.className = "cm-md-image";
    img.src = this.src;
    img.alt = this.alt;
    img.title = this.alt;
    img.loading = "eager";
    img.decoding = "async";
    img.referrerPolicy = "no-referrer";
    img.draggable = false;
    return img;
  }
  ignoreEvent() { return false; }
}

function addMark(ranges, from, to, className) {
  if (to > from) ranges.push(Decoration.mark({ class: className }).range(from, to));
}

function hideSyntax(ranges, from, to) {
  if (to > from) ranges.push(Decoration.replace({}).range(from, to));
}

function addInlineDecorations(line, lineFrom, active, ranges, renderImages) {
  const text = line;
  const protectedRanges = [];
  const literalRanges = [];
  const markTokens = [];

  let match;
  const imagePattern = /!\[([^\]\n]*)\]\(([^)\n]+)\)/g;
  while ((match = imagePattern.exec(text))) {
    const start = match.index, end = start + match[0].length;
    protectedRanges.push([start, end]);
    literalRanges.push([start, end]);
    const src = markdownImageUrl(match[2]);
    if (renderImages && !active && src) {
      ranges.push(Decoration.replace({ widget: new MarkdownImageWidget(src, match[1]) })
        .range(lineFrom + start, lineFrom + end));
    }
  }

  const linkPattern = /\[([^\]\n]+)\]\(([^)\n]+)\)/g;
  while ((match = linkPattern.exec(text))) {
    const start = match.index;
    const labelStart = start + 1;
    const labelEnd = labelStart + match[1].length;
    const end = start + match[0].length;
    protectedRanges.push([start, end]);
    literalRanges.push([start, end]);
    markTokens.push({ from: labelStart, to: labelEnd, className: "cm-md-link" });
    if (!active) {
      hideSyntax(ranges, lineFrom + start, lineFrom + labelStart);
      hideSyntax(ranges, lineFrom + labelEnd, lineFrom + end);
    }
  }

  const codePattern = /`([^`\n]+)`/g;
  while ((match = codePattern.exec(text))) {
    const start = match.index, end = start + match[0].length;
    if (protectedRanges.some(([a, b]) => start < b && end > a)) continue;
    protectedRanges.push([start, end]);
    literalRanges.push([start, end]);
    markTokens.push({ from: start + 1, to: end - 1, className: "cm-md-inline-code" });
    if (!active) {
      hideSyntax(ranges, lineFrom + start, lineFrom + start + 1);
      hideSyntax(ranges, lineFrom + end - 1, lineFrom + end);
    }
  }

  const patterns = [
    { re: /(\*\*|__)(.+?)\1/g, cls: "cm-md-strong", edge: 2 },
    { re: /~~(.+?)~~/g, cls: "cm-md-strike", edge: 2 },
    { re: /\*([^*\n]+)\*/g, cls: "cm-md-emphasis", edge: 1 },
    { re: /_([^_\n]+)_/g, cls: "cm-md-emphasis", edge: 1 },
  ];
  for (const pattern of patterns) {
    pattern.re.lastIndex = 0;
    while ((match = pattern.re.exec(text))) {
      const start = match.index, end = start + match[0].length;
      if (protectedRanges.some(([a, b]) => start < b && end > a)) continue;
      protectedRanges.push([start, end]);
      markTokens.push({ from: start + pattern.edge, to: end - pattern.edge, className: pattern.cls });
      if (!active) {
        hideSyntax(ranges, lineFrom + start, lineFrom + start + pattern.edge);
        hideSyntax(ranges, lineFrom + end - pattern.edge, lineFrom + end);
      }
    }
  }

  // 高亮使用独立标记层，允许与粗体/斜体叠加，但不解释链接地址和行内代码。
  const highlightPattern = /(^|[^=])==([^=\n]+)==(?![=])/g;
  while ((match = highlightPattern.exec(text))) {
    const start = match.index + match[1].length;
    const end = start + match[0].length - match[1].length;
    if (literalRanges.some(([a, b]) => start < b && end > a)) continue;
    markTokens.push({ from: start + 2, to: end - 2, className: "cm-md-highlight" });
    if (!active) {
      hideSyntax(ranges, lineFrom + start, lineFrom + start + 2);
      hideSyntax(ranges, lineFrom + end - 2, lineFrom + end);
    }
  }

  for (const token of markTokens) {
    addMark(ranges, lineFrom + token.from, lineFrom + token.to, token.className);
  }
}

function buildLiveDecorations(view, mode) {
  const rich = mode === "live";
  const renderImages = rich || mode === "split";
  if (!renderImages) return Decoration.none;
  const doc = view.state.doc;
  const selection = view.state.selection.main;
  const activeFrom = doc.lineAt(selection.from).number;
  const activeTo = doc.lineAt(selection.to).number;
  const activeLine = (number) => number >= activeFrom && number <= activeTo;
  const ranges = [];
  let fence = null;
  let fenceStart = 0;
  let codeBlocks = [];
  let block = null;

  for (let number = 1; number <= doc.lines; number += 1) {
    const line = doc.line(number);
    const text = line.text;
    const fenceMatch = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(text);
    if (!fence && fenceMatch) {
      fence = { char: fenceMatch[1][0], size: fenceMatch[1].length };
      fenceStart = number;
      block = { start: number, end: doc.lines };
      if (rich) ranges.push(Decoration.line({ class: "cm-md-code-fence" }).range(line.from));
      continue;
    }
    if (fence) {
      const close = new RegExp("^ {0,3}" + (fence.char === "`" ? "`" : "~") + "{" + fence.size + ",}\\s*$").test(text);
      if (close) {
        if (rich) ranges.push(Decoration.line({ class: "cm-md-code-fence" }).range(line.from));
        block.end = number;
        codeBlocks.push(block);
        fence = null;
        block = null;
      } else {
        if (rich) ranges.push(Decoration.line({ class: "cm-md-code-line" }).range(line.from));
      }
      continue;
    }

    let contentFrom = line.from;
    if (rich) {
      const heading = /^( {0,3})(#{1,6})(?:\s+|$)/.exec(text);
      if (heading) {
        const level = heading[2].length;
        ranges.push(Decoration.line({ class: "cm-md-heading cm-md-h" + level }).range(line.from));
        contentFrom += heading[0].length;
        if (!activeLine(number)) hideSyntax(ranges, line.from, contentFrom);
      } else if (/^( {0,3})(---+|\*\*\*+|___+)\s*$/.test(text)) {
        ranges.push(Decoration.line({ class: "cm-md-hr-line" }).range(line.from));
        if (!activeLine(number)) hideSyntax(ranges, line.from, line.to);
        continue;
      } else {
        const quote = /^( {0,3}>\s?)+/.exec(text);
        if (quote) {
          ranges.push(Decoration.line({ class: "cm-md-quote" }).range(line.from));
          contentFrom += quote[0].length;
          if (!activeLine(number)) hideSyntax(ranges, line.from, contentFrom);
        } else {
          const list = /^(\s*)(?:[-+*]|\d+[.)])\s+/.exec(text);
          if (list) {
            ranges.push(Decoration.line({ class: "cm-md-list" }).range(line.from));
            contentFrom += list[0].length;
            if (!activeLine(number)) {
              const marker = /(?:[-+*]|\d+[.)])/.exec(list[0]);
              const markerFrom = line.from + list[1].length;
              const label = marker && /^\d/.test(marker[0]) ? marker[0] : "•";
              if (marker) ranges.push(Decoration.replace({ widget: new ListMarkerWidget(label) })
                .range(markerFrom, markerFrom + marker[0].length));
              const spacesFrom = markerFrom + (marker ? marker[0].length : 0);
              if (contentFrom > spacesFrom) hideSyntax(ranges, spacesFrom, contentFrom);
            }
          }
        }
      }
    }
    addInlineDecorations(text.slice(contentFrom - line.from), contentFrom, activeLine(number), ranges, renderImages);
  }

  if (fence && block) {
    block.end = doc.lines;
    codeBlocks.push(block);
  }
  // 未闭合代码块没有结束 fence；其开始标记仍可在活动行编辑，其余位置隐藏。
  for (const item of rich ? codeBlocks : []) {
    const active = activeFrom <= item.end && activeTo >= item.start;
    if (active) continue;
    const opening = doc.line(item.start);
    hideSyntax(ranges, opening.from, opening.to);
    if (item.end !== doc.lines) {
      const closing = doc.line(item.end);
      hideSyntax(ranges, closing.from, closing.to);
    }
  }
  return Decoration.set(ranges, true);
}

const livePreviewExtension = ViewPlugin.fromClass(class {
  constructor(view) {
    this.mode = "live";
    this.decorations = buildLiveDecorations(view, this.mode);
  }
  update(update) {
    let changedMode = false;
    for (const effect of update.effects) {
      if (effect.is(setEditorMode)) {
        this.mode = effect.value;
        changedMode = true;
      }
    }
    if (changedMode || update.docChanged || update.selectionSet || update.viewportChanged) {
      this.decorations = buildLiveDecorations(update.view, this.mode);
    }
  }
}, { decorations: (plugin) => plugin.decorations });

export function createMarkdownEditor(parent, doc, onChange) {
  let resetting = false;
  const extensions = [
    basicSetup,
    markdown(),
    livePreviewExtension,
    EditorView.lineWrapping,
    EditorView.contentAttributes.of({
      "aria-label": "Markdown 正文",
      spellcheck: "false",
    }),
    EditorView.updateListener.of((update) => {
      if (update.docChanged && !resetting) onChange();
    }),
  ];
  const createState = (text) => EditorState.create({ doc: text, extensions });
  const view = new EditorView({ state: createState(doc), parent });
  return {
    view,
    reset(text) {
      const value = String(text ?? "");
      if (value === view.state.doc.toString()) return;
      resetting = true;
      try {
        view.dispatch({
          changes: { from: 0, to: view.state.doc.length, insert: value },
          selection: { anchor: 0 },
        });
      } finally {
        resetting = false;
      }
    },
    setMode(mode) { view.dispatch({ effects: setEditorMode.of(mode) }); },
    select(anchor, head) {
      view.dispatch({ selection: { anchor, head }, scrollIntoView: true });
    },
    undo() { return undo(view); },
    redo() { return redo(view); },
  };
}
