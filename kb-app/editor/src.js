import { redo, undo } from "@codemirror/commands";
import { markdown } from "@codemirror/lang-markdown";
import { EditorState } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import { basicSetup } from "codemirror";

export function createMarkdownEditor(parent, doc, onChange) {
  const extensions = [
    basicSetup,
    markdown(),
    EditorView.lineWrapping,
    EditorView.contentAttributes.of({
      "aria-label": "Markdown 正文",
      spellcheck: "false",
    }),
    EditorView.updateListener.of((update) => {
      if (update.docChanged) onChange();
    }),
  ];
  const createState = (text) => EditorState.create({ doc: text, extensions });
  const view = new EditorView({ state: createState(doc), parent });
  return {
    view,
    reset(text) { view.setState(createState(text)); },
    select(anchor, head) {
      view.dispatch({ selection: { anchor, head }, scrollIntoView: true });
    },
    undo() { return undo(view); },
    redo() { return redo(view); },
  };
}
