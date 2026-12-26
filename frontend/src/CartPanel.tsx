import { showRupees } from "./friendlyWords";
import { BillRows, DietMark, SpiceLevel } from "./smallParts";
import type { Cart } from "./types";

type CartPanelProps = {
  cart: Cart | null;
  isGenieBusy: boolean;
  onChangeQuantity: (dishId: string, quantity: number) => void;
  onEmptyCart: () => void;
  onAskForBill: () => void;
};

export function CartPanel({ cart, isGenieBusy, onChangeQuantity, onEmptyCart, onAskForBill }: CartPanelProps) {
  if (!cart?.items.length) {
    return (
      <section className="cart">
        <h2>Your cart</h2>
        <p>Nothing here yet. Ask Genie for a dish and it lands here.</p>
      </section>
    );
  }
  return (
    <section className="cart">
      <h2>Your cart</h2>
      <p>From {cart.restaurant_name}, in about {cart.eta_min} minutes</p>
      <ul>
        {cart.items.map((line) => (
          <li key={line.dish_id}>
            <DietMark dietType={line.diet_type} />
            <div>
              {line.name} <SpiceLevel level={line.spice_level} />
              {!line.safe_for_you && <p className="problem">Not safe for you: {line.blocked_reasons.join(", ")}</p>}
            </div>
            <span className="quantity">
              <button aria-label={`One less ${line.name}`} onClick={() => onChangeQuantity(line.dish_id, line.quantity - 1)}>−</button>
              <span>{line.quantity}</span>
              <button aria-label={`One more ${line.name}`} onClick={() => onChangeQuantity(line.dish_id, line.quantity + 1)}>+</button>
            </span>
            <span className="price">{showRupees(line.line_total)}</span>
          </li>
        ))}
      </ul>
      <BillRows cart={cart} />
      <BudgetMeter total={cart.total} budget={cart.budget} />
      {cart.issues.map((issue) => <p key={issue} className="problem">{issue}</p>)}
      <button className="main-button" disabled={isGenieBusy || cart.issues.length > 0} onClick={onAskForBill}>See the final bill</button>
      <button className="text-button" onClick={onEmptyCart}>Empty the cart</button>
    </section>
  );
}

function BudgetMeter({ total, budget }: { total: number; budget: number }) {
  const difference = budget - total;
  return (
    <label className={difference < 0 ? "budget over" : "budget"}>
      <meter min={0} max={Math.max(budget, total)} value={total} />
      {difference >= 0 ? `${showRupees(difference)} left of your ${showRupees(budget)} budget` : `${showRupees(-difference)} over your ${showRupees(budget)} budget`}
    </label>
  );
}
