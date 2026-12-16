import { describe, expect, it } from "vitest";
import { fileSourceName, isVideoFile, readDrag } from "./fileDrag";

describe("file drag", () => {
  it("counts dragged files and which look like videos", () => {
    const items = [
      { kind: "file", type: "video/quicktime" },
      { kind: "file", type: "image/png" },
      { kind: "file", type: "" },
      { kind: "string", type: "text/plain" },
    ];
    expect(readDrag(items)).toEqual({ count: 3, videos: 2 });
    expect(readDrag(null)).toEqual({ count: 0, videos: 0 });
  });

  it("knows video files by type or name", () => {
    expect(isVideoFile({ type: "", name: "IMG_0001.MOV" })).toBe(true);
    expect(isVideoFile({ type: "image/jpeg", name: "a.jpg" })).toBe(false);
  });

  it("names the file manager the person uses", () => {
    expect(fileSourceName("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0)")).toBe(
      "Finder",
    );
    expect(fileSourceName("Mozilla/5.0 (Windows NT 10.0; Win64; x64)")).toBe(
      "File Explorer",
    );
    expect(fileSourceName("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)")).toBe("");
  });
});
