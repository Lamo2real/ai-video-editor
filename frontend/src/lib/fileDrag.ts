import { useEffect, useRef, useState } from "react";

export const isVideoFile = (f: { type: string; name?: string }) =>
  f.type.startsWith("video/") || /\.(mov|mp4|m4v|webm)$/i.test(f.name ?? "");

/** What is being dragged over the window, read from the drag itself. Browsers only tell the
 *  number of items and their types while dragging, not names, so `videos` is a best guess. */
export type DragInfo = { count: number; videos: number };

export function readDrag(
  items: ArrayLike<{ kind: string; type: string }> | null | undefined,
): DragInfo {
  const files = items ? Array.from(items).filter((i) => i.kind === "file") : [];
  // Some systems hide the type while dragging (empty string): count those as videos and check on drop.
  const videos = files.filter(
    (i) => !i.type || isVideoFile({ type: i.type }),
  ).length;
  return { count: files.length, videos };
}

const hasFiles = (e: DragEvent) =>
  Boolean(e.dataTransfer?.types.includes("Files"));

/** Where the person's files come from, in their own system's words. */
export function fileSourceName(
  ua = typeof navigator === "undefined" ? "" : navigator.userAgent,
): string {
  if (/iPhone|iPad|Android/i.test(ua)) return "";
  if (/Mac/i.test(ua)) return "Finder";
  if (/Windows/i.test(ua)) return "File Explorer";
  return "your file manager";
}

/** Files dragged from outside the app (a folder, the desktop) anywhere over the window.
 *  `onDrop` gets the files when they are let go anywhere, so the whole page is the drop target. */
export function useWindowFileDrop(
  onDrop: ((files: FileList) => void) | null,
): DragInfo | null {
  const [drag, setDrag] = useState<DragInfo | null>(null);
  const depth = useRef(0);
  const handler = useRef(onDrop);
  handler.current = onDrop;
  const enabled = onDrop !== null;

  useEffect(() => {
    if (!enabled) return;
    const enter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth.current += 1;
      setDrag(readDrag(e.dataTransfer?.items));
    };
    const over = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
    };
    // enter and leave fire for every element crossed, so only the outermost leave ends the drag.
    const leave = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      depth.current = Math.max(0, depth.current - 1);
      if (depth.current === 0) setDrag(null);
    };
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth.current = 0;
      setDrag(null);
      if (e.dataTransfer?.files.length) handler.current?.(e.dataTransfer.files);
    };
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
      depth.current = 0;
      setDrag(null);
    };
  }, [enabled]);

  return drag;
}

/** Stops a file dropped by mistake anywhere in the app from opening in the tab and leaving the app. */
export function useNoStrayFileDrops() {
  useEffect(() => {
    const stop = (e: DragEvent) => {
      if (hasFiles(e) && !e.defaultPrevented) {
        e.preventDefault();
        if (e.type === "dragover" && e.dataTransfer)
          e.dataTransfer.dropEffect = "none";
      }
    };
    window.addEventListener("dragover", stop);
    window.addEventListener("drop", stop);
    return () => {
      window.removeEventListener("dragover", stop);
      window.removeEventListener("drop", stop);
    };
  }, []);
}
