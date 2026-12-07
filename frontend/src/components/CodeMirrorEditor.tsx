import { useEffect, useRef } from "react";
import { EditorState, type Extension } from "@codemirror/state";
import { EditorView, lineNumbers } from "@codemirror/view";
import { basicSetup } from "codemirror";
import { python } from "@codemirror/lang-python";
import { oneDark } from "@codemirror/theme-one-dark";

/**
 * CodeMirror 6 with Python highlighting, for reading and editing policy
 * scripts. Read-only is the common case: an installed policy cannot be
 * edited, and the engine's own script corpus is mostly there to be read.
 */
export function CodeMirrorEditor({
  value,
  onChange,
  readOnly = false,
  label,
  className = "",
}: {
  value: string;
  onChange?: (value: string) => void;
  readOnly?: boolean;
  label: string;
  className?: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView>(null);
  // Held in a ref so changing the handler never rebuilds the editor, which
  // would drop the cursor and the undo history mid-edit.
  const emit = useRef(onChange);
  emit.current = onChange;

  useEffect(() => {
    if (!host.current) return;
    const extensions: Extension[] = [
      readOnly ? [lineNumbers(), EditorView.lineWrapping] : basicSetup,
      python(),
      oneDark,
      EditorView.contentAttributes.of({ "aria-label": label }),
    ];
    if (readOnly) {
      extensions.push(EditorState.readOnly.of(true));
      extensions.push(EditorView.editable.of(false));
    } else {
      extensions.push(
        EditorView.updateListener.of((update) => {
          if (update.docChanged) emit.current?.(update.state.doc.toString());
        }),
      );
    }
    const editor = new EditorView({
      state: EditorState.create({ doc: value, extensions }),
      parent: host.current,
    });
    view.current = editor;
    return () => {
      editor.destroy();
      view.current = null;
    };
    // `value` seeds the document; later changes are dispatched below so that
    // typing does not tear down the editor.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [readOnly, label]);

  useEffect(() => {
    const editor = view.current;
    if (!editor) return;
    const current = editor.state.doc.toString();
    if (current === value) return;
    editor.dispatch({
      changes: { from: 0, to: current.length, insert: value },
    });
  }, [value]);

  return <div ref={host} className={`code-editor ${className}`} />;
}
