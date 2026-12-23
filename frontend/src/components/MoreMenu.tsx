import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { IconButton } from "./ui";

/** A small menu behind a "More" button: closes on outside click and on Escape, arrows move between items. */
export function MoreMenu({
  label,
  children,
}: {
  label: string;
  children: (close: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) =>
      !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("pointerdown", away);
    box.current?.querySelector<HTMLButtonElement>("[role=menuitem]")?.focus();
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);
  // Back to the button first: the item that has the focus is about to disappear.
  const close = () => {
    box.current?.querySelector<HTMLButtonElement>(".more-btn")?.focus();
    setOpen(false);
  };
  const keys = (e: KeyboardEvent) => {
    if (e.key === "Escape") close();
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const items = [
      ...(box.current?.querySelectorAll<HTMLButtonElement>("[role=menuitem]") ??
        []),
    ];
    const i = items.indexOf(document.activeElement as HTMLButtonElement);
    items[
      (i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length
    ]?.focus();
  };
  return (
    <div className="more" ref={box} onKeyDown={keys}>
      <IconButton
        icon="dots"
        label={label}
        className="icon-btn more-btn"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      />
      {open && (
        <div className="more-menu" role="menu">
          {children(close)}
        </div>
      )}
    </div>
  );
}
