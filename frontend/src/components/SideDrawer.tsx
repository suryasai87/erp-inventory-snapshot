import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { X } from "lucide-react";
import { ReactNode, useEffect, useId, useRef } from "react";

/** Right-side detail drawer (Esc / backdrop closes; focus moves in and returns to the opener). */
export function SideDrawer({ open, onClose, title, subtitle, actions, children, width = 720, testId = "side-drawer" }: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  width?: number;
  testId?: string;
}) {
  const titleId = useId();
  const panel = useRef<HTMLDivElement | null>(null);
  const still = useReducedMotion();
  useEffect(() => {
    if (!open) return;
    const opener = document.activeElement as HTMLElement | null;
    const t = setTimeout(() => panel.current?.focus(), 30);
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => { clearTimeout(t); window.removeEventListener("keydown", onKey); opener?.focus?.(); };
  }, [open, onClose]);
  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-[800] flex justify-end">
          <motion.div className="absolute inset-0 bg-black/45" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
            transition={{ duration: still ? 0 : 0.2 }} onClick={onClose} aria-hidden />
          <motion.aside ref={panel} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} data-testid={testId}
            initial={{ x: still ? 0 : width }} animate={{ x: 0 }} exit={{ x: still ? 0 : width }}
            transition={still ? { duration: 0 } : { type: "spring", stiffness: 260, damping: 30 }}
            style={{ width: `min(100vw, ${width}px)` }}
            className="relative flex h-full flex-col border-l border-border bg-popover text-popover-foreground shadow-2xl outline-none">
            <div className="flex items-start justify-between gap-3 border-b border-border px-5 py-4">
              <div className="min-w-0">
                <h2 id={titleId} className="break-words text-ui-lg font-bold leading-tight">{title}</h2>
                {subtitle && <div className="mt-1 text-ui-xs text-muted-foreground">{subtitle}</div>}
              </div>
              <div className="flex shrink-0 items-center gap-2">
                {actions}
                <button type="button" onClick={onClose} aria-label="Close" data-testid={`${testId}-close`} className="rounded-md p-1 text-muted-foreground hover:bg-accent hover:text-foreground"><X size={16} /></button>
              </div>
            </div>
            <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-4">{children}</div>
          </motion.aside>
        </div>
      )}
    </AnimatePresence>
  );
}
