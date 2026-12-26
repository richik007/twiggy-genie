// Small pieces used on several screens.

import { useEffect, useRef, useState, type ReactNode } from "react";
import { showRupees } from "./friendlyWords";
import type { Cart } from "./types";

const MEANING_OF_EACH_DIET_MARK: Record<string, string> = { veg: "Vegetarian", egg: "Contains egg", nonveg: "Non-vegetarian" };

// The square mark printed on every food packet in India: green dot for veg, brown triangle for non-veg.
export function DietMark({ dietType }: { dietType: string }) {
  const meaning = MEANING_OF_EACH_DIET_MARK[dietType] ?? dietType;
  return <span className={`diet-mark ${dietType}`} role="img" aria-label={meaning} title={meaning} />;
}

export function SpiceLevel({ level }: { level: number }) {
  if (level < 1) return null;
  return <span className="spice-level" role="img" aria-label={`Spice ${level} of 5`} title={`Spice ${level} of 5`} data-level={level} />;
}

export function BillRows({ cart }: { cart: Cart }) {
  return (
    <dl className="bill-rows">
      <div><dt>Dishes</dt><dd>{showRupees(cart.subtotal)}</dd></div>
      <div><dt>Delivery</dt><dd>{showRupees(cart.delivery_fee)}</dd></div>
      <div><dt>GST</dt><dd>{showRupees(cart.gst)}</dd></div>
      <div className="total"><dt>Total</dt><dd>{showRupees(cart.total)}</dd></div>
    </dl>
  );
}

export function Popup({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => dialog.current?.showModal(), []); // the browser then handles Escape and keeps the Tab key inside
  return (
    <dialog ref={dialog} className="popup" onClose={onClose} aria-label={title}>
      <header>
        <h2>{title}</h2>
        <button onClick={() => dialog.current?.close()}>Close</button>
      </header>
      {children}
    </dialog>
  );
}

// Redraws the part of the page that uses it, so countdowns keep moving.
export function useCurrentTime(millisecondsBetweenUpdates: number): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), millisecondsBetweenUpdates);
    return () => clearInterval(timer);
  }, [millisecondsBetweenUpdates]);
  return now;
}
