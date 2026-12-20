import { useEffect, useId, useLayoutEffect, useRef, useState, type ComponentProps } from "react";
import { createPortal } from "react-dom";
import type { LucideIcon } from "lucide-react";

type Props = ComponentProps<"button"> & {
  label: string;
  hint?: string;
  icon?: LucideIcon;
};

// Keep the accessible name on the button even on touch screens and when the
// hint is dismissed. The portal escapes scrolling panels and stays in a
// native dialog's top layer when used in the recorder or on stage.
export function IconButton({ label, hint = label, icon: Icon, children, className = "", onClick, ...props }: Props) {
  const [shown, setShown] = useState(false);
  const hintId = useId();
  const timer = useRef<number>(undefined);
  const anchor = useRef<HTMLButtonElement>(null);
  const tooltip = useRef<HTMLSpanElement>(null);
  function show(value: boolean, delay = 0) {
    window.clearTimeout(timer.current);
    if (delay) timer.current = window.setTimeout(() => setShown(value), delay);
    else setShown(value);
  }
  useEffect(() => () => window.clearTimeout(timer.current), []);
  useLayoutEffect(() => {
    if (!shown || !anchor.current || !tooltip.current) return;
    const r = anchor.current.getBoundingClientRect();
    if (!r.width || !r.height || props.disabled) { show(false); return; }
    const tip = tooltip.current;
    const x = Math.max(8, Math.min(innerWidth - tip.offsetWidth - 8, r.left + (r.width - tip.offsetWidth) / 2));
    tip.style.left = `${x}px`;
    tip.style.top = `${r.top > tip.offsetHeight + 10 ? r.top - tip.offsetHeight - 6 : r.bottom + 6}px`;
    const close = () => show(false);
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      // A hovered hint must not consume Escape in another control, e.g. a cut editor.
      if (event.target === anchor.current) event.preventDefault();
      close();
    };
    window.addEventListener("keydown", escape);
    window.addEventListener("resize", close);
    window.addEventListener("scroll", close, true);
    return () => {
      window.removeEventListener("keydown", escape);
      window.removeEventListener("resize", close);
      window.removeEventListener("scroll", close, true);
    };
  }, [shown, hint, props.disabled]);
  return <>
    <button type="button" ref={anchor} className={`icon-button ${className}`} aria-label={label}
      aria-describedby={shown && label !== hint ? hintId : undefined}
      onPointerEnter={e => { if (e.pointerType === "mouse" && !props.disabled) show(true, 400); }}
      onPointerLeave={() => show(false, 130)}
      onFocus={e => { if (e.currentTarget.matches(":focus-visible")) show(true, 300); }}
      onBlur={() => show(false)}
      onClick={e => { show(false); onClick?.(e); }} {...props}>
      {Icon && <Icon aria-hidden="true" size={19} strokeWidth={2} />}
      {children}
    </button>
    {shown && anchor.current && createPortal(
      <span id={hintId} ref={tooltip} role="tooltip" className="control-tip" onPointerEnter={() => show(true)}
        onPointerLeave={() => show(false)}>{hint}</span>, anchor.current.closest("dialog") ?? document.body)}
  </>;
}
