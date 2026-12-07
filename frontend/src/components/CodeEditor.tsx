import { lazy, Suspense } from "react";
import type { ComponentProps } from "react";
import type { CodeMirrorEditor } from "./CodeMirrorEditor";

/**
 * CodeMirror is about half the weight of the rest of the app, and only the
 * policy pages need it, so it loads on demand.
 */
const Editor = lazy(() =>
  import("./CodeMirrorEditor").then((m) => ({ default: m.CodeMirrorEditor })),
);

export function CodeEditor(props: ComponentProps<typeof CodeMirrorEditor>) {
  return (
    <Suspense
      fallback={
        <div className="code-editor code-editor-loading">
          Loading the editor…
        </div>
      }
    >
      <Editor {...props} />
    </Suspense>
  );
}
