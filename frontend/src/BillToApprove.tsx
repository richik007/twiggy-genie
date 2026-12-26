// The bill the user must approve. It looks like a paper bill so it can't be mistaken for an ordinary chat message.
// Its buttons send ordinary chat messages: the "yes" still goes through every check in genie_agent.py and orders.py.

import type { BillState } from "./chatEntries";
import { joinWithAnd, showRupees } from "./friendlyWords";
import { BillRows, DietMark } from "./smallParts";
import type { OrderPreview } from "./types";

const WHY_THIS_BILL_IS_CLOSED: Partial<Record<BillState, string>> = {
  ordered: "You said yes to this bill.",
  replaced: "A newer bill replaced this one.",
  cart_changed: "Your cart changed after this bill was made, so it can't be used.",
  expired: "This bill has expired. Nothing was ordered.",
};

type BillToApproveProps = {
  preview: OrderPreview;
  billState: BillState;
  now: number;
  isGenieBusy: boolean;
  onSend: (message: string) => void;
  onWantsChange: () => void;
};

export function BillToApprove({ preview, billState, now, isGenieBusy, onSend, onWantsChange }: BillToApproveProps) {
  const { cart } = preview;
  const secondsLeft = Math.max(0, Math.floor((new Date(preview.expires_at).getTime() - now) / 1000));
  const timeLeft = `${Math.floor(secondsLeft / 60)}:${String(secondsLeft % 60).padStart(2, "0")}`;
  const canBeApproved = billState === "ready" || billState === "needs_second_yes";
  const canBeRenewed = billState === "cart_changed" || billState === "expired";

  return (
    <section className={canBeApproved ? "bill" : "bill closed"} aria-label="Bill to approve">
      <h3>{canBeApproved ? "Not ordered yet" : "Closed bill"}</h3>
      <p>{cart.restaurant_name}</p>
      <ul>
        {cart.items.map((line) => (
          <li key={line.dish_id}>
            <DietMark dietType={line.diet_type} />
            <span>{line.quantity} × {line.name}</span>
            <span>{showRupees(line.line_total)}</span>
          </li>
        ))}
      </ul>
      <BillRows cart={cart} />
      <p>To {preview.delivery_address}, in about {cart.eta_min} minutes.</p>
      {canBeApproved && preview.needs_second_confirmation && (
        <p className="warning">You will be asked twice, because {joinWithAnd(preview.second_confirmation_reasons)}.</p>
      )}
      {canBeApproved && (
        <div className="bill-buttons">
          <button className="main-button" disabled={isGenieBusy} onClick={() => onSend(`Yes, place the order for ${showRupees(cart.total)}`)}>
            {billState === "needs_second_yes" ? `Yes again, order for ${showRupees(cart.total)}` : `Yes, order for ${showRupees(cart.total)}`}
          </button>
          <button disabled={isGenieBusy} onClick={onWantsChange}>Change something</button>
          <span className="time-left">Good for {timeLeft}</span>
        </div>
      )}
      {!canBeApproved && <p>{WHY_THIS_BILL_IS_CLOSED[billState]}</p>}
      {canBeRenewed && cart.items.length > 0 && (
        <button className="main-button" disabled={isGenieBusy} onClick={() => onSend("Show me a fresh bill for my cart")}>Get a fresh bill</button>
      )}
    </section>
  );
}
